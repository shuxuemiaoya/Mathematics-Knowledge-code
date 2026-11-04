import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_textbook_exercise_numbering.py"
SPEC = importlib.util.spec_from_file_location("exercise_numbering_audit", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ExerciseNumberingAuditTests(unittest.TestCase):
    def test_starred_optional_question_is_counted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            markdown = root / "book.md"
            split = root / "split.json"
            markdown.write_text(
                "#### 习题4.4\n1. 基础题\n\\*2. 选学题\n",
                encoding="utf-8",
            )
            split.write_text(json.dumps({
                "input_markdown_sha256": MODULE.sha(markdown),
                "source_sha256": "pdf",
                "nodes": [{"key": "exercise", "title": "习题4.4", "category": "exercise",
                           "start_line": 1, "end_line": 3}],
            }), encoding="utf-8")

            result = MODULE.audit(markdown, split)
            self.assertEqual(result["items"][0]["observed_numbers"], [1, 2])

    def test_heading_number_is_a_question_and_missing_number_blocks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            markdown = root / "book.md"
            split = root / "split.json"
            markdown.write_text("#### 习题1.1\n1. 第一题\n#### 2. 填空题\n(1) 空\n3. 第三题\n", encoding="utf-8")
            split.write_text(json.dumps({
                "input_markdown_sha256": MODULE.sha(markdown),
                "source_sha256": "pdf",
                "nodes": [{"key": "exercise", "title": "习题1.1", "category": "exercise",
                           "start_line": 1, "end_line": 5}],
            }), encoding="utf-8")
            result = MODULE.audit(markdown, split)
            self.assertEqual(result["status"], "number_sequence_passed")
            self.assertEqual(result["items"][0]["observed_numbers"], [1, 2, 3])
            markdown.write_text("#### 习题1.1\n1. 第一题\n#### 3. 填空题\n(1) 空\n4. 第四题\n", encoding="utf-8")
            payload = json.loads(split.read_text(encoding="utf-8"))
            payload["input_markdown_sha256"] = MODULE.sha(markdown)
            split.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(MODULE.audit(markdown, split)["status"], "pdf_review_required")

    def test_stale_markdown_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            markdown = root / "book.md"
            split = root / "split.json"
            markdown.write_text("1. 题\n", encoding="utf-8")
            split.write_text(json.dumps({"input_markdown_sha256": "stale", "nodes": []}),
                             encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not bind"):
                MODULE.audit(markdown, split)


if __name__ == "__main__":
    unittest.main()
