"""Regression checks for page anchoring and question anomaly extraction."""

import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_pdf_only_review_queue.py"
SPEC = importlib.util.spec_from_file_location("pdf_only_review_queue", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def title(value):
    return {"type": "title", "content": {"title_content": [{"type": "text", "content": value}]}}


class PdfOnlyReviewQueueTests(unittest.TestCase):
    def test_numbered_section_ignores_numbered_subsection(self):
        pages = [[title("4.2 指数函数")], [title("4.2.1 指数函数的概念")],
                 [title(r"5.6 函数 y = A \sin(\omega x + \varphi)")]]
        self.assertEqual(MODULE.page_for_section(pages, "4.2"), [1])
        self.assertEqual(MODULE.page_for_section(pages, "5.6"), [3])


    def test_question_sequence_flags_real_gap_and_preserves_group_headings(self):
        lines = ["#### 习题 4.3", "1. 第一题", "#### 复习巩固", "3. 第三题",
                 "#### 综合运用", "4. 第四题", "#### 阅读与思考", "1. 新内容"]
        cues, findings = MODULE.cues_for_range(lines, 1, len(lines))
        self.assertEqual([cue["line"] for cue in cues if cue["kind"] == "question"], [2, 4, 6])
        self.assertEqual(findings, [{"kind": "question_sequence", "line": 1,
                                     "block": "exercise", "observed": [1, 3, 4]}])


if __name__ == "__main__":
    unittest.main()
