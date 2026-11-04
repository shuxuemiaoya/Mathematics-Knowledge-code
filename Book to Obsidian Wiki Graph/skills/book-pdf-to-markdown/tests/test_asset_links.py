from __future__ import annotations

import importlib.util
import argparse
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "book_pdf_to_markdown.py"
)
SPEC = importlib.util.spec_from_file_location("book_pdf_to_markdown", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class AssetLinkTests(unittest.TestCase):
    def test_resume_batch_reuses_uploaded_job_without_uploading(self) -> None:
        batch_id = "7b3e7d2f-bb05-4a72-ba34-a2ade8b62200"
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            source = root / "book.pdf"
            source.write_bytes(b"frozen source")
            target = root / "staging" / "book.raw.md"
            part = MODULE.PdfPart(source, 1, 1, 1, 1, "frozen-part-id")

            class ExistingBatchClient:
                def __init__(self, settings):
                    pass

                def request_upload_urls(self, parts):
                    raise AssertionError("resume must not request upload URLs")

                def upload(self, url, part):
                    raise AssertionError("resume must not upload the PDF")

                def poll(self, actual_batch_id):
                    if actual_batch_id != batch_id:
                        raise AssertionError("wrong batch ID")
                    return [{
                        "data_id": part.data_id,
                        "state": "done",
                        "full_zip_url": "https://example.test/result.zip",
                    }]

                def download(self, url, zip_path):
                    zip_path.parent.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(zip_path, "w") as archive:
                        archive.writestr("full.md", "# Page\n")
                        archive.writestr(
                            "content_list.json",
                            json.dumps([{"page_idx": 0}]),
                        )

            args = argparse.Namespace(overwrite=False, resume_batch_id=batch_id)
            with patch.object(MODULE, "pdf_page_count", return_value=1), \
                patch.object(MODULE, "prepare_parts", return_value=[part]), \
                patch.object(MODULE, "load_settings", return_value=None), \
                patch.object(MODULE, "MineruClient", ExistingBatchClient):
                report = MODULE.convert(source, target, None, args)

            self.assertEqual(target.read_text(encoding="utf-8"), "# Page\n")
            self.assertEqual(report["mineru_batch_ids"], [batch_id])
            self.assertEqual(report["status"], "completed")

    def test_rewrites_redundant_parent_prefix(self) -> None:
        markdown = "![](测试/images/figure.jpg)"
        self.assertEqual(
            MODULE.rewrite_asset_links(markdown, "测试（图片整理版）"),
            "![](images/测试（图片整理版）/figure.jpg)",
        )

    def test_rewrite_is_idempotent(self) -> None:
        markdown = "![](images/测试（图片整理版）/figure.jpg)"
        once = MODULE.rewrite_asset_links(markdown, "测试（图片整理版）")
        twice = MODULE.rewrite_asset_links(once, "测试（图片整理版）")
        self.assertEqual(twice, once)

    def test_rewrites_html_image_source(self) -> None:
        markdown = '<table><tr><td><img src="images/figure.jpg"/></td></tr></table>'
        self.assertEqual(
            MODULE.rewrite_asset_links(markdown, "示例书/part-001"),
            (
                '<table><tr><td><img '
                'src="images/示例书/part-001/figure.jpg"/></td></tr></table>'
            ),
        )

    def test_reports_missing_html_image_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            unresolved = MODULE.unresolved_staged_asset_links(
                '<img src="images/示例书/part-001/missing.jpg"/>',
                "示例书/part-001",
                Path(temp_name),
            )
        self.assertEqual(
            unresolved, ["images/示例书/part-001/missing.jpg"]
        )

    def test_reports_missing_staged_asset(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            unresolved = MODULE.unresolved_staged_asset_links(
                "![](images/测试（图片整理版）/missing.jpg)",
                "测试（图片整理版）",
                Path(temp_name),
            )
        self.assertEqual(unresolved, ["images/测试（图片整理版）/missing.jpg"])

    def test_accepts_existing_staged_asset(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            (root / "figure.jpg").write_bytes(b"image")
            unresolved = MODULE.unresolved_staged_asset_links(
                "![](images/测试（图片整理版）/figure.jpg)",
                "测试（图片整理版）",
                root,
            )
        self.assertEqual(unresolved, [])

    def test_profile_sets_default_raw_markdown_in_staging(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            source = root / "book.pdf"
            source.write_bytes(b"pdf-placeholder")
            staging = root / "staging"
            profile_path = root / "book-profile.json"
            profile_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "source": {
                            "path": str(source),
                            "sha256": MODULE.sha256_file(source),
                        },
                        "paths": {"staging_root": str(staging)},
                    }
                ),
                encoding="utf-8",
            )
            resolved_source, target, resolved_profile = MODULE.resolve_paths(
                str(source), None, str(profile_path)
            )
        self.assertEqual(resolved_source, source.resolve())
        self.assertEqual(target, (staging / "book.raw.md").resolve())
        self.assertEqual(resolved_profile, profile_path.resolve())


if __name__ == "__main__":
    unittest.main()
