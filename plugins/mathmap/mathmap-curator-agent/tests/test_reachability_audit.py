#!/usr/bin/env python3
"""Unit tests for reachability_audit.py (zero-island, Canvas eligibility, prerequisite DAG cycles)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

CURATOR_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
MATHMAP_SHARED = Path(__file__).resolve().parents[2]
for _p in (CURATOR_SCRIPTS, MATHMAP_SHARED):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from backlink_sync import run_backlink_sync
from knowledge_taxonomy import is_canvas_eligible
from reachability_audit import run_reachability_audit
from schema_audit import audit_vault_schema


class TestReachabilityAndTaxonomy(unittest.TestCase):
    def test_canvas_eligibility_first_principles(self) -> None:
        # Allowed: 知识串联 core lesson
        ok, _ = is_canvas_eligible("知识串联/人教A-必修一/第一章/集合的概念.md", {"organizer_role": "lesson-unit"})
        self.assertTrue(ok)
        # Forbidden: 知识串联 extension/summary unit
        ok, _ = is_canvas_eligible("知识串联/人教A-必修一/第一章/阅读与思考 集合基数.md", {})
        self.assertFalse(ok)
        # Allowed: developmental 题型/按题型分类/ with evolution edges
        ok, _ = is_canvas_eligible(
            "题型/按题型分类/函数综合/母题-单调性.md",
            {"evolves_to": ["[[题型/按题型分类/函数综合/变式-含参单调性.md]]"]},
        )
        self.assertTrue(ok)
        # Forbidden: chapter exercise page & plain sync exercise
        ok, _ = is_canvas_eligible("题型/按章节分类/人教A-必修一/第一章/习题1.1.md", {})
        self.assertFalse(ok)
        # Forbidden: summary knowledge, usage method, atomic notes
        for p in (
            "总结性知识点/总结-余弦定理.md",
            "使用方法/使用方法-边角互化.md",
            "二次理解/二次理解-余弦定理本质.md",
            "习题/Q070000000001.md",
            "组织层/2026高中知识清单.md",
        ):
            ok, _ = is_canvas_eligible(p, {})
            self.assertFalse(ok, msg=p)

    def test_multi_hop_reachability_excludes_org_shell_and_detects_islands_and_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            (vault / ".kg-vault.json").write_text(
                json.dumps({"subject": "math", "content_directory": "KnowledgeGraph"}),
                encoding="utf-8",
            )
            kg = vault / "KnowledgeGraph"
            for d in (
                "讲解性知识点/多源讲解",
                "总结性知识点",
                "使用方法",
                "二次理解",
                "习题/解析",
                "组织层",
                "知识串联/人教A-必修二/第六章",
                "canvas/四层/人教A-必修二",
            ):
                (kg / d).mkdir(parents=True, exist_ok=True)

            # Anchor K + 知识串联 + Canvas
            (kg / "讲解性知识点/知识点-余弦定理.md").write_text(
                '---\nid: "K001"\nkind: "knowledge"\ntitle: "余弦定理"\nknowledge_number: 1\n'
                'learning_objective: "掌握余弦定理。"\n---\n正文\n',
                encoding="utf-8",
            )
            (kg / "知识串联/人教A-必修二/第六章/余弦定理.md").write_text(
                '---\nid: "L001"\norganizer_role: "lesson-unit"\ntitle: "余弦定理"\nknowledge_ids: ["K001"]\n'
                'canvas: ["[[KnowledgeGraph/canvas/四层/人教A-必修二/canvas-余弦定理.canvas]]"]\n---\n'
                '![](../../../讲解性知识点/知识点-余弦定理.md)\n',
                encoding="utf-8",
            )
            (kg / "canvas/四层/人教A-必修二/canvas-余弦定理.canvas").write_text(
                json.dumps({"nodes": [{"id": "n1", "type": "file", "file": "KnowledgeGraph/讲解性知识点/知识点-余弦定理.md"}], "edges": []}),
                encoding="utf-8",
            )

            # Multi-hop chain: 解析 A -> 习题 Q -> 使用方法 U -> 总结性知识点 S -> 讲解性知识点 K (4 hops!)
            (kg / "总结性知识点/总结-余弦定理（2026知识清单）.md").write_text(
                '---\nid: "S001"\nkind: "summary_knowledge"\ntitle: "余弦定理"\n'
                'summarizes: ["[[KnowledgeGraph/讲解性知识点/知识点-余弦定理.md]]"]\n'
                '来源: ["2026知识清单"]\n---\n总结正文\n',
                encoding="utf-8",
            )
            (kg / "使用方法/使用方法-边角互化.md").write_text(
                '---\nid: "U001"\nkind: "使用方法"\ntitle: "边角互化"\n'
                '应用知识点: ["[[KnowledgeGraph/总结性知识点/总结-余弦定理（2026知识清单）.md]]"]\n'
                '来源: ["2026知识清单"]\n---\n方法正文\n',
                encoding="utf-8",
            )
            (kg / "习题/Q070000000001.md").write_text(
                '---\nid: "Q070000000001"\nkind: "question"\nsubject_code: "070"\n'
                'answer_ids: ["A070000000001-01"]\nsolution_status: "provided"\n'
                '相关使用方法: ["[[KnowledgeGraph/使用方法/使用方法-边角互化.md]]"]\n'
                '来源: ["2026知识清单"]\n---\n已知三边求角。\n\n![](解析/A070000000001-01.md)\n',
                encoding="utf-8",
            )
            (kg / "习题/解析/A070000000001-01.md").write_text(
                '---\nid: "A070000000001-01"\nkind: "answer"\nsubject_code: "070"\n'
                'question_id: "Q070000000001"\n来源: ["2026知识清单"]\n---\n> [!faq]- 2026知识清单\n> 解略。\n',
                encoding="utf-8",
            )

            # Should PASS with 0 islands!
            rep = run_reachability_audit(vault)
            self.assertTrue(rep["passed"], msg=json.dumps(rep, ensure_ascii=False, indent=2))
            self.assertEqual(rep["island_count"], 0)
            self.assertEqual(rep["hop_histogram"].get("4"), 1)  # A070000000001-01 is 4 hops from K001

            # Backlink sync & schema audit support new directories cleanly
            bl = run_backlink_sync(vault, apply=False)
            self.assertGreaterEqual(bl["files_to_update"], 1)
            sa = audit_vault_schema(vault)
            self.assertEqual(sa["summary"]["collision_count"], 0)

            # Now inject an ISLAND card referenced ONLY by 组织层/<书名>.md — must still be caught as ISLAND_CARD!
            (kg / "二次理解/二次理解-无锚孤岛.md").write_text(
                '---\nid: "D999"\nkind: "deep_understanding"\ntitle: "无锚孤岛"\n来源: ["某书"]\n---\n孤立内容\n',
                encoding="utf-8",
            )
            (kg / "组织层/某书.md").write_text(
                "# 某书\n\n![](../讲解性知识点/知识点-余弦定理.md)\n![](../二次理解/二次理解-无锚孤岛.md)\n",
                encoding="utf-8",
            )
            rep2 = run_reachability_audit(vault)
            self.assertFalse(rep2["passed"])
            self.assertEqual(rep2["island_count"], 1)
            self.assertEqual(rep2["islands"][0]["rel_path"], "二次理解/二次理解-无锚孤岛.md")

            # Virtual overlay can fix the island BEFORE writing to disk
            fixed_text = (
                '---\nid: "D999"\nkind: "deep_understanding"\ntitle: "无锚孤岛"\n'
                '来源知识点: ["[[KnowledgeGraph/讲解性知识点/知识点-余弦定理.md]]"]\n来源: ["某书"]\n---\n已连接\n'
            )
            rep3 = run_reachability_audit(vault, virtual_notes={"二次理解/二次理解-无锚孤岛.md": fixed_text})
            self.assertTrue(rep3["passed"], msg=json.dumps(rep3, ensure_ascii=False, indent=2))

            # Prerequisite cycle detection
            k2 = '---\nid: "K002"\nkind: "knowledge"\ntitle: "正弦定理"\n先修知识: ["[[KnowledgeGraph/讲解性知识点/知识点-余弦定理.md]]"]\n---\n正文\n'
            k1_cyc = '---\nid: "K001"\nkind: "knowledge"\ntitle: "余弦定理"\n先修知识: ["[[KnowledgeGraph/讲解性知识点/知识点-正弦定理.md]]"]\n---\n正文\n'
            rep4 = run_reachability_audit(
                vault,
                virtual_notes={
                    "二次理解/二次理解-无锚孤岛.md": fixed_text,
                    "讲解性知识点/知识点-余弦定理.md": k1_cyc,
                    "讲解性知识点/知识点-正弦定理.md": k2,
                },
            )
            self.assertFalse(rep4["passed"])
            self.assertEqual(rep4["prerequisite_cycle_count"], 1)


if __name__ == "__main__":
    unittest.main()
