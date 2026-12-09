#!/usr/bin/env python3
"""Multi-source K12 & University electronic textbook (PDF) search, download & verification CLI.

Inspired by open-source GitHub projects:
  - TapXWorld/ChinaTextbook (broad K12/university PDF archive with .pdf.1/.pdf.2 split-file support)
  - happycola233/tchMaterial-parser (SmartEdu official catalog & compliant Access Token handling)
  - NBrangerF/China-Textbook-New (2022 curriculum standard K-9 catalog.json with SHA256 hashes)
  - pengboyjak/textbook-library (5-dimension taxonomy & agent-friendly CLI)

Zero external dependencies (Python 3.10+ standard library only).
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "textbook-downloader"
DEFAULT_CACHE_TTL_SECONDS = 24 * 3600

CHINATEXTBOOK_REPO = "TapXWorld/ChinaTextbook"
CHINATEXTBOOK_BRANCH = "master"
CHINATEXTBOOK_STAGES = (
    "小学",
    "小学（五•四学制）",
    "初中",
    "初中（五•四学制）",
    "高中",
    "大学",
)

CHINATEXTBOOK_NEW_REPO = "NBrangerF/China-Textbook-New"
CHINATEXTBOOK_NEW_BRANCH = "main"
CHINATEXTBOOK_NEW_CATALOG_URL = (
    f"https://raw.githubusercontent.com/{CHINATEXTBOOK_NEW_REPO}/"
    f"{CHINATEXTBOOK_NEW_BRANCH}/catalog.json"
)

SMARTEDU_TAG_URL = "https://s-file-1.ykt.cbern.com.cn/zxx/ndrs/tags/tch_material_tag.json"
SMARTEDU_VERSION_URL = (
    "https://s-file-1.ykt.cbern.com.cn/zxx/ndrs/resources/tch_material/version/data_version.json"
)
SMARTEDU_DETAIL_TEMPLATE = (
    "https://s-file-1.ykt.cbern.com.cn/zxx/ndrs/resources/tch_material/details/{content_id}.json"
)
SMARTEDU_PREVIEW_TEMPLATE = "https://basic.smartedu.cn/tchMaterial/detail?contentId={content_id}"

GRADE_NUM_TO_CN = {
    "1": "一年级",
    "2": "二年级",
    "3": "三年级",
    "4": "四年级",
    "5": "五年级",
    "6": "六年级",
    "7": "七年级",
    "8": "八年级",
    "9": "九年级",
    "10": "高一",
    "11": "高二",
    "12": "高三",
}
GRADE_CN_TO_NUM = {v: k for k, v in GRADE_NUM_TO_CN.items()}

VOLUME_ALIASES = {
    "上": "上册",
    "上册": "上册",
    "下": "下册",
    "下册": "下册",
    "全": "全一册",
    "全一册": "全一册",
    "全册": "全一册",
}

SPLIT_PART_RE = re.compile(r"^(?P<base>.+\.pdf)\.(?P<part>\d+)$", re.IGNORECASE)
ILLEGAL_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


class TextbookError(RuntimeError):
    """Base error for textbook downloader operations."""


class AuthRequiredError(TextbookError):
    """Raised when an upstream platform requires user-supplied authentication."""


@dataclasses.dataclass(frozen=True)
class FilePart:
    """Single downloadable file or binary chunk of a split PDF."""

    part_index: int
    name: str
    url: str
    size: int | None = None


@dataclasses.dataclass
class BookRecord:
    """Unified normalized textbook metadata across all sources."""

    id: str
    source: str
    title: str
    filename: str
    stage: str = ""
    subject: str = ""
    edition: str = ""
    grade: str = ""
    volume: str = ""
    status: str = ""
    pages: int | None = None
    expected_size: int | None = None
    expected_sha256: str | None = None
    preview_url: str = ""
    parts: list[FilePart] = dataclasses.field(default_factory=list)
    extra: dict[str, Any] = dataclasses.field(default_factory=dict)

    @property
    def is_split(self) -> bool:
        return len(self.parts) > 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "title": self.title,
            "filename": self.filename,
            "stage": self.stage,
            "subject": self.subject,
            "edition": self.edition,
            "grade": self.grade,
            "volume": self.volume,
            "status": self.status,
            "pages": self.pages,
            "expected_size": self.expected_size,
            "expected_sha256": self.expected_sha256,
            "preview_url": self.preview_url,
            "part_count": len(self.parts),
        }


@dataclasses.dataclass
class DownloadOutcome:
    """Result of downloading (or dry-run planning) a single book."""

    book: BookRecord
    target_path: Path
    relative_path: str
    status: str  # planned | downloaded | skipped | failed
    bytes_written: int = 0
    sha256: str = ""
    verified: bool = False
    merged_parts: int = 1
    error: str = ""

    def to_manifest_entry(self) -> dict[str, Any]:
        entry = {
            "id": self.book.id,
            "source": self.book.source,
            "title": self.book.title,
            "stage": self.book.stage,
            "subject": self.book.subject,
            "edition": self.book.edition,
            "grade": self.book.grade,
            "volume": self.book.volume,
            "status": self.status,
            "merged_parts": self.merged_parts,
            "relative_path": self.relative_path,
            "bytes": self.bytes_written,
            "sha256": self.sha256,
            "verified": self.verified,
        }
        if self.book.preview_url:
            entry["preview_url"] = self.book.preview_url
        if self.error:
            entry["error"] = self.error
        return entry


# ---------------------------------------------------------------------------
# Normalization & Utility Helpers
# ---------------------------------------------------------------------------


def sanitize_filename(name: str, ensure_pdf_ext: bool = True) -> str:
    """Sanitize a book filename for cross-platform safety (macOS/Linux/Windows)."""
    cleaned = ILLEGAL_FILENAME_CHARS_RE.sub("_", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = cleaned.strip(". ")
    if not cleaned:
        cleaned = "textbook"
    if ensure_pdf_ext and not cleaned.lower().endswith(".pdf"):
        cleaned += ".pdf"
    return cleaned


def sanitize_path_segment(segment: str) -> str:
    """Sanitize a single directory segment."""
    cleaned = ILLEGAL_FILENAME_CHARS_RE.sub("_", segment).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    return cleaned or "未分类"


def safe_encode_url(url: str) -> str:
    """Percent-encode non-ASCII characters in URL path while preserving already-encoded parts."""
    parsed = urllib.parse.urlsplit(url)
    encoded_path = urllib.parse.quote(urllib.parse.unquote(parsed.path), safe="/:@!$&'()*+,;=-._~")
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, encoded_path, parsed.query, parsed.fragment)
    )


def apply_mirror(url: str, mirror: str | None) -> str:
    """Optionally prepend a raw GitHub mirror prefix."""
    if not mirror:
        return url
    if "raw.githubusercontent.com" not in url:
        return url
    prefix = mirror.rstrip("/") + "/"
    return prefix + url


def normalize_grade(grade: str | int | None) -> str:
    """Normalize grade inputs like 1 / '1' / '一年级' -> '一年级'."""
    if grade is None:
        return ""
    raw = str(grade).strip()
    if not raw:
        return ""
    if raw in GRADE_NUM_TO_CN:
        return GRADE_NUM_TO_CN[raw]
    m = re.match(r"^(\d+)\s*年级$", raw)
    if m and m.group(1) in GRADE_NUM_TO_CN:
        return GRADE_NUM_TO_CN[m.group(1)]
    return raw


def normalize_volume(volume: str | None) -> str:
    """Normalize volume inputs like '上' / '上册' -> '上册'."""
    if not volume:
        return ""
    raw = volume.strip()
    return VOLUME_ALIASES.get(raw, raw)


def infer_grade_and_volume(text: str) -> tuple[str, str]:
    """Best-effort extraction of grade and volume from a Chinese textbook title."""
    grade = ""
    for cn in GRADE_NUM_TO_CN.values():
        if cn in text:
            grade = cn
            break
    if not grade:
        m = re.search(r"(必修|选择性必修|选修)\s*([一二三四五六七八九十\d第册]+)", text)
        if m:
            grade = m.group(0)

    volume = ""
    for candidate in ("上册", "下册", "全一册", "全册"):
        if candidate in text:
            volume = "全一册" if candidate == "全册" else candidate
            break
    return grade, volume


def format_bytes(num_bytes: int | None) -> str:
    """Human-readable byte formatter."""
    if num_bytes is None:
        return "unknown"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def compute_sha256(path: Path) -> str:
    """Compute SHA256 hex digest of a file using streaming reads."""
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        while True:
            chunk = fp.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify_pdf_file(
    path: Path,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
    compute_hash: bool = True,
) -> dict[str, Any]:
    """Validate PDF header, EOF trailer, optional exact size, and optional SHA256."""
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_file(),
        "size": 0,
        "valid_header": False,
        "valid_eof": False,
        "size_match": None,
        "sha256": "",
        "sha256_match": None,
        "valid": False,
        "errors": [],
    }
    if not path.is_file():
        result["errors"].append("file_not_found")
        return result

    size = path.stat().st_size
    result["size"] = size
    if size < 16:
        result["errors"].append("file_too_small")
        return result

    with path.open("rb") as fp:
        header = fp.read(5)
        result["valid_header"] = header == b"%PDF-"
        if not result["valid_header"]:
            result["errors"].append("invalid_pdf_header")

        tail_len = min(size, 4096)
        fp.seek(size - tail_len)
        tail = fp.read(tail_len)
        result["valid_eof"] = b"%%EOF" in tail
        if not result["valid_eof"]:
            result["errors"].append("missing_pdf_eof")

    if expected_size is not None:
        result["size_match"] = size == expected_size
        if not result["size_match"]:
            result["errors"].append(f"size_mismatch:{size}!={expected_size}")

    if compute_hash or expected_sha256:
        actual_sha = compute_sha256(path)
        result["sha256"] = actual_sha
        if expected_sha256:
            result["sha256_match"] = actual_sha.lower() == expected_sha256.lower()
            if not result["sha256_match"]:
                result["errors"].append(
                    f"sha256_mismatch:{actual_sha[:12]}!={expected_sha256[:12]}"
                )

    result["valid"] = len(result["errors"]) == 0
    return result


def matches_book_filters(
    book: BookRecord,
    stage: str | None = None,
    subject: str | None = None,
    edition: str | None = None,
    grade: str | None = None,
    volume: str | None = None,
    keyword: str | None = None,
) -> bool:
    """Apply consistent fuzzy/exact filtering across all sources."""
    haystack = " ".join(
        [book.stage, book.subject, book.edition, book.grade, book.volume, book.title, book.filename]
    ).casefold()

    if stage:
        s_norm = stage.strip().casefold()
        if book.stage and s_norm not in book.stage.casefold():
            return False
        if not book.stage and s_norm not in haystack:
            return False

    if subject:
        sub_norm = subject.strip().casefold()
        if book.subject and sub_norm not in book.subject.casefold():
            return False
        if not book.subject and sub_norm not in haystack:
            return False

    if edition:
        ed_norm = edition.strip().casefold()
        if book.edition and ed_norm not in book.edition.casefold():
            return False
        if not book.edition and ed_norm not in haystack:
            return False

    if grade:
        g_norm = normalize_grade(grade).casefold()
        g_num = GRADE_CN_TO_NUM.get(normalize_grade(grade), "")
        book_grade = normalize_grade(book.grade).casefold()
        matched_grade = (
            (book_grade and g_norm in book_grade)
            or (g_norm in haystack)
            or (bool(g_num) and f"{g_num}年级" in haystack)
        )
        if not matched_grade:
            return False

    if volume:
        v_norm = normalize_volume(volume).casefold()
        book_vol = normalize_volume(book.volume).casefold()
        if not ((book_vol and v_norm == book_vol) or (v_norm in haystack)):
            return False

    if keyword:
        for token in keyword.strip().split():
            if token.casefold() not in haystack:
                return False

    return True


# ---------------------------------------------------------------------------
# HTTP Client (Stdlib, Retry + Streaming + Auth Headers)
# ---------------------------------------------------------------------------


class HttpClient:
    """Lightweight stdlib HTTP client with retry and streaming support."""

    def __init__(
        self,
        timeout: int = 30,
        download_timeout: int = 180,
        max_retries: int = 3,
        github_token: str | None = None,
    ) -> None:
        self.timeout = timeout
        self.download_timeout = download_timeout
        self.max_retries = max_retries
        self.github_token = github_token or os.environ.get("GITHUB_TOKEN") or None

    def _build_headers(self, url: str, extra_headers: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"User-Agent": DEFAULT_USER_AGENT}
        if self.github_token and "api.github.com" in url:
            headers["Authorization"] = f"Bearer {self.github_token}"
            headers["Accept"] = "application/vnd.github+json"
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def get_json(
        self,
        url: str,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        raw = self.get_bytes(url, extra_headers=extra_headers)
        return json.loads(raw.decode("utf-8"))

    def get_bytes(
        self,
        url: str,
        extra_headers: dict[str, str] | None = None,
    ) -> bytes:
        safe_url = safe_encode_url(url)
        headers = self._build_headers(safe_url, extra_headers)
        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            req = urllib.request.Request(safe_url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403, 404):
                    raise
                last_err = exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_err = exc
            if attempt < self.max_retries:
                time.sleep(min(2 ** (attempt - 1), 8))
        raise TextbookError(f"Failed to fetch {url}: {last_err}") from last_err

    def download_to_file(
        self,
        url: str,
        dest: Path,
        extra_headers: dict[str, str] | None = None,
    ) -> int:
        safe_url = safe_encode_url(url)
        headers = self._build_headers(safe_url, extra_headers)
        dest.parent.mkdir(parents=True, exist_ok=True)
        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            req = urllib.request.Request(safe_url, headers=headers)
            try:
                written = 0
                with urllib.request.urlopen(req, timeout=self.download_timeout) as resp, dest.open(
                    "wb"
                ) as fp:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fp.write(chunk)
                        written += len(chunk)
                return written
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403, 404):
                    raise
                last_err = exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_err = exc
            if dest.exists():
                dest.unlink(missing_ok=True)
            if attempt < self.max_retries:
                time.sleep(min(2 ** (attempt - 1), 8))
        raise TextbookError(f"Failed to download {url}: {last_err}") from last_err


# ---------------------------------------------------------------------------
# Source Adapters (Strategy Pattern)
# ---------------------------------------------------------------------------


class BaseSourceAdapter:
    """Abstract base class for textbook source adapters."""

    name: str = "base"
    description: str = ""

    def __init__(
        self,
        http: HttpClient,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        mirror: str | None = None,
        refresh_cache: bool = False,
    ) -> None:
        self.http = http
        self.cache_dir = cache_dir
        self.mirror = mirror or os.environ.get("GITHUB_RAW_MIRROR") or None
        self.refresh_cache = refresh_cache

    def list_categories(
        self,
        stage: str | None = None,
        subject: str | None = None,
    ) -> dict[str, list[str]]:
        raise NotImplementedError

    def search(
        self,
        stage: str | None = None,
        subject: str | None = None,
        edition: str | None = None,
        grade: str | None = None,
        volume: str | None = None,
        keyword: str | None = None,
    ) -> list[BookRecord]:
        raise NotImplementedError

    def download_headers(self, book: BookRecord) -> dict[str, str]:
        return {}


class ChinaTextbookAdapter(BaseSourceAdapter):
    """Adapter for TapXWorld/ChinaTextbook on GitHub with split-PDF auto-grouping."""

    name = "chinatextbook"
    description = (
        "TapXWorld/ChinaTextbook（覆盖小学/初中/高中/五•四学制/大学多版本，免登录，自动合并 .pdf.1/.pdf.2 分卷）"
    )

    def _contents_url(self, rel_path: str) -> str:
        clean = rel_path.strip("/")
        encoded = urllib.parse.quote(clean, safe="/")
        return (
            f"https://api.github.com/repos/{CHINATEXTBOOK_REPO}/contents/{encoded}"
            f"?ref={CHINATEXTBOOK_BRANCH}"
        )

    def _raw_url(self, rel_path: str) -> str:
        clean = rel_path.lstrip("/")
        raw = (
            f"https://raw.githubusercontent.com/{CHINATEXTBOOK_REPO}/"
            f"{CHINATEXTBOOK_BRANCH}/{clean}"
        )
        return apply_mirror(raw, self.mirror)

    def _fetch_dir(self, rel_path: str) -> list[dict[str, Any]]:
        try:
            data = self.http.get_json(self._contents_url(rel_path))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return []
            if exc.code == 403:
                raise TextbookError(
                    "GitHub API 触发限流（403）。请设置环境变量 GITHUB_TOKEN 后重试。"
                ) from exc
            raise
        return data if isinstance(data, list) else []

    def list_categories(
        self,
        stage: str | None = None,
        subject: str | None = None,
    ) -> dict[str, list[str]]:
        if not stage:
            return {"stages": list(CHINATEXTBOOK_STAGES)}

        stage_entries = self._fetch_dir(stage)
        subjects = sorted(item["name"] for item in stage_entries if item.get("type") == "dir")
        if not subject:
            return {"stage": [stage], "subjects": subjects}

        sub_entries = self._fetch_dir(f"{stage}/{subject}")
        editions = sorted(item["name"] for item in sub_entries if item.get("type") == "dir")
        direct_pdfs = sorted(
            item["name"]
            for item in sub_entries
            if item.get("type") == "file" and (".pdf" in item["name"].lower())
        )
        res: dict[str, list[str]] = {"stage": [stage], "subject": [subject], "editions": editions}
        if direct_pdfs:
            res["direct_files"] = direct_pdfs
        return res

    def _group_directory_items(
        self,
        items: Sequence[dict[str, Any]],
        stage: str,
        subject: str,
        edition: str,
    ) -> list[BookRecord]:
        """Group regular .pdf files and split .pdf.1/.pdf.2 chunks into BookRecords."""
        grouped_parts: dict[str, list[FilePart]] = {}
        direct_files: dict[str, FilePart] = {}

        for item in items:
            if item.get("type") != "file":
                continue
            name = item.get("name", "")
            rel_path = item.get("path", "")
            size = item.get("size")
            url = apply_mirror(item.get("download_url") or self._raw_url(rel_path), self.mirror)

            split_match = SPLIT_PART_RE.match(name)
            if split_match:
                base_name = split_match.group("base")
                part_idx = int(split_match.group("part"))
                grouped_parts.setdefault(base_name, []).append(
                    FilePart(part_index=part_idx, name=name, url=url, size=size)
                )
            elif name.lower().endswith(".pdf"):
                direct_files[name] = FilePart(part_index=1, name=name, url=url, size=size)

        records: list[BookRecord] = []
        all_base_names = sorted(set(direct_files.keys()) | set(grouped_parts.keys()))
        for base_name in all_base_names:
            if base_name in direct_files:
                parts = [direct_files[base_name]]
            else:
                parts = sorted(grouped_parts[base_name], key=lambda p: p.part_index)

            total_size = (
                sum(p.size for p in parts if p.size is not None)
                if all(p.size is not None for p in parts)
                else None
            )
            title = base_name[:-4] if base_name.lower().endswith(".pdf") else base_name
            grade, volume = infer_grade_and_volume(title)
            rel_id = "/".join(seg for seg in (stage, subject, edition, base_name) if seg)
            records.append(
                BookRecord(
                    id=f"{self.name}:{rel_id}",
                    source=self.name,
                    title=title,
                    filename=sanitize_filename(base_name),
                    stage=stage,
                    subject=subject,
                    edition=edition,
                    grade=grade,
                    volume=volume,
                    expected_size=total_size,
                    parts=parts,
                )
            )
        return records

    def _collect_recursive(
        self,
        rel_path: str,
        stage: str,
        subject: str,
        edition: str,
        max_depth: int = 3,
    ) -> list[BookRecord]:
        entries = self._fetch_dir(rel_path)
        if not entries:
            return []
        books = self._group_directory_items(entries, stage=stage, subject=subject, edition=edition)
        if max_depth <= 0:
            return books
        for item in entries:
            if item.get("type") == "dir":
                sub_name = item["name"]
                next_edition = edition or sub_name
                if edition and sub_name != edition:
                    next_edition = f"{edition}/{sub_name}"
                books.extend(
                    self._collect_recursive(
                        item["path"],
                        stage=stage,
                        subject=subject,
                        edition=next_edition,
                        max_depth=max_depth - 1,
                    )
                )
        return books

    def search(
        self,
        stage: str | None = None,
        subject: str | None = None,
        edition: str | None = None,
        grade: str | None = None,
        volume: str | None = None,
        keyword: str | None = None,
    ) -> list[BookRecord]:
        if not stage:
            raise TextbookError(
                "使用 chinatextbook 数据源检索时请至少指定 --stage（如：小学、初中、高中、大学）。"
            )

        matched_stages = [s for s in CHINATEXTBOOK_STAGES if stage.strip() in s] or [stage.strip()]
        books: list[BookRecord] = []

        for st in matched_stages:
            if subject:
                stage_dirs = self._fetch_dir(st)
                matched_subjects = [
                    d["name"]
                    for d in stage_dirs
                    if d.get("type") == "dir" and subject.strip() in d["name"]
                ]
                if not matched_subjects:
                    matched_subjects = [subject.strip()]
            else:
                stage_dirs = self._fetch_dir(st)
                matched_subjects = [d["name"] for d in stage_dirs if d.get("type") == "dir"]

            for sub in matched_subjects:
                sub_path = f"{st}/{sub}"
                sub_entries = self._fetch_dir(sub_path)
                if not sub_entries:
                    continue

                # Direct PDFs under stage/subject
                books.extend(
                    self._group_directory_items(sub_entries, stage=st, subject=sub, edition="")
                )

                sub_dirs = [d for d in sub_entries if d.get("type") == "dir"]
                if edition:
                    target_dirs = [d for d in sub_dirs if edition.strip() in d["name"]]
                else:
                    target_dirs = sub_dirs

                for ed_dir in target_dirs:
                    books.extend(
                        self._collect_recursive(
                            ed_dir["path"],
                            stage=st,
                            subject=sub,
                            edition=ed_dir["name"],
                            max_depth=2,
                        )
                    )

        return [
            b
            for b in books
            if matches_book_filters(
                b,
                stage=stage,
                subject=subject,
                edition=edition,
                grade=grade,
                volume=volume,
                keyword=keyword,
            )
        ]


class ChinaTextbookNewAdapter(BaseSourceAdapter):
    """Adapter for NBrangerF/China-Textbook-New (2022 curriculum standard K-9 with SHA256)."""

    name = "chinatextbook-new"
    description = (
        "NBrangerF/China-Textbook-New（义务教育 1–9 年级 2022 课标修订版，含 catalog.json 与 SHA256 强校验）"
    )

    def _load_catalog(self) -> list[dict[str, Any]]:
        cache_file = self.cache_dir / "chinatextbook_new_catalog.json"
        if (
            not self.refresh_cache
            and cache_file.is_file()
            and (time.time() - cache_file.stat().st_mtime) < DEFAULT_CACHE_TTL_SECONDS
        ):
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            return data.get("books", [])

        url = apply_mirror(CHINATEXTBOOK_NEW_CATALOG_URL, self.mirror)
        data = self.http.get_json(url)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data.get("books", [])

    def _to_book(self, row: dict[str, Any]) -> BookRecord:
        rel_path = row["path"]
        raw_name = Path(rel_path).name
        title = raw_name[:-4] if raw_name.lower().endswith(".pdf") else raw_name
        raw_url = (
            f"https://raw.githubusercontent.com/{CHINATEXTBOOK_NEW_REPO}/"
            f"{CHINATEXTBOOK_NEW_BRANCH}/{rel_path.lstrip('/')}"
        )
        url = apply_mirror(raw_url, self.mirror)
        size = row.get("bytes")
        return BookRecord(
            id=f"{self.name}:{rel_path}",
            source=self.name,
            title=title,
            filename=sanitize_filename(raw_name),
            stage=str(row.get("stage") or ""),
            subject=str(row.get("subject") or ""),
            edition=str(row.get("edition") or ""),
            grade=normalize_grade(row.get("grade")),
            volume=normalize_volume(row.get("volume")),
            status=str(row.get("status") or ""),
            pages=row.get("pages"),
            expected_size=size,
            expected_sha256=row.get("sha256"),
            parts=[FilePart(part_index=1, name=raw_name, url=url, size=size)],
        )

    def list_categories(
        self,
        stage: str | None = None,
        subject: str | None = None,
    ) -> dict[str, list[str]]:
        books = [self._to_book(r) for r in self._load_catalog()]
        if not stage:
            return {"stages": sorted({b.stage for b in books if b.stage})}
        books = [b for b in books if stage in b.stage]
        if not subject:
            return {
                "stage": [stage],
                "subjects": sorted({b.subject for b in books if b.subject}),
            }
        books = [b for b in books if subject in b.subject]
        return {
            "stage": [stage],
            "subject": [subject],
            "editions": sorted({b.edition for b in books if b.edition}),
        }

    def search(
        self,
        stage: str | None = None,
        subject: str | None = None,
        edition: str | None = None,
        grade: str | None = None,
        volume: str | None = None,
        keyword: str | None = None,
    ) -> list[BookRecord]:
        books = [self._to_book(r) for r in self._load_catalog()]
        return [
            b
            for b in books
            if matches_book_filters(
                b,
                stage=stage,
                subject=subject,
                edition=edition,
                grade=grade,
                volume=volume,
                keyword=keyword,
            )
        ]


class SmartEduAdapter(BaseSourceAdapter):
    """Adapter for basic.smartedu.cn (official public catalog + compliant Access Token download)."""

    name = "smartedu"
    description = (
        "国家中小学智慧教育平台 basic.smartedu.cn（官方全量目录免登录检索；私有 CDN 下载需用户自备 SMARTEDU_ACCESS_TOKEN）"
    )

    def __init__(
        self,
        http: HttpClient,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        mirror: str | None = None,
        refresh_cache: bool = False,
        access_token: str | None = None,
    ) -> None:
        super().__init__(http=http, cache_dir=cache_dir, mirror=mirror, refresh_cache=refresh_cache)
        self.access_token = access_token or os.environ.get("SMARTEDU_ACCESS_TOKEN") or None

    @staticmethod
    def extract_content_id(url_or_id: str) -> str:
        """Extract SmartEdu contentId UUID from either a preview URL or raw UUID."""
        raw = url_or_id.strip()
        if "://" in raw:
            parsed = urllib.parse.urlparse(raw)
            qs = urllib.parse.parse_qs(parsed.query)
            for key in ("contentId", "id"):
                if key in qs and qs[key]:
                    return qs[key][0].strip()
        m = UUID_RE.search(raw)
        if m:
            return m.group(0)
        raise TextbookError(f"无法从 '{url_or_id}' 提取有效的国家智慧教育平台 contentId UUID。")

    @staticmethod
    def _parse_tags(tag_list: Sequence[dict[str, Any]] | None) -> dict[str, str]:
        dims: dict[str, str] = {}
        for tag in tag_list or []:
            dim = tag.get("tag_dimension_id")
            name = tag.get("tag_name")
            if dim in ("zxxxd", "zxxxk", "zxxbb", "zxxnj", "zxxcc") and name and dim not in dims:
                dims[dim] = str(name)
        return dims

    def _load_catalog(self) -> list[dict[str, Any]]:
        cache_file = self.cache_dir / "smartedu_catalog.json"
        if (
            not self.refresh_cache
            and cache_file.is_file()
            and (time.time() - cache_file.stat().st_mtime) < DEFAULT_CACHE_TTL_SECONDS
        ):
            return json.loads(cache_file.read_text(encoding="utf-8"))

        ver_data = self.http.get_json(SMARTEDU_VERSION_URL)
        raw_urls = ver_data.get("urls", "")
        shard_urls = [u.strip() for u in raw_urls.split(",") if u.strip()]
        all_items: list[dict[str, Any]] = []
        for url in shard_urls:
            shard = self.http.get_json(url)
            if isinstance(shard, list):
                for item in shard:
                    if not item.get("id"):
                        continue
                    dims = self._parse_tags(item.get("tag_list"))
                    all_items.append(
                        {
                            "id": item["id"],
                            "title": item.get("title") or item.get("name") or item["id"],
                            "stage": dims.get("zxxxd", ""),
                            "subject": dims.get("zxxxk", ""),
                            "edition": dims.get("zxxbb", ""),
                            "grade": dims.get("zxxnj", ""),
                            "volume": dims.get("zxxcc", ""),
                        }
                    )

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(all_items, ensure_ascii=False), encoding="utf-8")
        return all_items

    def _to_catalog_book(self, row: dict[str, Any]) -> BookRecord:
        cid = row["id"]
        title = row.get("title") or cid
        grade = normalize_grade(row.get("grade"))
        volume = normalize_volume(row.get("volume"))
        if not grade or not volume:
            g2, v2 = infer_grade_and_volume(title)
            grade = grade or g2
            volume = volume or v2
        return BookRecord(
            id=f"{self.name}:{cid}",
            source=self.name,
            title=title,
            filename=sanitize_filename(title),
            stage=row.get("stage", ""),
            subject=row.get("subject", ""),
            edition=row.get("edition", ""),
            grade=grade,
            volume=volume,
            preview_url=SMARTEDU_PREVIEW_TEMPLATE.format(content_id=cid),
            extra={"content_id": cid},
        )

    def resolve_download_parts(self, book: BookRecord) -> BookRecord:
        """Fetch official detail JSON to populate PDF URL and exact size."""
        cid = book.extra.get("content_id") or self.extract_content_id(book.id)
        detail = self.http.get_json(SMARTEDU_DETAIL_TEMPLATE.format(content_id=cid))
        dims = self._parse_tags(detail.get("tag_list"))
        title = detail.get("title") or detail.get("name") or book.title or cid

        pdf_item: dict[str, Any] | None = None
        for item in detail.get("ti_items") or []:
            if item.get("ti_format") == "pdf" and item.get("ti_file_flag") == "source":
                pdf_item = item
                break
        if pdf_item is None:
            for item in detail.get("ti_items") or []:
                if item.get("ti_format") == "pdf":
                    pdf_item = item
                    break
        if pdf_item is None:
            raise TextbookError(f"SmartEdu 资源 {cid} ({title}) 未包含可下载的 PDF 资产。")

        pdf_url = None
        ti_storage = pdf_item.get("ti_storage")
        if ti_storage and "cs_path:${ref-path}" in ti_storage:
            cdn = (
                "https://r1-ndr-private.ykt.cbern.com.cn"
                if self.access_token
                else "https://r1-ndr.ykt.cbern.com.cn"
            )
            pdf_url = ti_storage.replace("cs_path:${ref-path}", cdn)
        if not pdf_url:
            storages = pdf_item.get("ti_storages") or []
            if storages:
                pdf_url = storages[0]
                if self.access_token and "r1-ndr.ykt.cbern.com.cn" in pdf_url:
                    pdf_url = pdf_url.replace(
                        "r1-ndr.ykt.cbern.com.cn", "r1-ndr-private.ykt.cbern.com.cn"
                    )
        if not pdf_url:
            raise TextbookError(f"SmartEdu 资源 {cid} 未返回 PDF 存储地址。")

        size = pdf_item.get("ti_size")
        grade = book.grade or normalize_grade(dims.get("zxxnj"))
        volume = book.volume or normalize_volume(dims.get("zxxcc"))
        if not grade or not volume:
            g2, v2 = infer_grade_and_volume(title)
            grade = grade or g2
            volume = volume or v2

        return BookRecord(
            id=f"{self.name}:{cid}",
            source=self.name,
            title=title,
            filename=sanitize_filename(title),
            stage=book.stage or dims.get("zxxxd", ""),
            subject=book.subject or dims.get("zxxxk", ""),
            edition=book.edition or dims.get("zxxbb", ""),
            grade=grade,
            volume=volume,
            expected_size=size,
            preview_url=SMARTEDU_PREVIEW_TEMPLATE.format(content_id=cid),
            parts=[FilePart(part_index=1, name=sanitize_filename(title), url=pdf_url, size=size)],
            extra={"content_id": cid},
        )

    def resolve_url_or_id(self, url_or_id: str) -> BookRecord:
        cid = self.extract_content_id(url_or_id)
        stub = BookRecord(
            id=f"{self.name}:{cid}",
            source=self.name,
            title=cid,
            filename=sanitize_filename(cid),
            extra={"content_id": cid},
        )
        return self.resolve_download_parts(stub)

    def download_headers(self, book: BookRecord) -> dict[str, str]:
        headers = {
            "Referer": "https://basic.smartedu.cn/",
            "Origin": "https://basic.smartedu.cn",
        }
        if self.access_token:
            headers["X-ND-AUTH"] = f'MAC id="{self.access_token}",nonce="0",mac="0"'
        return headers

    def list_categories(
        self,
        stage: str | None = None,
        subject: str | None = None,
    ) -> dict[str, list[str]]:
        rows = self._load_catalog()
        if not stage:
            return {"stages": sorted({r["stage"] for r in rows if r.get("stage")})}
        rows = [r for r in rows if stage in (r.get("stage") or "")]
        if not subject:
            return {
                "stage": [stage],
                "subjects": sorted({r["subject"] for r in rows if r.get("subject")}),
            }
        rows = [r for r in rows if subject in (r.get("subject") or "")]
        return {
            "stage": [stage],
            "subject": [subject],
            "editions": sorted({r["edition"] for r in rows if r.get("edition")}),
        }

    def search(
        self,
        stage: str | None = None,
        subject: str | None = None,
        edition: str | None = None,
        grade: str | None = None,
        volume: str | None = None,
        keyword: str | None = None,
    ) -> list[BookRecord]:
        books = [self._to_catalog_book(r) for r in self._load_catalog()]
        return [
            b
            for b in books
            if matches_book_filters(
                b,
                stage=stage,
                subject=subject,
                edition=edition,
                grade=grade,
                volume=volume,
                keyword=keyword,
            )
        ]


# ---------------------------------------------------------------------------
# Download & Merge Engine
# ---------------------------------------------------------------------------


class DownloadEngine:
    """Handles target path layout, dry-run, skip-existing, split-merge, verification & manifest."""

    def __init__(
        self,
        http: HttpClient,
        output_dir: Path,
        layout: str = "structured",
        workers: int = 4,
        force: bool = False,
        dry_run: bool = False,
        log_fn: Callable[[str], None] | None = None,
    ) -> None:
        if layout not in ("structured", "flat"):
            raise ValueError(f"Unsupported layout: {layout}")
        self.http = http
        self.output_dir = output_dir
        self.layout = layout
        self.workers = max(1, workers)
        self.force = force
        self.dry_run = dry_run
        self.log = log_fn or (lambda msg: print(msg, flush=True))

    def target_path_for(self, book: BookRecord) -> tuple[Path, str]:
        filename = sanitize_filename(book.filename or book.title)
        if self.layout == "flat":
            rel = filename
        else:
            segs = [
                sanitize_path_segment(seg)
                for seg in (book.stage, book.subject, book.edition)
                if seg
            ]
            rel = "/".join([*segs, filename]) if segs else filename
        return self.output_dir / rel, rel

    def _download_single_book(
        self,
        book: BookRecord,
        adapter: BaseSourceAdapter,
    ) -> DownloadOutcome:
        if isinstance(adapter, SmartEduAdapter) and not book.parts:
            book = adapter.resolve_download_parts(book)

        target_path, rel_path = self.target_path_for(book)
        if self.dry_run:
            return DownloadOutcome(
                book=book,
                target_path=target_path,
                relative_path=rel_path,
                status="planned",
                bytes_written=book.expected_size or 0,
                merged_parts=max(1, len(book.parts)),
            )

        if not self.force and target_path.is_file():
            check = verify_pdf_file(
                target_path,
                expected_size=book.expected_size,
                expected_sha256=book.expected_sha256,
                compute_hash=True,
            )
            if check["valid"]:
                return DownloadOutcome(
                    book=book,
                    target_path=target_path,
                    relative_path=rel_path,
                    status="skipped",
                    bytes_written=check["size"],
                    sha256=check["sha256"],
                    verified=True,
                    merged_parts=max(1, len(book.parts)),
                )

        if not book.parts:
            return DownloadOutcome(
                book=book,
                target_path=target_path,
                relative_path=rel_path,
                status="failed",
                error="no_download_parts",
            )

        headers = adapter.download_headers(book)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        staged_pdf = target_path.with_suffix(target_path.suffix + ".part")
        temp_part_files: list[Path] = []

        try:
            if len(book.parts) == 1:
                part = book.parts[0]
                self.http.download_to_file(part.url, staged_pdf, extra_headers=headers)
            else:
                sorted_parts = sorted(book.parts, key=lambda p: p.part_index)
                for part in sorted_parts:
                    p_tmp = target_path.with_suffix(
                        f"{target_path.suffix}.part.{part.part_index}"
                    )
                    temp_part_files.append(p_tmp)
                    self.http.download_to_file(part.url, p_tmp, extra_headers=headers)

                with staged_pdf.open("wb") as out_fp:
                    for p_tmp in temp_part_files:
                        with p_tmp.open("rb") as in_fp:
                            shutil.copyfileobj(in_fp, out_fp, length=1024 * 1024)

            check = verify_pdf_file(
                staged_pdf,
                expected_size=book.expected_size,
                expected_sha256=book.expected_sha256,
                compute_hash=True,
            )
            if not check["valid"]:
                raise TextbookError(
                    f"下载后 PDF 校验失败 ({book.filename}): {', '.join(check['errors'])}"
                )

            os.replace(staged_pdf, target_path)
            return DownloadOutcome(
                book=book,
                target_path=target_path,
                relative_path=rel_path,
                status="downloaded",
                bytes_written=check["size"],
                sha256=check["sha256"],
                verified=True,
                merged_parts=len(book.parts),
            )
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403) and book.source == "smartedu":
                msg = (
                    f"HTTP {exc.code}: 国家智慧教育平台该 PDF 需要登录鉴权。"
                    "请通过 --token 或环境变量 SMARTEDU_ACCESS_TOKEN 提供本人合法 Access Token，"
                    "或改用免登录公开源 --source chinatextbook / --source chinatextbook-new。"
                )
            else:
                msg = f"HTTP {exc.code}: {exc.reason}"
            return DownloadOutcome(
                book=book,
                target_path=target_path,
                relative_path=rel_path,
                status="failed",
                merged_parts=len(book.parts),
                error=msg,
            )
        except Exception as exc:  # noqa: BLE001
            return DownloadOutcome(
                book=book,
                target_path=target_path,
                relative_path=rel_path,
                status="failed",
                merged_parts=len(book.parts),
                error=str(exc),
            )
        finally:
            if staged_pdf.exists():
                staged_pdf.unlink(missing_ok=True)
            for p_tmp in temp_part_files:
                if p_tmp.exists():
                    p_tmp.unlink(missing_ok=True)

    def run(
        self,
        books: Sequence[BookRecord],
        adapter: BaseSourceAdapter,
    ) -> list[DownloadOutcome]:
        if not books:
            return []

        outcomes: list[DownloadOutcome] = []
        if self.dry_run or self.workers == 1 or len(books) == 1:
            for b in books:
                outcomes.append(self._download_single_book(b, adapter))
        else:
            with ThreadPoolExecutor(max_workers=self.workers) as executor:
                future_map = {
                    executor.submit(self._download_single_book, b, adapter): b for b in books
                }
                for fut in as_completed(future_map):
                    outcomes.append(fut.result())

        # Deterministic output order matching input books
        order = {b.id: idx for idx, b in enumerate(books)}
        outcomes.sort(key=lambda o: order.get(o.book.id, 0))

        if not self.dry_run:
            self.write_manifest(outcomes, source_name=adapter.name)

        return outcomes

    def write_manifest(self, outcomes: Sequence[DownloadOutcome], source_name: str) -> Path:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = self.output_dir / "manifest.json"

        existing_by_rel: dict[str, dict[str, Any]] = {}
        if manifest_path.is_file():
            try:
                old = json.loads(manifest_path.read_text(encoding="utf-8"))
                for entry in old.get("books", []):
                    if isinstance(entry, dict) and entry.get("relative_path"):
                        existing_by_rel[entry["relative_path"]] = entry
            except (json.JSONDecodeError, OSError):
                pass

        for outcome in outcomes:
            existing_by_rel[outcome.relative_path] = outcome.to_manifest_entry()

        merged_books = sorted(existing_by_rel.values(), key=lambda e: e["relative_path"])
        manifest = {
            "schema_version": "1.0",
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": source_name,
            "output_dir": str(self.output_dir.resolve()),
            "layout": self.layout,
            "summary": {
                "total": len(merged_books),
                "downloaded": sum(1 for e in merged_books if e.get("status") == "downloaded"),
                "skipped": sum(1 for e in merged_books if e.get("status") == "skipped"),
                "failed": sum(1 for e in merged_books if e.get("status") == "failed"),
                "total_bytes": sum(int(e.get("bytes") or 0) for e in merged_books),
            },
            "books": merged_books,
        }
        tmp_manifest = manifest_path.with_suffix(".json.tmp")
        tmp_manifest.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(tmp_manifest, manifest_path)
        return manifest_path


# ---------------------------------------------------------------------------
# Verification & Adapter Factory
# ---------------------------------------------------------------------------


def verify_directory(directory: Path) -> dict[str, Any]:
    """Verify all PDF files under directory, cross-checking manifest.json if present."""
    if not directory.is_dir():
        raise TextbookError(f"目标目录不存在: {directory}")

    manifest_map: dict[str, dict[str, Any]] = {}
    manifest_path = directory / "manifest.json"
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            for entry in data.get("books", []):
                rel = entry.get("relative_path")
                if rel:
                    manifest_map[rel] = entry
        except (json.JSONDecodeError, OSError):
            pass

    pdfs = sorted(p for p in directory.rglob("*.pdf") if p.is_file())
    results = []
    valid_count = 0
    total_bytes = 0

    for pdf in pdfs:
        rel = pdf.relative_to(directory).as_posix()
        meta = manifest_map.get(rel, {})
        expected_size = meta.get("bytes") if meta.get("bytes") else None
        expected_sha = meta.get("sha256") if meta.get("sha256") else None
        res = verify_pdf_file(
            pdf,
            expected_size=expected_size,
            expected_sha256=expected_sha,
            compute_hash=True,
        )
        res["relative_path"] = rel
        if res["valid"]:
            valid_count += 1
        total_bytes += res["size"]
        results.append(res)

    return {
        "directory": str(directory.resolve()),
        "total_pdfs": len(pdfs),
        "valid_pdfs": valid_count,
        "invalid_pdfs": len(pdfs) - valid_count,
        "total_bytes": total_bytes,
        "manifest_present": manifest_path.is_file(),
        "files": results,
    }


def build_adapter(
    source: str,
    http: HttpClient,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    mirror: str | None = None,
    refresh_cache: bool = False,
    token: str | None = None,
) -> BaseSourceAdapter:
    if source == "chinatextbook":
        return ChinaTextbookAdapter(
            http=http, cache_dir=cache_dir, mirror=mirror, refresh_cache=refresh_cache
        )
    if source == "chinatextbook-new":
        return ChinaTextbookNewAdapter(
            http=http, cache_dir=cache_dir, mirror=mirror, refresh_cache=refresh_cache
        )
    if source == "smartedu":
        return SmartEduAdapter(
            http=http,
            cache_dir=cache_dir,
            mirror=mirror,
            refresh_cache=refresh_cache,
            access_token=token,
        )
    raise ValueError(f"Unsupported source: {source}")


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="textbook_downloader",
        description="多源 K12 与大学电子课本（PDF）检索、批量下载、分卷合并与完整性校验工具。",
    )
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR, help="元数据缓存目录")
    parser.add_argument("--refresh-cache", action="store_true", help="忽略本地缓存，强制拉取最新目录")
    parser.add_argument("--mirror", type=str, default=None, help="GitHub raw 加速镜像前缀")
    parser.add_argument("--token", type=str, default=None, help="SmartEdu Access Token（仅本人合法令牌）")
    parser.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 格式输出结果")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # sources
    subparsers.add_parser("sources", help="列出所有内置数据源与当前环境变量配置状态")

    # list
    p_list = subparsers.add_parser("list", help="浏览指定数据源下可用的学段 / 学科 / 版本目录")
    p_list.add_argument(
        "--source",
        choices=("chinatextbook", "chinatextbook-new", "smartedu"),
        default="chinatextbook",
    )
    p_list.add_argument("--stage", type=str, default=None, help="学段，如：小学、初中、高中")
    p_list.add_argument("--subject", type=str, default=None, help="学科，如：数学、语文、英语")

    # search
    p_search = subparsers.add_parser("search", help="按学段/学科/版本/年级/册次/关键词检索课本")
    p_search.add_argument(
        "--source",
        choices=("auto", "chinatextbook", "chinatextbook-new", "smartedu", "all"),
        default="auto",
    )
    p_search.add_argument("--prefer-new", action="store_true", help="auto 模式下优先检索 2022 课标新版")
    p_search.add_argument("--stage", type=str, default=None)
    p_search.add_argument("--subject", type=str, default=None)
    p_search.add_argument("--edition", type=str, default=None)
    p_search.add_argument("--grade", type=str, default=None)
    p_search.add_argument("--volume", type=str, default=None)
    p_search.add_argument("--keyword", type=str, default=None)

    # download
    p_dl = subparsers.add_parser("download", help="批量下载或按 URL 下载电子课本 PDF")
    p_dl.add_argument(
        "--source",
        choices=("auto", "chinatextbook", "chinatextbook-new", "smartedu"),
        default="auto",
    )
    p_dl.add_argument("--prefer-new", action="store_true", help="auto 模式下优先下载 2022 课标新版")
    p_dl.add_argument("--stage", type=str, default=None)
    p_dl.add_argument("--subject", type=str, default=None)
    p_dl.add_argument("--edition", type=str, default=None)
    p_dl.add_argument("--grade", type=str, default=None)
    p_dl.add_argument("--volume", type=str, default=None)
    p_dl.add_argument("--keyword", type=str, default=None)
    p_dl.add_argument(
        "--url",
        action="append",
        default=[],
        help="国家中小学智慧教育平台电子课本预览页 URL 或 contentId（可重复指定）",
    )
    p_dl.add_argument("--output", "-o", type=Path, required=True, help="本地保存目录")
    p_dl.add_argument(
        "--layout",
        choices=("structured", "flat"),
        default="structured",
        help="归档方式：structured（学段/学科/版本/书名）或 flat（平铺）",
    )
    p_dl.add_argument("--workers", type=int, default=4, help="并发下载线程数（默认 4）")
    p_dl.add_argument("--dry-run", action="store_true", help="只读预检，不写入任何文件")
    p_dl.add_argument("--force", action="store_true", help="覆盖已存在的同名文件")

    # verify
    p_ver = subparsers.add_parser("verify", help="校验目录内全部 PDF 完整性与 manifest.json")
    p_ver.add_argument("--dir", "-d", type=Path, required=True, help="待校验的本地目录")

    return parser


def _resolve_auto_search(
    args: argparse.Namespace,
    http: HttpClient,
) -> tuple[BaseSourceAdapter, list[BookRecord]]:
    if args.source == "auto":
        order = ["chinatextbook-new", "chinatextbook"] if args.prefer_new else ["chinatextbook"]
        last_adapter = build_adapter(
            order[0],
            http=http,
            cache_dir=args.cache_dir,
            mirror=args.mirror,
            refresh_cache=args.refresh_cache,
            token=args.token,
        )
        for src in order:
            adapter = build_adapter(
                src,
                http=http,
                cache_dir=args.cache_dir,
                mirror=args.mirror,
                refresh_cache=args.refresh_cache,
                token=args.token,
            )
            last_adapter = adapter
            try:
                books = adapter.search(
                    stage=args.stage,
                    subject=args.subject,
                    edition=args.edition,
                    grade=args.grade,
                    volume=args.volume,
                    keyword=args.keyword,
                )
            except TextbookError:
                if src != order[-1]:
                    continue
                raise
            if books:
                return adapter, books
        return last_adapter, []

    adapter = build_adapter(
        args.source,
        http=http,
        cache_dir=args.cache_dir,
        mirror=args.mirror,
        refresh_cache=args.refresh_cache,
        token=args.token,
    )
    books = adapter.search(
        stage=args.stage,
        subject=args.subject,
        edition=args.edition,
        grade=args.grade,
        volume=args.volume,
        keyword=args.keyword,
    )
    return adapter, books


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    http = HttpClient()

    try:
        if args.command == "sources":
            payload = {
                "sources": [
                    {"name": ChinaTextbookAdapter.name, "description": ChinaTextbookAdapter.description},
                    {
                        "name": ChinaTextbookNewAdapter.name,
                        "description": ChinaTextbookNewAdapter.description,
                    },
                    {"name": SmartEduAdapter.name, "description": SmartEduAdapter.description},
                ],
                "env": {
                    "GITHUB_TOKEN_set": bool(os.environ.get("GITHUB_TOKEN")),
                    "GITHUB_RAW_MIRROR": os.environ.get("GITHUB_RAW_MIRROR", ""),
                    "SMARTEDU_ACCESS_TOKEN_set": bool(
                        args.token or os.environ.get("SMARTEDU_ACCESS_TOKEN")
                    ),
                },
            }
            if args.as_json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                for src in payload["sources"]:
                    print(f"- {src['name']}: {src['description']}")
                print(
                    f"\nEnv: GITHUB_TOKEN={'set' if payload['env']['GITHUB_TOKEN_set'] else 'unset'}, "
                    f"SMARTEDU_ACCESS_TOKEN={'set' if payload['env']['SMARTEDU_ACCESS_TOKEN_set'] else 'unset'}"
                )
            return 0

        if args.command == "list":
            adapter = build_adapter(
                args.source,
                http=http,
                cache_dir=args.cache_dir,
                mirror=args.mirror,
                refresh_cache=args.refresh_cache,
                token=args.token,
            )
            cats = adapter.list_categories(stage=args.stage, subject=args.subject)
            if args.as_json:
                print(json.dumps({"source": adapter.name, **cats}, ensure_ascii=False, indent=2))
            else:
                print(f"[{adapter.name}] 目录列表:")
                for k, vals in cats.items():
                    print(f"  {k}: {', '.join(vals) if vals else '(空)'}")
            return 0

        if args.command == "search":
            if args.source == "all":
                all_books: list[BookRecord] = []
                for src in ("chinatextbook-new", "chinatextbook", "smartedu"):
                    if src == "chinatextbook" and not args.stage:
                        continue
                    adapter = build_adapter(
                        src,
                        http=http,
                        cache_dir=args.cache_dir,
                        mirror=args.mirror,
                        refresh_cache=args.refresh_cache,
                        token=args.token,
                    )
                    all_books.extend(
                        adapter.search(
                            stage=args.stage,
                            subject=args.subject,
                            edition=args.edition,
                            grade=args.grade,
                            volume=args.volume,
                            keyword=args.keyword,
                        )
                    )
                books = all_books
            else:
                _, books = _resolve_auto_search(args, http)

            if args.as_json:
                print(
                    json.dumps(
                        {"count": len(books), "books": [b.to_dict() for b in books]},
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            else:
                print(f"共匹配 {len(books)} 册教材:")
                for idx, b in enumerate(books, 1):
                    split_tag = f" [分卷x{len(b.parts)}]" if b.is_split else ""
                    meta = "/".join(x for x in (b.stage, b.subject, b.edition) if x)
                    print(
                        f"  {idx:2d}. [{b.source}] {b.title} ({meta}) "
                        f"| {format_bytes(b.expected_size)}{split_tag}"
                    )
            return 0

        if args.command == "download":
            if args.url:
                adapter: BaseSourceAdapter = build_adapter(
                    "smartedu",
                    http=http,
                    cache_dir=args.cache_dir,
                    mirror=args.mirror,
                    refresh_cache=args.refresh_cache,
                    token=args.token,
                )
                assert isinstance(adapter, SmartEduAdapter)
                books = [adapter.resolve_url_or_id(u) for u in args.url]
            else:
                adapter, books = _resolve_auto_search(args, http)

            engine = DownloadEngine(
                http=http,
                output_dir=args.output,
                layout=args.layout,
                workers=args.workers,
                force=args.force,
                dry_run=args.dry_run,
            )
            outcomes = engine.run(books, adapter)

            if args.as_json:
                payload = {
                    "dry_run": args.dry_run,
                    "source": adapter.name,
                    "output": str(args.output.resolve()),
                    "count": len(outcomes),
                    "outcomes": [o.to_manifest_entry() for o in outcomes],
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                mode_label = "预检 (DRY-RUN)" if args.dry_run else "下载完成"
                total_bytes = sum(o.bytes_written for o in outcomes)
                print(f"[{adapter.name}] {mode_label}: 共 {len(outcomes)} 册，总计 {format_bytes(total_bytes)}")
                for o in outcomes:
                    extra = f" (合并 {o.merged_parts} 分卷)" if o.merged_parts > 1 else ""
                    err = f" | ERROR: {o.error}" if o.error else ""
                    print(
                        f"  - [{o.status}] {o.relative_path} ({format_bytes(o.bytes_written)}){extra}{err}"
                    )

            has_failure = any(o.status == "failed" for o in outcomes)
            return 1 if has_failure else 0

        if args.command == "verify":
            report = verify_directory(args.dir)
            if args.as_json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print(
                    f"目录校验: {report['directory']}\n"
                    f"  PDF 总数: {report['total_pdfs']} | 通过: {report['valid_pdfs']} | "
                    f"异常: {report['invalid_pdfs']} | 总大小: {format_bytes(report['total_bytes'])}"
                )
                for item in report["files"]:
                    flag = "OK" if item["valid"] else f"FAIL({','.join(item['errors'])})"
                    print(f"  - [{flag}] {item['relative_path']} ({format_bytes(item['size'])})")
            return 0 if report["invalid_pdfs"] == 0 else 1

        return 0
    except TextbookError as exc:
        if args.as_json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
