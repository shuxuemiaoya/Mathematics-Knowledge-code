"""Unit tests for Curator governance of 二次理解/ and 知识图谱/ categories."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

CURATOR_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(CURATOR_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CURATOR_SCRIPTS))

from backlink_sync import run_backlink_sync
from curator_core import VaultIndex
from schema_audit import plan_atom_renames, plan_property_updates


class TestDeepUnderstandingAndKnowledgeMap(unittest.TestCase):
    def test_schema_naming_and_bidirectional_backlinks_for_new_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            mm = vault / "Mathmap"
            for d in ("知识点", "二次理解", "知识图谱", "组织层"):
                (mm / d).mkdir(parents=True)

            (mm / "知识点/知识点-集合的含义.md").write_text(
                '---\nid: "K00000000000001"\nkind: "knowledge"\ntitle: "集合的含义"\n'
                'knowledge_number: 1\nlearning_objective: "理解集合定义。"\n'
                '二次理解: ["[[二次理解/二次理解-集合本质剖析.md]]"]\n'
                '知识图谱: ["[[知识图谱/知识图谱-集合概念导图.md]]"]\n'
                '知识属性: "总结"\n---\n\n元素与集合正文。\n',
                encoding="utf-8",
            )
            (mm / "二次理解/二次理解-集合本质剖析.md").write_text(
                '---\nid: "D00000000000001"\nkind: "deep_understanding"\ntitle: "集合本质剖析"\n'
                '原栏目: "深度剖析"\n类别: "二次理解"\n'
                '来源知识点: ["[[知识点/知识点-集合的含义.md]]"]\n---\n\n集合的三个本质特性。\n',
                encoding="utf-8",
            )
            # Missing prefix in 知识图谱/ should be flagged for rename
            (mm / "知识图谱/集合概念导图.md").write_text(
                '---\nid: "M00000000000001"\nkind: "知识图谱"\ntitle: "集合概念导图"\n'
                '类型: "知识图谱"\n覆盖范围: "1.1 集合"\n---\n\n导图正文。\n',
                encoding="utf-8",
            )
            (mm / "知识图谱/知识图谱-集合概念导图.md").write_text(
                '---\nid: "M00000000000002"\nkind: "知识图谱"\ntitle: "集合概念导图"\n'
                '类型: "知识图谱"\n覆盖范围: "1.1 集合"\n---\n\n导图正文。\n',
                encoding="utf-8",
            )

            idx = VaultIndex(vault, output_dir="Mathmap")
            renames, anomalies, stats = plan_atom_renames(idx)
            self.assertEqual(stats["by_category"]["二次理解"]["compliant"], 1)
            self.assertEqual(stats["by_category"]["知识图谱"]["to_rename"], 1)
            self.assertTrue(any(r.new_rel == "知识图谱/知识图谱-集合概念导图.md" for r in renames))

            prop_plans, prop_anomalies, _ = plan_property_updates(idx)
            self.assertEqual(prop_anomalies, [])
            self.assertEqual(prop_plans, [])

            res = run_backlink_sync(vault, apply=True, backup_dir=vault / "backup")
            self.assertTrue(res["applied"])
            deep_txt = (mm / "二次理解/二次理解-集合本质剖析.md").read_text(encoding="utf-8")
            km_txt = (mm / "知识图谱/知识图谱-集合概念导图.md").read_text(encoding="utf-8")
            self.assertIn("被引用:", deep_txt)
            self.assertIn("知识点-集合的含义.md", deep_txt)
            self.assertIn("被引用:", km_txt)
            self.assertIn("知识点-集合的含义.md", km_txt)


if __name__ == "__main__":
    unittest.main()
