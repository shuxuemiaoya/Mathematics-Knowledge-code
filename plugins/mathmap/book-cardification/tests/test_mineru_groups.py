from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from common import read_json, write_json
from mineru_source import cloud_blocks, mineru_client_module, page_blocks, read_content_list
from run_cardification import main
from semantic_windows import resolve_page
from validate_cards import validate_book_dir


class MineruGroupingTests(unittest.TestCase):
    def test_segment_offsets_and_strict_coordinates(self):
        row = {"page_idx": 1, "type": "equation", "text": "x^2", "bbox": [20, 30, 45, 70]}
        part = page_blocks([row], [51, 52], 51, 55)
        self.assertEqual(part[51], [])
        self.assertEqual(part[52][0]["bbox"], [30, 20, 70, 45])
        self.assertEqual(part[52][0]["text"], "$$\nx^2\n$$")
        with self.assertRaises(ValueError):
            page_blocks([{**row, "bbox": [20, 30, 10, 50]}], [52], 51, 55)
        with self.assertRaises(ValueError):
            page_blocks([{**row, "page_idx": 5}], [52], 51, 55)

    def test_table_text_and_complex_layout_fallback(self):
        row = {"type": "table", "page_idx": 0, "bbox": [10, 20, 950, 400],
               "table_caption": ["正比例"], "table_body": "<table><tr><td>$y=x$</td></tr></table>"}
        simple, merged = page_blocks([row, {**row, "table_body": row["table_body"].replace(
            "<td>", '<td colspan="2">')}], [1], 1, 1)[1]
        self.assertIn("| $y=x$ |", simple["text"])
        self.assertIn("正比例", simple["text"])
        self.assertNotIn("crop", simple)
        self.assertTrue(merged["crop"])

    def test_source_coverage_and_visual_confirmation(self):
        page = {"page_number": 5, "blocks": [{"id": "a", "text": "x", "bbox": [1, 2, 3, 4]}]}
        for ids in ([], ["b"], ["a", "a"]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                resolve_page(page, {"groups": [{"ids": ids, "block_type": "knowledge"}]})
        with self.assertRaises(ValueError):
            resolve_page(page, {"page_role": "blank", "groups": []})
        with self.assertRaises(ValueError):
            resolve_page({"page_number": 5, "blocks": []}, {"groups": []})
        blank = resolve_page({"page_number": 5, "blocks": []}, {"page_role": "blank", "groups": []})
        self.assertEqual(blank["page_role"], "blank")

    def test_remote_timeout_resumes_and_cached_zip_needs_no_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "source.pdf"
            im = Image.new("RGB", (80, 120), "white")
            im.save(pdf, "PDF", save_all=True, append_images=[im, im])
            mineru = mineru_client_module()
            client = Mock()
            client.upload_urls.return_value = ("batch", ["upload-url"])
            digest = "c" * 64
            client.poll.side_effect = [TimeoutError(), [{"data_id": digest[:24] + "-2-3",
                                                        "state": "done", "full_zip_url": "download-url"}]]
            def download(url, dest):
                with zipfile.ZipFile(dest, "w") as z:
                    z.writestr("content_list.json", json.dumps([
                        {"page_idx": 1, "type": "text", "text": "第三页", "bbox": [10, 20, 60, 90]}]))
            client.download.side_effect = download
            with patch.object(mineru, "load_settings") as settings, patch.object(mineru, "Client", return_value=client):
                with self.assertRaises(TimeoutError):
                    cloud_blocks(pdf, root, [2, 3], digest, None)
                result = cloud_blocks(pdf, root, [2, 3], digest, None)
                client.upload.assert_called_once()
                client.upload_urls.assert_called_once()
                self.assertEqual(result[2], [])
                self.assertEqual(result[3][0]["id"], "p0003-m001")
                settings.reset_mock()
                self.assertEqual(cloud_blocks(pdf, root, [2, 3], digest, None), result)
                settings.assert_not_called()

    def test_historical_windows_build_with_new_mineru_pages(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            pdf = root / "混合书.pdf"
            im = Image.new("RGB", (360, 480), "white")
            im.save(pdf, "PDF", save_all=True, append_images=[im])
            work = root / "混合书" / "_cardification"
            args = ["prepare", "--pdf", str(pdf), "--output-root", tmp, "--book-title", "混合书",
                    "--source-name", "混合书", "--source-label", "混合书", "--crop-dpi", "72",
                    "--book-type", "summary-checklist"]
            main(args + ["--mode", "visual", "--pages", "1"])
            legacy = work / "windows/window-0001-blocks.json"
            write_json(legacy, {"pages": [{"page_number": 1, "blocks": [
                {"block_id": "old", "block_type": "knowledge", "title": "原章节", "markdown": "原文。"}]}]})
            original = legacy.read_bytes()
            src = root / "content_list.json"
            write_json(src, [{"page_idx": 1, "type": "text", "text": "后续内容。", "bbox": [25, 50, 700, 99]}])
            main(args + ["--merge", "--pages", "2", "--content-list", str(src)])
            job = read_json(Path(read_json(work / "windows-manifest.json")["jobs"][0]))
            write_json(Path(job["expected_output"]), {"job_id": job["job_id"], "pages": [
                {"page_number": 2, "groups": [{"ids": ["p0002-m001"], "block_type": "knowledge", "title": "新章节"}]}]})
            self.assertEqual(main(["build", "--book-dir", str(work.parent)]), 0)
            cards = read_json(work / "cardification-manifest.json")["cards"]
            self.assertEqual([c["source_block_ids"] for c in cards], [["old"], ["p0002-m001"]])
            with self.assertRaisesRegex(ValueError, "other mode"):
                main(args + ["--pages", "1", "--content-list", str(src)])
            self.assertEqual(original, legacy.read_bytes())

    def test_offline_zip_default_merge_build_and_stale_decisions(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            pdf = root / "原书.pdf"
            im = Image.new("RGB", (960, 1200), "white")
            im.save(pdf, "PDF", save_all=True, append_images=[im])
            rows = [
                {"page_idx": 0, "type": "text", "text": "已知函数", "bbox": [50, 60, 400, 100]},
                {"page_idx": 0, "type": "equation", "text": "y=x", "bbox": [80, 102, 210, 152]},
                {"page_idx": 1, "type": "image", "image_caption": ["直线"], "bbox": [120, 190, 700, 500]},
            ]
            archive = root / "result.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("auto/sample_content_list.json", json.dumps(rows))
                z.writestr("auto/sample_content_list_v2.json", "[[]]")
            self.assertEqual(read_content_list(archive), rows)
            book = root / "函数"
            work = book / "_cardification"
            base = ["prepare", "--pdf", str(pdf), "--output-root", tmp, "--source-name", book.name,
                    "--source-label", "函数", "--book-title", "函数", "--book-type", "summary-checklist",
                    "--content-list", str(archive), "--crop-dpi", "80", "--no-grid"]
            with patch("run_cardification.cloud_blocks", side_effect=AssertionError("offline upload")):
                for n in (1, 2):
                    self.assertEqual(main(base + ["--pages", str(n), "--merge"]), 0)
                    job = read_json(Path(read_json(work / "windows-manifest.json")["jobs"][0]))
                    b = job["pages"][0]["blocks"]
                    group = {"ids": [p["id"] for p in b], "block_type": "knowledge", "title": "直线"}
                    if n == 1:
                        group["continued_on_next_page"] = True
                    else:
                        self.assertEqual(job["previous_page_tail"][-1]["id"], "p0001-m002")
                        group.update(continues_from_prev_page=True, continues_from_block_id="p0001-m002")
                    output = Path(job["expected_output"])
                    write_json(output, {"job_id": job["job_id"], "pages": [{"page_number": n, "groups": [group]}]})
            self.assertEqual(main(["build", "--book-dir", str(book)]), 0)
            manifest = read_json(work / "cardification-manifest.json")
            card, = manifest["cards"]
            self.assertEqual(card["source_block_ids"], ["p0001-m001", "p0001-m002", "p0002-m001"])
            self.assertEqual(card["pages"], [1, 2])
            self.assertEqual(card["figures"][0]["bbox"], [190, 120, 500, 700])
            body = (book / card["rel_path"]).read_text()
            self.assertIn("已知函数", body)
            self.assertIn("y=x", body)
            self.assertIn(card["figures"][0]["sha256"], body)
            self.assertEqual(len(list((work / "audit-pages").glob("*.png"))), 2)
            for info in read_json(work / "pages-index.json")["pages"]:
                self.assertGreater(info["raw_size"][0], 800)
                self.assertEqual(info["vlm_size"][0], 800)
            old_decision = read_json(output)
            write_json(output, {**old_decision, "job_id": "outdated"})
            with self.assertRaisesRegex(ValueError, "Stale"):
                main(["build", "--book-dir", str(book)])
            self.assertEqual(validate_book_dir(book)["status"], "failed")
            output.unlink()
            with self.assertRaisesRegex(ValueError, "Missing"):
                main(["build", "--book-dir", str(book)])
            self.assertEqual(validate_book_dir(book)["status"], "failed")

    def test_whole_pdf_direct_cloud_upload_and_env_vlm_discovery(self):
        from vision_driver import load_vlm_config

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "direct.pdf"
            im = Image.new("RGB", (80, 120), "white")
            im.save(pdf, "PDF", save_all=True, append_images=[im])
            mineru = mineru_client_module()
            client = Mock()
            client.upload_urls.return_value = ("batch", ["upload-url"])
            digest = "d" * 64
            client.poll.return_value = [{"data_id": digest[:24] + "-1-2", "state": "done", "full_zip_url": "download-url"}]

            def download(url, dest):
                with zipfile.ZipFile(dest, "w") as z:
                    z.writestr("content_list.json", json.dumps([
                        {"page_idx": 0, "type": "text", "text": "p1", "bbox": [10, 20, 60, 90]},
                        {"page_idx": 1, "type": "text", "text": "p2", "bbox": [10, 20, 60, 90]},
                    ]))

            client.download.side_effect = download
            with patch.object(mineru, "load_settings"), patch.object(mineru, "Client", return_value=client), patch.object(
                mineru, "write_pdf_range", side_effect=AssertionError("whole PDF should upload directly")
            ):
                res = cloud_blocks(pdf, root, [1, 2], digest, None)
            self.assertEqual(len(res[1]), 1)
            self.assertEqual(len(res[2]), 1)
            uploaded_part = client.upload.call_args[0][1]
            self.assertEqual(uploaded_part.path, pdf)

            env_file = root / ".env"
            env_file.write_text("DASHSCOPE_API_KEY=sk-test-placeholder\n", encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True):
                cfg = load_vlm_config(env_file=env_file)
            self.assertEqual(cfg.provider, "openai")
            self.assertIn("dashscope.aliyuncs.com", cfg.base_url)
            self.assertEqual(cfg.model, "qwen-vl-max")


if __name__ == "__main__":
    unittest.main()
