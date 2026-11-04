"""Exercise question ranges stop before printed group dividers."""

import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_question_atom_proposal.py"
SPEC = importlib.util.spec_from_file_location("question_atom_proposal", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class QuestionAtomProposalTests(unittest.TestCase):
    def test_group_label_stays_with_exercise_organizer(self):
        lines = ["#### 习题2.2", "#### 复习巩固", "1. 第一题", "解题文字",
                 "#### 综合运用", "2. 第二题", "题末文字"]
        item = {"title": "习题2.2", "start_line": 1, "end_line": 7,
                "question_count": 2, "number_sequence_passed": True,
                "numbered_lines": [{"line": 3, "number": 1}, {"line": 6, "number": 2}]}
        ranges = MODULE.question_ranges(item, lines)
        self.assertEqual([(q["start_line"], q["end_line"]) for q in ranges],
                         [(3, 4), (6, 7)])


if __name__ == "__main__":
    unittest.main()
