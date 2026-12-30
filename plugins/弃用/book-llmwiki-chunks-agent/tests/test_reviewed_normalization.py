from pathlib import Path
import hashlib
import json
import tempfile
import unittest

from normalize_reviewed_source import normalize


class ReviewedNormalizationTests(unittest.TestCase):
    def test_reordered_columns_and_restored_footnote_preserve_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "raw.md"
            source.write_text("左栏上\n右栏\n左栏下\n")
            review = {"review_method": "llm", "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                      "blocks": [{"source_range": [1, 1]}, {"source_range": [3, 3]}, {"source_range": [2, 2]},
                                 {"text": "漏识别的脚注", "reason": "OCR 漏识别", "evidence": "教材印刷第 2 页"}]}
            path = root / "review.json"
            path.write_text(json.dumps(review))
            result = normalize(source, path, root / "fixed.md")
            self.assertEqual((root / "fixed.md").read_text(), "左栏上\n左栏下\n右栏\n漏识别的脚注\n")
            self.assertEqual(result["accounted_lines"], 3)
            self.assertEqual(source.read_text(), "左栏上\n右栏\n左栏下\n")
            for invalid in ([{"source_range": [1, 2]}], [{"source_range": [1, 3]}, {"source_range": [2, 2]}],
                            [{"source_range": [1, 3]}, {"text": "无证据改写"}]):
                review["blocks"] = invalid
                path.write_text(json.dumps(review))
                with self.assertRaises(ValueError):
                    normalize(source, path, root / "invalid.md")
