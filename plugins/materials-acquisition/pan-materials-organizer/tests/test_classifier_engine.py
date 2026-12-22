"""Offline tests for quark-pan-organizer classifier_engine subject rules."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "quark-pan-organizer" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import classifier_engine as ce


class TestClassifierSubjectRules(unittest.TestCase):
    def test_science_keyword_does_not_swallow_politics_biology_english(self) -> None:
        # 思想政治：科学思维 / 科学社会主义 不得被「科学」吞掉
        r = ce.match_taxonomy_rules("高中 科学思维观念 讲义")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "思想政治")
        r = ce.match_taxonomy_rules("高中 社会主义从空想到科学的发展 讲义")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "思想政治")
        r = ce.match_taxonomy_rules("高中 科学思维和逻辑思维 专题")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "思想政治")
        # 生物：生命科学 归生物
        r = ce.match_taxonomy_rules("高中 生命科学合格考模拟卷")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "生物")
        # 英语：长难句 归英语
        r = ce.match_taxonomy_rules("高中英语 长难句 专题")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "英语")

    def test_ambiguous_science_returns_none_instead_of_physics(self) -> None:
        self.assertIsNone(ce.match_taxonomy_rules("高中 科学 综合"))
        # 明确的物理仍正常命中
        r = ce.match_taxonomy_rules("高中 物理 学科素养聚焦 专题")
        self.assertIsNotNone(r)
        self.assertEqual(r["subject"], "物理")


if __name__ == "__main__":
    unittest.main()
