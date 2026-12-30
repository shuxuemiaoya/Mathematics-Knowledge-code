"""Standalone MinerU v4 HTTP client & PDF range helpers for book-cardification.

Zero dependency on deprecated `question-type-graph`. Uses Python stdlib plus
PyMuPDF (`pymupdf`/`fitz`) or `pypdf` for PDF inspection and page slicing.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit

DEFAULT_BASE_URL = "https://mineru.net"
MAX_PAGES = 50
MAX_BYTES = 200 * 1024 * 1024
ACTIVE_STATES = {"waiting-file", "pending", "running", "converting"}
TERMINAL_STATES = {"done", "failed"}


class MineruError(RuntimeError):
    """Raised when MinerU API operations fail."""


class ConfigurationError(RuntimeError):
    """Raised when credentials or PDF dependencies are missing."""


@dataclass(frozen=True)
class PdfPart:
    path: Path
    index: int
    count: int
    start_page: int
    end_page: int
    data_id: str


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    poll_interval: float
    max_polls: int
    request_timeout: float
    language: str


def parse_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            result[key.strip()] = value.strip().strip("\"'")
    return result


def _ancestors(path: Path) -> Iterable[Path]:
    current = path.resolve()
    if current.is_file():
        current = current.parent
    yield current
    yield from current.parents


def env_file_candidates(profile_path: Path) -> list[Path]:
    package_file = Path(__file__).resolve()
    roots = [profile_path.resolve().parent, package_file.parent]
    candidates: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        for parent in _ancestors(root):
            candidate = (parent / ".env").resolve()
            key = str(candidate)
            if key not in seen:
                candidates.append(candidate)
                seen.add(key)
    return candidates


def resolve_env_file(profile_path: Path, explicit: str | Path | None = None) -> Path | None:
    configured = explicit or os.environ.get("MINERU_ENV_FILE") or os.environ.get("QUESTION_TYPE_GRAPH_ENV_FILE")
    if configured:
        path = Path(configured).expanduser().resolve()
        if not path.is_file():
            raise ConfigurationError(f"Configured environment file does not exist: {path}")
        return path
    return next((path for path in env_file_candidates(profile_path) if path.is_file()), None)


def load_settings(args: argparse.Namespace, profile: dict[str, Any] | None = None) -> Settings:
    profile = profile or {}
    profile_path = Path(str(profile.get("_profile_path") or Path.cwd() / "profile.json"))
    env_path = resolve_env_file(profile_path, getattr(args, "env_file", None))
    env = parse_env_file(env_path) if env_path else {}
    api_key = os.environ.get("MINERU_API_KEY") or env.get("MINERU_API_KEY", "")
    if not api_key:
        raise ConfigurationError("MINERU_API_KEY is missing from the environment and configured .env")
    base_url = (getattr(args, "base_url", None) or env.get("MINERU_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    if base_url.endswith("/api/v4"):
        base_url = base_url[:-7]
    profile_language = str(profile.get("language", "")).strip().casefold().replace("_", "-")
    language = getattr(args, "language", None) or (
        "ch" if profile_language == "ch" or profile_language.startswith("zh") else "en"
    )
    return Settings(
        api_key,
        base_url,
        float(getattr(args, "poll_interval", 10.0)),
        int(getattr(args, "max_polls", 180)),
        float(getattr(args, "request_timeout", 120.0)),
        language,
    )


def pdf_page_count(path: Path) -> int:
    try:
        import pymupdf
        doc = pymupdf.open(str(path))
        count = doc.page_count
        doc.close()
        return count
    except Exception:
        pass
    try:
        import fitz
        doc = fitz.open(str(path))
        count = doc.page_count
        doc.close()
        return count
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        count = len(PdfReader(str(path)).pages)
        if count >= 1:
            return count
    except Exception:
        pass
    try:
        data = path.read_bytes()
        if data.startswith(b"%PDF"):
            count = len(re.findall(rb"/Type\s*/Page\b(?!\s*s)", data))
            if count >= 1:
                return count
            counts = [int(m) for m in re.findall(rb"/Count\s+(\d{1,5})\b", data)]
            if counts and max(counts) >= 1:
                return max(counts)
    except Exception:
        pass
    if shutil.which("osascript"):
        try:
            import subprocess

            script = (
                'ObjC.import("Quartz");'
                "function run(argv){"
                "var url=$.NSURL.fileURLWithPath(argv[0]);"
                "var doc=$.PDFDocument.alloc.initWithURL(url);"
                "return doc?String(doc.pageCount):'0';}"
            )
            proc = subprocess.run(
                ["osascript", "-l", "JavaScript", "-e", script, str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            val = int((proc.stdout or "0").strip())
            if val >= 1:
                return val
        except Exception:
            pass
    raise ConfigurationError(f"Cannot inspect PDF {path}: no PDF backend available")


def write_pdf_range(source: Path, target: Path, start_page: int, end_page: int) -> None:
    try:
        import pymupdf
        doc = pymupdf.open(str(source))
        new_doc = pymupdf.open()
        new_doc.insert_pdf(doc, from_page=start_page - 1, to_page=end_page - 1)
        target.parent.mkdir(parents=True, exist_ok=True)
        new_doc.save(str(target))
        new_doc.close()
        doc.close()
        return
    except Exception:
        pass
    try:
        import fitz
        doc = fitz.open(str(source))
        new_doc = fitz.open()
        new_doc.insert_pdf(doc, from_page=start_page - 1, to_page=end_page - 1)
        target.parent.mkdir(parents=True, exist_ok=True)
        new_doc.save(str(target))
        new_doc.close()
        doc.close()
        return
    except Exception:
        pass
    try:
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(str(source))
        writer = PdfWriter()
        for index in range(start_page - 1, end_page):
            writer.add_page(reader.pages[index])
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as stream:
            writer.write(stream)
    except Exception as exc:
        raise ConfigurationError(f"Cannot split PDF {source}: {exc}") from exc


def audit_printed_page_continuity(provenance_root: Path) -> dict[str, Any]:
    """Detect missing printed pages inside the source PDF from MinerU footer/page_number provenance."""
    if not provenance_root.is_dir():
        return {"checked": False, "reason": "missing-provenance-root", "missing_printed_pages": [], "gaps": []}

    page_candidates: list[tuple[int, list[int]]] = []
    global_pdf_page = 0
    part_dirs = sorted(p for p in provenance_root.rglob("part-*") if p.is_dir())
    if not part_dirs:
        part_dirs = [provenance_root]

    for part_dir in part_dirs:
        jsons = sorted(part_dir.glob("*.json"))
        if not jsons:
            continue
        best: list[dict[str, Any]] = []
        for jpath in jsons:
            try:
                loaded = json.loads(jpath.read_text(encoding="utf-8-sig"))
            except Exception:
                continue
            if isinstance(loaded, list) and len(loaded) > len(best):
                best = loaded
        by_page: dict[int, list[dict[str, Any]]] = {}
        for blk in best:
            if isinstance(blk, dict):
                by_page.setdefault(int(blk.get("page_idx", 0)), []).append(blk)
        for pidx in sorted(by_page):
            global_pdf_page += 1
            blks = by_page[pidx]
            foot_texts = [
                str(b.get("text") or "")
                for b in blks
                if b.get("type") in {"footer", "page_number"}
                or (isinstance(b.get("bbox"), list) and len(b["bbox"]) == 4 and int(b["bbox"][1]) >= 920)
            ]
            nums: list[int] = []
            for ft in foot_texts:
                for m in re.findall(r"(?<!\d)0*(\d{1,4})(?!\d)", ft):
                    val = int(m)
                    if 1 <= val <= 1500:
                        nums.append(val)
            page_candidates.append((global_pdf_page, nums))

    sequence: list[tuple[int, int]] = []
    for idx_cand, (gpage, nums) in enumerate(page_candidates):
        if not nums:
            continue
        if not sequence:
            if 1 in nums:
                sequence.append((gpage, 1))
            else:
                future_nums = {m for _, fn in page_candidates[idx_cand + 1 : idx_cand + 4] for m in fn}
                confirmed = [n for n in nums if any((n + d) in future_nums for d in range(1, 6))]
                if confirmed:
                    sequence.append((gpage, min(confirmed)))
            continue
        prev_printed = sequence[-1][1]
        exp = prev_printed + 1
        valid = [n for n in nums if prev_printed < n <= prev_printed + 25]
        if valid:
            chosen = min(valid, key=lambda n: abs(n - exp))
            sequence.append((gpage, chosen))

    gaps: list[dict[str, Any]] = []
    missing_pages: list[int] = []
    for idx in range(1, len(sequence)):
        gp1, pr1 = sequence[idx - 1]
        gp2, pr2 = sequence[idx]
        if pr2 > pr1 + 1:
            miss = list(range(pr1 + 1, pr2))
            missing_pages.extend(miss)
            gaps.append({
                "after_pdf_page": gp1,
                "before_pdf_page": gp2,
                "after_printed_page": pr1,
                "before_printed_page": pr2,
                "missing": miss,
            })

    return {
        "checked": True,
        "total_pdf_pages": global_pdf_page,
        "matched_printed_pages": len(sequence),
        "printed_start": sequence[0][1] if sequence else None,
        "printed_end": sequence[-1][1] if sequence else None,
        "gap_count": len(gaps),
        "missing_printed_pages": missing_pages,
        "gaps": gaps,
    }


def build_payload(parts: list[PdfPart], language: str) -> dict[str, Any]:
    return {
        "files": [{"name": part.path.name, "data_id": part.data_id, "is_ocr": True} for part in parts],
        "model_version": "vlm",
        "language": language,
        "enable_formula": True,
        "enable_table": True,
    }


class Client:
    def __init__(self, settings: Settings):
        self.settings = settings

    def json_request(self, method: str, endpoint: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        request = urllib_request.Request(
            f"{self.settings.base_url}{endpoint}",
            data=body,
            headers={"Authorization": f"Bearer {self.settings.api_key}", "Content-Type": "application/json"},
            method=method,
        )
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                with urllib_request.urlopen(request, timeout=self.settings.request_timeout) as response:
                    raw = response.read()
                    status = response.status
                break
            except urllib_error.HTTPError as exc:
                if exc.code < 500 or attempt == 3:
                    raise MineruError(f"MinerU returned HTTP {exc.code}") from exc
                last_error = exc
            except (urllib_error.URLError, http.client.RemoteDisconnected, TimeoutError, ConnectionError) as exc:
                last_error = exc
                if attempt == 3:
                    reason = getattr(exc, "reason", str(exc))
                    raise MineruError(f"MinerU request failed after retries: {reason}") from exc
            time.sleep(float(attempt))
        else:
            raise MineruError(f"MinerU request failed after retries: {last_error}")
        if status != 200:
            raise MineruError(f"MinerU returned HTTP {status}")
        try:
            value = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise MineruError("MinerU returned invalid JSON") from exc
        if value.get("code") != 0:
            raise MineruError(f"MinerU code {value.get('code')}: {value.get('msg', '')}")
        return value

    def upload_urls(self, parts: list[PdfPart]) -> tuple[str, list[str]]:
        value = self.json_request("POST", "/api/v4/file-urls/batch", build_payload(parts, self.settings.language))
        data = value.get("data") or {}
        batch_id, urls = data.get("batch_id"), data.get("file_urls") or []
        if not batch_id or len(urls) != len(parts):
            raise MineruError("Upload URL response is incomplete")
        return str(batch_id), [str(url) for url in urls]

    def upload(self, url: str, part: PdfPart) -> None:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise MineruError("MinerU returned an invalid signed upload URL")
        connection_type = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(parsed.hostname, parsed.port, timeout=self.settings.request_timeout)
        target = parsed.path or "/"
        if parsed.query:
            target += f"?{parsed.query}"
        try:
            connection.putrequest("PUT", target)
            connection.putheader("Content-Length", str(part.path.stat().st_size))
            connection.endheaders()
            with part.path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    connection.send(block)
            response = connection.getresponse()
            status = response.status
            response.read()
        finally:
            connection.close()
        if status != 200:
            raise MineruError(f"Upload failed for part {part.index}: HTTP {status}")

    def poll(self, batch_id: str) -> list[dict[str, Any]]:
        for attempt in range(1, self.settings.max_polls + 1):
            value = self.json_request("GET", f"/api/v4/extract-results/batch/{batch_id}")
            results = (value.get("data") or {}).get("extract_result") or []
            states = [str(item.get("state", "")) for item in results]
            if results and all(state in TERMINAL_STATES for state in states):
                return results
            if any(state not in ACTIVE_STATES | TERMINAL_STATES for state in states):
                raise MineruError(f"Unknown MinerU states: {states}")
            print(f"MinerU poll {attempt}/{self.settings.max_polls}: {states or ['waiting']}", file=sys.stderr)
            time.sleep(self.settings.poll_interval)
        raise MineruError("MinerU polling timed out")

    def download(self, url: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urllib_request.urlopen(urllib_request.Request(url, method="GET"), timeout=self.settings.request_timeout) as response, target.open("wb") as stream:
                if response.status != 200:
                    raise MineruError(f"Result download returned HTTP {response.status}")
                shutil.copyfileobj(response, stream, length=1024 * 1024)
        except urllib_error.URLError as exc:
            raise MineruError(f"Result download failed: {exc.reason}") from exc
