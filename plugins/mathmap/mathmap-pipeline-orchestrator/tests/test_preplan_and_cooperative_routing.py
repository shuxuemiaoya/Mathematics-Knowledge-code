"""Tests for pre-execution planning, multi-subject detection, and independent-vs-cooperative routing."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ORCH_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(ORCH_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(ORCH_SCRIPTS))

from intake_triage import triage_source
from plan_processing import build_processing_plan, write_processing_plan


class TestPrePlanAndCooperativeRouting(unittest.TestCase):
    def test_cooperative_hybrid_workbook_routes_to_qtg_and_book_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "2026教材帮_高中数学_必修二.md"
            p.write_text(
                "# 6.1 平面向量的概念\n## 图解课标要点\n## 必备知识解读\n## 知识点 1\n"
                "## 辨析比较\n## 学思用·典例详解\n## 题型 1\n例 1-1\n练习帮\n",
                encoding="utf-8",
            )
            plan = build_processing_plan(p)
            self.assertEqual(plan["schema_version"], "orchestrator-processing-plan/v2")
            self.assertEqual(plan["subject"], "math")
            self.assertEqual(plan["document_genre"], "workbook-hybrid")
            self.assertEqual(plan["agents"]["primary"], "book-cardification-agent")
            self.assertIsNone(plan["agents"]["partner"])
            self.assertEqual(plan["cardification_profile"], "workbook-hybrid")
            self.assertFalse(plan["canvas_policy"]["canvas_eligible"])
            self.assertEqual(plan["approval_status"], "pending_review")

            legacy_plan = build_processing_plan(p, upstream_engine="legacy")
            self.assertEqual(legacy_plan["collaboration_mode"], "cooperative")
            self.assertEqual(legacy_plan["agents"]["primary"], "question-type-graph-agent")
            self.assertEqual(legacy_plan["agents"]["partner"], "book-llmwiki-chunks-agent")
            self.assertEqual(len(legacy_plan["section_blueprint"]), 4)
            self.assertTrue(legacy_plan["auxiliary_atom_plan"]["enabled"])
            self.assertEqual(
                set(legacy_plan["auxiliary_atom_plan"]["categories"].keys()),
                {"解题思路", "总结方法", "反思知识点", "类似题目"},
            )

    def test_chemistry_and_academic_paper_planning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            chem = Path(td) / "人教版高中化学必修第一册教材.md"
            chem.write_text(
                "# 第一章 物质及其变化\n物质的量 摩尔 氧化还原反应 离子方程式\n思考与讨论\n",
                encoding="utf-8",
            )
            c_plan = build_processing_plan(chem)
            self.assertEqual(c_plan["subject"], "chemistry")
            self.assertEqual(c_plan["subject_code"], "090")
            self.assertEqual(c_plan["document_genre"], "textbook")
            self.assertEqual(c_plan["collaboration_mode"], "independent")
            self.assertEqual(c_plan["agents"]["primary"], "book-cardification-agent")
            self.assertEqual(c_plan["cardification_profile"], "textbook")
            self.assertFalse(c_plan["canvas_policy"]["canvas_eligible"])

            paper = Path(td) / "attention_paper_arxiv.md"
            paper.write_text(
                "# Attention Is All You Need\nAbstract: We propose...\n## Introduction\n"
                "Theorem 1.\nProof.\nReferences\nDOI: 10.5555/1234\n",
                encoding="utf-8",
            )
            p_plan = build_processing_plan(paper)
            self.assertEqual(p_plan["document_genre"], "paper-monograph")
            self.assertEqual(p_plan["collaboration_mode"], "independent")
            self.assertEqual(p_plan["agents"]["primary"], "book-cardification-agent")
            self.assertEqual(p_plan["cardification_profile"], "monograph")
            j_path, m_path = write_processing_plan(p_plan, Path(td) / "run")
            self.assertTrue(j_path.is_file() and m_path.is_file())
            self.assertIn("独立模式", m_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
