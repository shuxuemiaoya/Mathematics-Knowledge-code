"""Unit tests for the textbook-downloader skill."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent
    / "skills"
    / "textbook-downloader"
    / "scripts"
    / "textbook_downloader.py"
)
SPEC = importlib.util.spec_from_file_location("textbook_downloader", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
td = importlib.util.module_from_spec(SPEC)
sys.modules["textbook_downloader"] = td
SPEC.loader.exec_module(td)


SAMPLE_PDF_PART1 = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
SAMPLE_PDF_PART2 = b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
SAMPLE_PDF = SAMPLE_PDF_PART1 + SAMPLE_PDF_PART2
SAMPLE_PDF_SHA256 = hashlib.sha256(SAMPLE_PDF).hexdigest()


class FakeHttpClient(td.HttpClient):
    """Deterministic in-memory HTTP client for offline unit tests."""

    def __init__(
        self,
        json_map: dict[str, object] | None = None,
        bytes_map: dict[str, bytes] | None = None,
        error_map: dict[str, Exception] | None = None,
    ) -> None:
        super().__init__(max_retries=1)
        self.json_map = json_map or {}
        self.bytes_map = bytes_map or {}
        self.error_map = error_map or {}
        self.requested_urls: list[str] = []
        self.download_headers_seen: list[dict[str, str]] = []

    def get_json(self, url: str, extra_headers=None):
        self.requested_urls.append(url)
        if url in self.error_map:
            raise self.error_map[url]
        for key, val in self.json_map.items():
            if key in url:
                return val
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    def download_to_file(self, url: str, dest: Path, extra_headers=None) -> int:
        self.requested_urls.append(url)
        self.download_headers_seen.append(dict(extra_headers or {}))
        if url in self.error_map:
            raise self.error_map[url]
        for key, payload in self.bytes_map.items():
            if key in url:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(payload)
                return len(payload)
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)


class TestHelpers(unittest.TestCase):
    def test_sanitize_and_normalize(self) -> None:
        self.assertEqual(td.sanitize_filename('数学/一年级:上册?'), "数学_一年级_上册_.pdf")
        self.assertEqual(td.sanitize_filename("book.PDF"), "book.PDF")
        self.assertEqual(td.normalize_grade(1), "一年级")
        self.assertEqual(td.normalize_grade("6年级"), "六年级")
        self.assertEqual(td.normalize_volume("上"), "上册")
        self.assertEqual(td.normalize_volume("全册"), "全一册")
        self.assertEqual(
            td.infer_grade_and_volume("义务教育教科书·数学三年级下册"), ("三年级", "下册")
        )

    def test_apply_mirror(self) -> None:
        raw = "https://raw.githubusercontent.com/TapXWorld/ChinaTextbook/master/a.pdf"
        self.assertEqual(
            td.apply_mirror(raw, "https://gh-proxy.com"),
            "https://gh-proxy.com/" + raw,
        )
        other = "https://r1-ndr.ykt.cbern.com.cn/a.pdf"
        self.assertEqual(td.apply_mirror(other, "https://gh-proxy.com"), other)

    def test_verify_pdf_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            valid_pdf = Path(tmp) / "ok.pdf"
            valid_pdf.write_bytes(SAMPLE_PDF)
            res = td.verify_pdf_file(
                valid_pdf,
                expected_size=len(SAMPLE_PDF),
                expected_sha256=SAMPLE_PDF_SHA256,
            )
            self.assertTrue(res["valid"])
            self.assertTrue(res["valid_header"])
            self.assertTrue(res["valid_eof"])
            self.assertTrue(res["size_match"])
            self.assertTrue(res["sha256_match"])

            bad_pdf = Path(tmp) / "bad.pdf"
            bad_pdf.write_bytes(b"<html>not a pdf</html>")
            res_bad = td.verify_pdf_file(bad_pdf)
            self.assertFalse(res_bad["valid"])
            self.assertIn("invalid_pdf_header", res_bad["errors"])
            self.assertIn("missing_pdf_eof", res_bad["errors"])


class TestChinaTextbookAdapterAndMerge(unittest.TestCase):
    def test_split_pdf_grouping_download_merge_and_idempotency(self) -> None:
        items = [
            {
                "type": "file",
                "name": "义务教育教科书·数学二年级上册.pdf.2",
                "path": "小学/数学/北师大版/义务教育教科书·数学二年级上册.pdf.2",
                "size": len(SAMPLE_PDF_PART2),
                "download_url": "https://raw.githubusercontent.com/TapXWorld/ChinaTextbook/master/book2.pdf.2",
            },
            {
                "type": "file",
                "name": "义务教育教科书·数学二年级上册.pdf.1",
                "path": "小学/数学/北师大版/义务教育教科书·数学二年级上册.pdf.1",
                "size": len(SAMPLE_PDF_PART1),
                "download_url": "https://raw.githubusercontent.com/TapXWorld/ChinaTextbook/master/book2.pdf.1",
            },
            {
                "type": "file",
                "name": "义务教育教科书·数学一年级上册.pdf",
                "path": "小学/数学/北师大版/义务教育教科书·数学一年级上册.pdf",
                "size": len(SAMPLE_PDF),
                "download_url": "https://raw.githubusercontent.com/TapXWorld/ChinaTextbook/master/book1.pdf",
            },
        ]
        http = FakeHttpClient(
            bytes_map={
                "book2.pdf.1": SAMPLE_PDF_PART1,
                "book2.pdf.2": SAMPLE_PDF_PART2,
                "book1.pdf": SAMPLE_PDF,
            }
        )
        adapter = td.ChinaTextbookAdapter(http=http)
        books = adapter._group_directory_items(items, stage="小学", subject="数学", edition="北师大版")
        self.assertEqual(len(books), 2)

        b2 = next(b for b in books if "二年级" in b.title)
        self.assertTrue(b2.is_split)
        self.assertEqual([p.part_index for p in b2.parts], [1, 2])
        self.assertEqual(b2.expected_size, len(SAMPLE_PDF))

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"

            # 1. Dry-run creates nothing
            dry_engine = td.DownloadEngine(http=http, output_dir=out_dir, dry_run=True)
            planned = dry_engine.run(books, adapter)
            self.assertEqual([o.status for o in planned], ["planned", "planned"])
            self.assertFalse(out_dir.exists())

            # 2. Real download merges parts, cleans temp files, writes manifest, zero .canvas
            engine = td.DownloadEngine(http=http, output_dir=out_dir, layout="structured", workers=2)
            outcomes = engine.run(books, adapter)
            self.assertEqual(sorted(o.status for o in outcomes), ["downloaded", "downloaded"])
            self.assertEqual(list(out_dir.rglob("*.part*")), [])
            self.assertEqual(list(out_dir.rglob("*.canvas")), [])

            merged_file = out_dir / "小学" / "数学" / "北师大版" / "义务教育教科书·数学二年级上册.pdf"
            self.assertTrue(merged_file.is_file())
            self.assertEqual(merged_file.read_bytes(), SAMPLE_PDF)

            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["summary"]["total"], 2)
            self.assertEqual(manifest["summary"]["downloaded"], 2)

            # 3. Re-running skips existing valid files
            outcomes_second = engine.run(books, adapter)
            self.assertEqual([o.status for o in outcomes_second], ["skipped", "skipped"])

            # 4. Directory verification passes
            ver = td.verify_directory(out_dir)
            self.assertEqual(ver["total_pdfs"], 2)
            self.assertEqual(ver["valid_pdfs"], 2)
            self.assertEqual(ver["invalid_pdfs"], 0)


class TestChinaTextbookNewAdapter(unittest.TestCase):
    def test_catalog_search_and_sha256_verification(self) -> None:
        catalog = {
            "snapshot_date": "2026-11-01",
            "books": [
                {
                    "path": "小学/数学/人教版/数学一年级上册·人教版.pdf",
                    "stage": "小学",
                    "subject": "数学",
                    "grade": 1,
                    "volume": "上册",
                    "edition": "人教版",
                    "status": "2022 课标修订版",
                    "pages": 110,
                    "bytes": len(SAMPLE_PDF),
                    "sha256": SAMPLE_PDF_SHA256,
                }
            ],
        }
        http = FakeHttpClient(
            json_map={"catalog.json": catalog},
            bytes_map={"数学一年级上册·人教版.pdf": SAMPLE_PDF},
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache"
            out_dir = Path(tmp) / "out"
            adapter = td.ChinaTextbookNewAdapter(http=http, cache_dir=cache_dir)
            books = adapter.search(stage="小学", subject="数学", grade="1", volume="上")
            self.assertEqual(len(books), 1)
            self.assertEqual(books[0].expected_sha256, SAMPLE_PDF_SHA256)

            engine = td.DownloadEngine(http=http, output_dir=out_dir, layout="flat")
            outcomes = engine.run(books, adapter)
            self.assertEqual(outcomes[0].status, "downloaded")
            self.assertTrue(outcomes[0].verified)
            self.assertEqual(outcomes[0].sha256, SAMPLE_PDF_SHA256)


class TestSmartEduAdapter(unittest.TestCase):
    def test_extract_id_and_auth_guidance(self) -> None:
        cid = "bdc00134-465d-454b-a541-dcd0cec4d86e"
        url = f"https://basic.smartedu.cn/tchMaterial/detail?contentId={cid}&contentType=assets_document"
        self.assertEqual(td.SmartEduAdapter.extract_content_id(url), cid)
        self.assertEqual(td.SmartEduAdapter.extract_content_id(cid), cid)

        detail_payload = {
            "id": cid,
            "title": "义务教育教科书·数学一年级上册",
            "tag_list": [
                {"tag_dimension_id": "zxxxd", "tag_name": "小学"},
                {"tag_dimension_id": "zxxxk", "tag_name": "数学"},
                {"tag_dimension_id": "zxxbb", "tag_name": "人教版"},
                {"tag_dimension_id": "zxxnj", "tag_name": "一年级"},
                {"tag_dimension_id": "zxxcc", "tag_name": "上册"},
            ],
            "ti_items": [
                {
                    "ti_format": "pdf",
                    "ti_file_flag": "source",
                    "ti_size": len(SAMPLE_PDF),
                    "ti_storages": [f"https://r1-ndr.ykt.cbern.com.cn/{cid}.pkg/pdf.pdf"],
                }
            ],
        }

        # Case 1: 401 without token yields clear user-facing auth guidance (no bypass)
        http_401 = FakeHttpClient(
            json_map={f"details/{cid}.json": detail_payload},
            error_map={
                f"https://r1-ndr.ykt.cbern.com.cn/{cid}.pkg/pdf.pdf": urllib.error.HTTPError(
                    "url", 401, "Unauthorized", {}, None
                )
            },
        )
        with tempfile.TemporaryDirectory() as tmp:
            adapter = td.SmartEduAdapter(http=http_401, cache_dir=Path(tmp) / "cache", access_token=None)
            book = adapter.resolve_url_or_id(url)
            engine = td.DownloadEngine(http=http_401, output_dir=Path(tmp) / "out")
            res = engine.run([book], adapter)
            self.assertEqual(res[0].status, "failed")
            self.assertIn("SMARTEDU_ACCESS_TOKEN", res[0].error)

        # Case 2: With user-supplied token, sends X-ND-AUTH and downloads cleanly
        http_ok = FakeHttpClient(
            json_map={f"details/{cid}.json": detail_payload},
            bytes_map={f"{cid}.pkg/pdf.pdf": SAMPLE_PDF},
        )
        with tempfile.TemporaryDirectory() as tmp:
            adapter_tok = td.SmartEduAdapter(
                http=http_ok, cache_dir=Path(tmp) / "cache", access_token="USER_VALID_TOKEN"
            )
            book = adapter_tok.resolve_url_or_id(url)
            self.assertIn("r1-ndr-private.ykt.cbern.com.cn", book.parts[0].url)
            engine = td.DownloadEngine(http=http_ok, output_dir=Path(tmp) / "out")
            res = engine.run([book], adapter_tok)
            self.assertEqual(res[0].status, "downloaded")
            self.assertEqual(
                http_ok.download_headers_seen[0].get("X-ND-AUTH"),
                'MAC id="USER_VALID_TOKEN",nonce="0",mac="0"',
            )


if __name__ == "__main__":
    unittest.main()
