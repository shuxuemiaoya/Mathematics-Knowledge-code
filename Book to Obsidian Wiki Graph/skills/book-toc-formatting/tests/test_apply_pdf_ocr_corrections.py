import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_pdf_ocr_corrections.py"
SPEC = importlib.util.spec_from_file_location("apply_pdf_ocr_corrections", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PdfOcrCorrectionsTests(unittest.TestCase):
    def test_correction_preserves_toc_and_rejects_stale_span(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, markdown, report, plan = [root / name for name in
                                              ("book.pdf", "book.md", "report.json", "plan.json")]
            source.write_bytes(b"source-pdf")
            markdown.write_text("# 章\n旧题号\n", encoding="utf-8")
            report.write_text(json.dumps({
                "status": "passed", "candidate_markdown": str(markdown),
                "candidate_markdown_sha256": MODULE.digest(markdown),
                "source_sha256": MODULE.digest(source),
            }), encoding="utf-8")
            payload = {
                "schema_version": 1, "status": "pdf_verified_candidate",
                "source_pdf": str(source), "source_sha256": MODULE.digest(source),
                "formatted_markdown": str(markdown),
                "formatted_markdown_sha256": MODULE.digest(markdown),
                "replacements": [{
                    "start_line": 2, "end_line": 2, "after": ["19. 新题号"],
                    "pdf_pages": [1], "reason": "PDF shows Q19",
                    "before_sha256": __import__("hashlib").sha256("旧题号".encode()).hexdigest(),
                }],
            }
            plan.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            revised, revised_report, log = MODULE.build(markdown, plan, report)
            self.assertEqual(revised, "# 章\n19. 新题号\n")
            self.assertEqual(revised_report["candidate_markdown_sha256"], log["after_sha256"])
            payload["replacements"][0]["before_sha256"] = "stale"
            plan.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "span 0 changed"):
                MODULE.build(markdown, plan, report)


if __name__ == "__main__":
    unittest.main()
