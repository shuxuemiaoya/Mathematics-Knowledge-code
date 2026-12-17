#!/usr/bin/env python3
"""Tests for the mandatory pre-import 题型清单 vs Mathmap/知识点清单 matching & user-approval gate."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ORCH_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ORCH_ROOT / "scripts"
LINKER_SCRIPTS = ORCH_ROOT.parent / "mathmap-linker-agent/scripts"
for p in (SCRIPTS, LINKER_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from match_type_knowledge import generate_mapping_review
from pipeline_runner import add_steps, resume, start
from pipeline_state import STAGES, advance_stage, approve_mapping_review, init_run
from prepare_exercise_tree import prepare
from quality_gate import evaluate_gate1_chunks, evaluate_gate2_linker
from runtime_guard import create_lock


class TestPreImportMappingGate(unittest.TestCase):
    def _build_fixture(self, root: Path) -> tuple[Path, Path, Path]:
        vault = root / "vault"
        vault.mkdir()
        # Git repo markers for runtime_guard
        import subprocess
        subprocess.run(["git", "-C", str(vault), "init"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["git", "-C", str(vault), "remote", "add", "origin", "https://github.com/shuxuemiaoya/miaomathmap.git"], check=True)

        # Mathmap 知识点清单.md + 知识串联 + 知识点
        kp_path = vault / "Mathmap/知识点/知识点-元素与集合的含义及元素特征.md"
        kp_path.parent.mkdir(parents=True)
        kp_path.write_text("# 元素与集合\n", encoding="utf-8")

        ks_path = vault / "Mathmap/知识串联/人教A-必修第一册/第一章 集合与常用逻辑用语/1.1 集合的概念/集合的含义与常用数集.md"
        ks_path.parent.mkdir(parents=True)
        ks_path.write_text(
            "---\n"
            'title: "集合的含义与常用数集"\n'
            'learning_objective: "理解元素与集合的含义"\n'
            "---\n\n"
            "![](../../../../知识点/知识点-元素与集合的含义及元素特征.md)\n",
            encoding="utf-8",
        )
        (vault / "Mathmap/知识点清单.md").write_text(
            "# Mathmap 知识点清单\n\n"
            "## 表 2：正课课时知识串联与标准双链表\n\n"
            "| # | 体系 | 单元代码 | 知识串联单元 | 学习目标 | 标准双链路径 | 直连 / 范围题型 | Canvas |\n"
            "| :---: | :--- | :--- | :--- | :--- | :--- | :---: | :--- |\n"
            "| 1 | `人教A-必修第一册` | `lesson-1.1.1` | [集合的含义与常用数集](...) | 理解元素与集合的含义 | `[[Mathmap/知识串联/人教A-必修第一册/第一章 集合与常用逻辑用语/1.1 集合的概念/集合的含义与常用数集.md]]` | 0 / 0 | — |\n",
            encoding="utf-8",
        )

        # QTG source with 题型清单.md + leaf organizer + Q00000001
        qtg_root = vault / "高中/课堂同步/教辅/解题觉醒/必修1"
        leaf_dir = qtg_root / "01_第一章_集合与常用逻辑用语/11_集合的概念/题型觉醒/题型一_集合的判断"
        (leaf_dir / "questions").mkdir(parents=True)
        (qtg_root / "index.md").write_text("![[01_第一章_集合与常用逻辑用语/01_第一章_集合与常用逻辑用语.md]]\n", encoding="utf-8")
        ch_dir = qtg_root / "01_第一章_集合与常用逻辑用语"
        (ch_dir / "01_第一章_集合与常用逻辑用语.md").write_text("![[11_集合的概念/11_集合的概念.md]]\n", encoding="utf-8")
        sec_dir = ch_dir / "11_集合的概念"
        (sec_dir / "11_集合的概念.md").write_text("![[题型觉醒/题型觉醒.md]]\n", encoding="utf-8")
        band_dir = sec_dir / "题型觉醒"
        (band_dir / "题型觉醒.md").write_text("![[题型一_集合的判断/题型一_集合的判断.md]]\n", encoding="utf-8")
        (leaf_dir / "题型一_集合的判断.md").write_text("![[questions/Q00000001.md]]\n", encoding="utf-8")
        (leaf_dir / "questions/Q00000001.md").write_text("---\n所属题型: \"集合的判断\"\n---\n1 下列对象能构成集合的是()\n", encoding="utf-8")
        (qtg_root / "题型清单.md").write_text(
            "---\n"
            'source_title: "解题觉醒_必修1"\n'
            'mathmap_system: "人教A-必修第一册"\n'
            "---\n\n"
            "## 表 3：全量 `所属题型` 归并索引表\n\n"
            "| # | 所属题型 | 判定来源 | 所属章节 | 题数 | 所属叶子组织页 | 对应 Mathmap 知识串联 | 对应 Mathmap 知识点 | 题目入口 |\n"
            "| :---: | :--- | :---: | :--- | :---: | :--- | :--- | :--- | :--- |\n"
            "| 1 | **集合的判断** | 原书题型 | 01_第一章_集合与常用逻辑用语 / 11_集合的概念 | 1 | [[高中/课堂同步/教辅/解题觉醒/必修1/01_第一章_集合与常用逻辑用语/11_集合的概念/题型觉醒/题型一_集合的判断/题型一_集合的判断.md\\|题型一 集合的判断]] | — | — | — |\n",
            encoding="utf-8",
        )
        return vault, qtg_root, qtg_root / "题型清单.md"

    def test_matching_blocks_until_user_approves_and_linker_respects_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault, qtg_root, inv_md = self._build_fixture(root)
            run_dir = vault / ".mathmap-runs/test-map-run"

            # 1. Start runtime-locked exercise-question-type run and pass Stage 0/1/2
            lock = create_lock(inv_md, vault, expected_remote="https://github.com/shuxuemiaoya/miaomathmap.git")
            init_run(
                run_dir,
                source=str(inv_md),
                route="exercise-question-type",
                target_vault=str(vault),
                runtime_lock=lock,
            )
            advance_stage(run_dir, STAGES[0], force=True)
            advance_stage(run_dir, STAGES[1], force=True)
            staging = vault / ".mathmap-runs/qtg-stg"
            staging.mkdir(parents=True)
            handoff = {
                "schema_version": "qtg-handoff-report/v1",
                "canvas_included": False,
                "graph_root": str(qtg_root),
                "quality_audit": {"status": "passed"},
                "summary": {"question_count": 1},
            }
            (staging / "handoff-report.json").write_text(json.dumps(handoff), encoding="utf-8")
            g1 = evaluate_gate1_chunks(staging)
            self.assertTrue(g1["passed"], g1)
            self.assertTrue(g1["requires_mapping_review"])
            advance_stage(run_dir, STAGES[2], artifact=str(staging / "handoff-report.json"), summary=g1)

            # 2. Generate pre-import 题型清单 vs 知识点清单 match (initially awaiting_user_review)
            payload, json_out, md_out = generate_mapping_review(vault, [inv_md], out_dir=run_dir)
            self.assertEqual(payload["status"], "awaiting_user_review")
            self.assertFalse(payload["user_approved"])
            self.assertTrue(md_out.is_file())
            self.assertEqual(payload["mappings"][0]["matched_units"][0]["unit_code"], "lesson-1.1.1")
            self.assertEqual(payload["mappings"][0]["confidence"], "high")

            # 3. Linker & pipeline_state MUST BLOCK before user approval
            with self.assertRaises(RuntimeError):
                advance_stage(run_dir, STAGES[3], artifact="fake-linker.json")
            with self.assertRaises(ValueError):
                prepare(vault, qtg_root, "qtg-test", "解题觉醒", "人教A-必修第一册", handoff_report=staging / "handoff-report.json", mapping_review=json_out)

            linker_res = run_dir / "linker-res.json"
            linker_res.write_text(
                json.dumps({"source_id": "qtg-test", "source_format": "exercise-tree", "errors": [], "conflicts": [], "changes": []}),
                encoding="utf-8",
            )
            g2_blocked = evaluate_gate2_linker(linker_res, vault, "qtg-test", run_dir=run_dir)
            self.assertFalse(g2_blocked["passed"])
            self.assertTrue(any(b["code"] == "missing_user_mapping_approval" for b in g2_blocked["blocking_issues"]))

            # 4. After explicit user approval, stage3 advances and prepare_exercise_tree succeeds (ignoring 题型清单.md cleanly)
            approve_mapping_review(run_dir, mapping_artifact=json_out, approver="user")
            prep = prepare(
                vault,
                qtg_root,
                "qtg-test",
                "解题觉醒",
                "人教A-必修第一册",
                handoff_report=staging / "handoff-report.json",
                mapping_review=json_out,
            )
            self.assertTrue(prep["pre_import_mapping_review"]["user_approved"])
            advance_stage(run_dir, STAGES[3], artifact=str(linker_res))
            self.assertEqual(json.loads((run_dir / "state.json").read_text())["stages"][STAGES[3]]["status"], "passed")
