#!/usr/bin/env python3
"""Convert a textbook PDF to source-faithful Markdown via MinerU forced OCR.

Hardened with MAX_PAGES = 80 cloud chunking cap to prevent MinerU timeouts on large books.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlparse, urlsplit

DEFAULT_ENV_FILE = Path("/Users/oven/Documents/Mathematics-Knowledge-code/.env")
DEFAULT_BASE_URL = "https://mineru.net"
MAX_PAGES = 80  # Hardened 80-page cloud OCR safety cap
MAX_BYTES = 200 * 1024 * 1024
BATCH_SIZE = 50
ACTIVE_STATES = {"waiting-file", "pending", "running", "converting"}
TERMINAL_STATES = {"done", "failed"}
IMAGE_LINK_RE = re.compile(r"(!\[[^\]]*\]\()([^)]+)(\))")
HTML_IMAGE_LINK_RE = re.compile(r"""(<img\b[^>]*?\bsrc=["'])([^"']+)(["'])""", re.I)


class ConversionError(RuntimeError):
    pass


class ConfigurationError(ConversionError):
    pass


class MineruError(ConversionError):
    pass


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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def load_settings(args: argparse.Namespace) -> Settings:
    values = parse_env_file(Path(args.env_file).expanduser().resolve())
    api_key = os.environ.get("MINERU_API_KEY") or values.get("MINERU_API_KEY", "")
    if not api_key:
        raise ConfigurationError(
            f"MINERU_API_KEY is missing from environment and {args.env_file}"
        )
    base_url = (args.base_url or values.get("MINERU_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    if base_url.endswith("/api/v4"):
        base_url = base_url[: -len("/api/v4")]
    return Settings(
        api_key=api_key,
        base_url=base_url,
        poll_interval=args.poll_interval,
        max_polls=args.max_polls,
        request_timeout=args.request_timeout,
    )


def pdf_page_count(path: Path) -> int:
    try:
        from pypdf import PdfReader
    except Exception as exc:
        raise ConfigurationError("PDF conversion requires pypdf in the Python runtime") from exc
    count = len(PdfReader(str(path)).pages)
    if count < 1:
        raise ConfigurationError(f"PDF has no pages: {path}")
    return count


def write_pdf_range(source: Path, target: Path, start_page: int, end_page: int) -> None:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(source))
    writer = PdfWriter()
    for idx in range(start_page - 1, end_page):
        writer.add_page(reader.pages[idx])
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as stream:
        writer.write(stream)


def make_data_id(source: Path, index: int, count: int) -> str:
    digest = hashlib.sha1(
        f"{source.resolve()}:{source.stat().st_size}:{source.stat().st_mtime_ns}".encode("utf-8")
    ).hexdigest()[:16]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", source.stem).strip("._-") or "book"
    return f"{stem}.{digest}.{index:03d}-of-{count:03d}"[:128]


def prepare_parts(source: Path, temp_dir: Path, max_pages: int = MAX_PAGES) -> list[PdfPart]:
    page_count = pdf_page_count(source)
    if page_count <= max_pages and source.stat().st_size <= MAX_BYTES:
        return [
            PdfPart(
                path=source,
                index=1,
                count=1,
                start_page=1,
                end_page=page_count,
                data_id=make_data_id(source, 1, 1),
            )
        ]
    ranges = [(s, min(s + max_pages - 1, page_count)) for s in range(1, page_count + 1, max_pages)]
    parts: list[PdfPart] = []
    for idx, (sp, ep) in enumerate(ranges, start=1):
        part_path = temp_dir / f"{source.stem}.part-{idx:03d}.pdf"
        write_pdf_range(source, part_path, sp, ep)
        parts.append(
            PdfPart(
                path=part_path,
                index=idx,
                count=len(ranges),
                start_page=sp,
                end_page=ep,
                data_id=make_data_id(source, idx, len(ranges)),
            )
        )
    return parts


class MineruClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    @property
    def auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }

    def request_json(
        self, method: str, url: str, action: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib_request.Request(url, data=body, headers=self.auth_headers, method=method)
        try:
            with urllib_request.urlopen(req, timeout=self.settings.request_timeout) as resp:
                raw = resp.read()
        except urllib_error.HTTPError as exc:
            raise MineruError(f"{action} HTTP {exc.code}") from exc
        except urllib_error.URLError as exc:
            raise MineruError(f"{action} failed: {exc.reason}") from exc
        parsed = json.loads(raw.decode("utf-8"))
        if parsed.get("code") != 0:
            raise MineruError(f"{action} code {parsed.get('code')}: {parsed.get('msg', '')}")
        return parsed

    def request_upload_urls(self, parts: list[PdfPart]) -> tuple[str, list[str]]:
        payload = {
            "files": [{"name": p.path.name, "data_id": p.data_id, "is_ocr": True} for p in parts],
            "model_version": "vlm",
            "language": "ch",
            "enable_formula": True,
            "enable_table": True,
        }
        body = self.request_json("POST", f"{self.settings.base_url}/api/v4/file-urls/batch", "Upload URL", payload)
        data = body.get("data") or {}
        batch_id, urls = data.get("batch_id"), data.get("file_urls") or []
        if not batch_id or len(urls) != len(parts):
            raise MineruError("Upload URL mismatch")
        return str(batch_id), [str(u) for u in urls]

    def upload(self, url: str, part: PdfPart) -> None:
        parsed = urlsplit(url)
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(parsed.hostname, parsed.port, timeout=self.settings.request_timeout)
        path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        try:
            conn.putrequest("PUT", path)
            conn.putheader("Content-Length", str(part.path.stat().st_size))
            conn.endheaders()
            with part.path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    conn.send(block)
            resp = conn.getresponse()
            status = resp.status
            resp.read()
        finally:
            conn.close()
        if status != 200:
            raise MineruError(f"Upload failed part {part.index}: HTTP {status}")

    def poll(self, batch_id: str) -> list[dict[str, Any]]:
        url = f"{self.settings.base_url}/api/v4/extract-results/batch/{batch_id}"
        for _ in range(1, self.settings.max_polls + 1):
            body = self.request_json("GET", url, "Batch poll")
            results = (body.get("data") or {}).get("extract_result") or []
            states = [str(item.get("state", "")) for item in results]
            if results and all(s in TERMINAL_STATES for s in states):
                return results
            time.sleep(self.settings.poll_interval)
        raise MineruError(f"MinerU polling timed out: {batch_id}")

    def download(self, url: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with urllib_request.urlopen(urllib_request.Request(url, method="GET"), timeout=self.settings.request_timeout) as resp:
            with target.open("wb") as stream:
                shutil.copyfileobj(resp, stream, length=1024 * 1024)


def _rewrite_images(content: str, image_map: dict[str, str]) -> str:
    def _rel_images(dest: str) -> str | None:
        clean = dest.strip().strip("<>")
        parsed = urlparse(clean)
        if parsed.scheme or clean.startswith("#"):
            return None
        parts = Path(parsed.path.replace("\\", "/")).parts
        low = [p.lower() for p in parts]
        if "images" not in low:
            return None
        rem = parts[low.index("images") + 1 :]
        return str(Path(*rem)) if rem else None

    content = IMAGE_LINK_RE.sub(
        lambda m: f"{m.group(1)}{image_map[_rel_images(m.group(2))]}{m.group(3)}"
        if _rel_images(m.group(2)) in image_map
        else m.group(0),
        content,
    )
    content = HTML_IMAGE_LINK_RE.sub(
        lambda m: f"![]({image_map[_rel_images(m.group(2))]})"
        if _rel_images(m.group(2)) in image_map
        else m.group(0),
        content,
    )
    return content


def convert_pdf_to_markdown(source: Path, output_path: Path, settings: Settings) -> dict[str, Any]:
    source = source.expanduser().resolve()
    output_path = output_path.expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    target_images_dir = output_path.parent / "images"
    target_images_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="chunks-ocr-") as tmp:
        temp_dir = Path(tmp)
        client = MineruClient(settings)
        parts = prepare_parts(source, temp_dir)
        part_results: dict[int, str] = {}
        image_count = 0

        for idx in range(0, len(parts), BATCH_SIZE):
            batch = parts[idx : idx + BATCH_SIZE]
            batch_id, urls = client.request_upload_urls(batch)
            for p, u in zip(batch, urls):
                client.upload(u, p)
            res_map = {str(item.get("data_id")): item for item in client.poll(batch_id)}
            for p in batch:
                entry = res_map.get(p.data_id)
                if not entry or entry.get("state") != "done" or not entry.get("full_zip_url"):
                    raise ConversionError(f"MinerU failed for part {p.index}: {entry}")
                zip_dest = temp_dir / f"part-{p.index:03d}.zip"
                client.download(str(entry["full_zip_url"]), zip_dest)
                ex_dir = temp_dir / f"ex-{p.index:03d}"
                with zipfile.ZipFile(zip_dest) as zf:
                    zf.extractall(ex_dir)
                mds = sorted(ex_dir.rglob("*.md"), key=lambda x: len(x.parts))
                if not mds:
                    raise ConversionError(f"No Markdown in part {p.index}")
                raw_text = mds[0].read_text(encoding="utf-8-sig", errors="replace")
                img_map: dict[str, str] = {}
                for item in ex_dir.rglob("*"):
                    if item.is_file() and "images" in [s.lower() for s in item.relative_to(ex_dir).parts]:
                        rel_parts = item.relative_to(ex_dir).parts
                        sub = Path(*rel_parts[[s.lower() for s in rel_parts].index("images") + 1 :])
                        new_name = f"part{p.index:03d}_{sub.name}"
                        shutil.copy2(item, target_images_dir / new_name)
                        img_map[str(sub)] = f"images/{new_name}"
                        image_count += 1
                part_results[p.index] = _rewrite_images(raw_text, img_map)

        full_md = "\n\n".join(part_results[k].strip() for k in sorted(part_results) if part_results[k].strip()) + "\n"
        output_path.write_text(full_md, encoding="utf-8")
        return {
            "status": "passed",
            "source_pdf": str(source),
            "source_sha256": sha256_file(source),
            "output_markdown": str(output_path),
            "output_sha256": sha256_file(output_path),
            "page_count": pdf_page_count(source),
            "part_count": len(parts),
            "max_pages_per_part": MAX_PAGES,
            "image_count": image_count,
            "line_count": len(full_md.splitlines()),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--base-url", type=str)
    parser.add_argument("--poll-interval", type=float, default=5.0)
    parser.add_argument("--max-polls", type=int, default=120)
    parser.add_argument("--request-timeout", type=float, default=60.0)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    report = convert_pdf_to_markdown(args.source, args.output, load_settings(args))
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
