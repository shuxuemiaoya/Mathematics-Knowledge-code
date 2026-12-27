#!/usr/bin/env python3
"""Unit tests for Stage 2.5 pre_ingest_audit, v3 multi-source coexistence import, and vault root migration."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

LINKER_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
CARD_SCRIPTS = Path(__file__).resolve().parents[2] / "book-cardification/scripts"
CURATOR_SCRIPTS = Path(__file__).resolve().parents[2] / "mathmap-curator-agent/scripts"
for _p in (LINKER_SCRIPTS, CARD_SCRIPTS, CURATOR_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from common import write_json
from emit_cards import emit_book_cards
from import_cardification import CardificationImport
from migrate_vault_root import plan_and_migrate_vault
from pre_ingest_audit import run_pre_ingest_audit
from reachability_audit import run_reachability_audit
from render_pdf_pages import render_pdf


def _make_pdf(pdf_path: Path) -> None:
    img = Image.new("RGB", (800, 1000), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([50, 50, 700, 300], fill=(240, 248, 255), outline=(40, 80, 180), width=2)
    img.save(pdf_path, format="PDF")


def _emit_pkg(root: Path, name: str, source_label: str, book_type: str, blocks: list[dict]) -> Path:
    pdf = root / f"{name}.pdf"
    _make_pdf(pdf)
    bdir = root / name
    wdir = bdir / "_cardification"
    render_pdf(pdf, wdir, pages_spec="1", crop_dpi=100, vlm_max_dim=600)
    write_json(
        wdir / "windows/window-0001-blocks.json",
        {
            "schema_version": "book-cardification/v2",
            "window_id": "window-0001",
            "pages": [{"page_number": 1, "page_role": "content", "blocks": blocks}],
        },
    )
    emit_book_cards(
        bdir,
        book_title=name,
        source_label=source_label,
        subject_code="070",
        book_type=book_type,
        render_overlays=False,
    )
    return bdir


class TestPreIngestMultiSourceAndMigration(unittest.TestCase):
    def test_pre_ingest_audit_multi_source_coexistence_dedup_and_gap_backfill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            kg = vault / "KnowledgeGraph"
            (kg / "讲解性知识点").mkdir(parents=True)
            (vault / ".kg-vault.json").write_text(
                json.dumps({"subject": "math", "content_directory": "KnowledgeGraph"}),
                encoding="utf-8",
            )

            # Step 1: Import Textbook A (explanatory) -> creates canonical K + Q070000000001 + tip
            pkg_a = _emit_pkg(
                root,
                "人教A版必修二测试",
                "人教A版必修二",
                "textbook",
                [
                    {
                        "block_id": "a1",
                        "reading_order": 1,
                        "block_type": "knowledge",
                        "title": "余弦定理",
                        "learning_objective": "掌握余弦定理及其推论。",
                        "markdown": "三角形中任何一边的平方等于其他两边平方的和减去这两边与它们夹角的余弦的积的两倍。",
                        "focus_summary": "$a^2 = b^2 + c^2 - 2bc\\cos A$",
                    },
                    {
                        "block_id": "a2",
                        "reading_order": 2,
                        "block_type": "tip",
                        "title": "注意角的位置",
                        "related_block_ids": ["a1"],
                        "markdown": "公式右侧减号后面一定是所求边对应的夹角。",
                    },
                    {
                        "block_id": "a3",
                        "reading_order": 3,
                        "block_type": "question",
                        "title": "例1",
                        "related_block_ids": ["a1"],
                        "markdown": "在 $\\triangle ABC$ 中，已知 $b=3, c=4, A=60^\\circ$，求 $a$。",
                    },
                    {
                        "block_id": "a4",
                        "reading_order": 4,
                        "block_type": "answer",
                        "title": "例1解析",
                        "answer_for_block_id": "a3",
                        "markdown": "由余弦定理得 $a = \\sqrt{13}$。",
                    },
                ],
            )
            res_a = CardificationImport(vault, pkg_a, source_id="rja-bixiu2").apply(backup_dir=root / "bk_a")
            self.assertTrue(res_a["applied"])
            self.assertTrue((kg / "讲解性知识点/知识点-余弦定理.md").is_file())
            orig_k_body = (kg / "讲解性知识点/知识点-余弦定理.md").read_text(encoding="utf-8")

            # Step 2: Import Textbook B (another explanatory textbook explaining SAME K + colliding tip + SAME Q!)
            pkg_b = _emit_pkg(
                root,
                "北师大版必修二测试",
                "北师大版必修二",
                "textbook",
                [
                    {
                        "block_id": "b1",
                        "reading_order": 1,
                        "block_type": "knowledge",
                        "title": "余弦定理",
                        "learning_objective": "通过向量数量积推导余弦定理。",
                        "markdown": "利用平面向量的数量积可以简洁推导出余弦定理。",
                        "focus_summary": "向量推导余弦定理。",
                    },
                    {
                        "block_id": "b2",
                        "reading_order": 2,
                        "block_type": "tip",
                        "title": "注意角的位置",
                        "related_block_ids": ["b1"],
                        "markdown": "北师大版特别提醒：向量夹角起点要重合。",
                    },
                    {
                        "block_id": "b3",
                        "reading_order": 3,
                        "block_type": "question",
                        "title": "例2",
                        "related_block_ids": ["b1"],
                        "markdown": "在 $\\triangle ABC$ 中，已知 $b=3, c=4, A=60^\\circ$，求 $a$。",
                    },
                    {
                        "block_id": "b4",
                        "reading_order": 4,
                        "block_type": "answer",
                        "title": "例2解析",
                        "answer_for_block_id": "b3",
                        "markdown": "北师大解法：$a^2 = 9 + 16 - 12 = 13$，故 $a = \\sqrt{13}$。",
                    },
                ],
            )
            pre_b = run_pre_ingest_audit(vault, pkg_b, out_dir=root / "pre_b")
            self.assertEqual(pre_b["summary"]["exact_duplicate_questions"], 1)
            self.assertGreaterEqual(pre_b["summary"]["auxiliary_title_disambiguated"], 1)
            self.assertTrue(
                any(a["src_rel"] == "小提示/小提示-注意角的位置.md" and a["action"] == "TITLE_COLLISION_DISAMBIGUATE" for a in pre_b["auxiliary_dedup"])
            )
            self.assertEqual(pre_b["summary"]["decision_counts"].get("EXISTING_K_NEW_EXPLANATION"), 1)

            res_b = CardificationImport(vault, pkg_b, source_id="bsd-bixiu2").apply(backup_dir=root / "bk_b")
            self.assertTrue(res_b["applied"])
            # Original canonical K prose untouched, and now projects 来源讲解!
            k_after_b = (kg / "讲解性知识点/知识点-余弦定理.md").read_text(encoding="utf-8")
            self.assertIn("三角形中任何一边的平方", k_after_b)
            self.assertIn("来源讲解:", k_after_b)
            self.assertEqual(len(list((kg / "讲解性知识点/多源讲解").glob("讲解-余弦定理（*）.md"))), 1)
            # Colliding tip was disambiguated instead of overwriting
            self.assertTrue((kg / "小提示/小提示-注意角的位置.md").is_file())
            self.assertEqual(len(list((kg / "小提示").glob("小提示-注意角的位置（*）.md"))), 1)
            # Exact duplicate question reused Q070000000001 and appended A070000000001-02!
            self.assertTrue((kg / "习题/解析/A070000000001-02.md").is_file())
            q1_text = (kg / "习题/Q070000000001.md").read_text(encoding="utf-8")
            self.assertIn("A070000000001-02", q1_text)
            # Idempotent replay
            replay_b = CardificationImport(vault, pkg_b, source_id="bsd-bixiu2").report()
            self.assertEqual(replay_b["summary"]["create"], 0)
            self.assertEqual(replay_b["summary"]["update"], 0)

            # Step 3: Import Summary Checklist with 1 matched K + 2 missing explanatory Ks (1 DEFER_HOLD_OUT, 1 CREATE_STUB_K)
            pkg_s = _emit_pkg(
                root,
                "2026高中知识清单",
                "2026版《高中知识清单·数学》",
                "summary-checklist",
                [
                    {
                        "block_id": "s1",
                        "reading_order": 1,
                        "block_type": "knowledge",
                        "title": "余弦定理",
                        "learning_objective": "速记余弦定理及变形。",
                        "markdown": "$\\cos A = \\frac{b^2+c^2-a^2}{2bc}$。",
                    },
                    {
                        "block_id": "s2",
                        "reading_order": 2,
                        "block_type": "knowledge",
                        "title": "极值点偏移",
                        "learning_objective": "掌握对称构造函数处理极值点偏移。",
                        "markdown": "构造对称函数 $F(x)=f(x)-f(2x_0-x)$。",
                    },
                    {
                        "block_id": "s3",
                        "reading_order": 3,
                        "block_type": "knowledge",
                        "title": "阿波罗尼斯圆",
                        "learning_objective": "掌握定比动点轨迹圆。",
                        "markdown": "$PA/PB = \\lambda (\\lambda > 0, \\lambda \\neq 1)$ 的轨迹为圆。",
                    },
                ],
            )
            pre_s = run_pre_ingest_audit(vault, pkg_s, out_dir=root / "pre_s")
            self.assertEqual(pre_s["summary"]["missing_explanatory_gaps_count"], 2)
            self.assertTrue((root / "pre_s/missing-explanatory-knowledge-gaps.md").is_file())
            self.assertTrue((root / "pre_s/pre-ingest-report.md").is_file())

            # Build reviewed alignment: s1->MATCHED, s2->DEFER_HOLD_OUT, s3->CREATE_STUB_K
            s_cards = {c["title"]: c["id"] for c in json.loads((pkg_s / "_cardification/cardification-manifest.json").read_text(encoding="utf-8"))["cards"]}
            review = {
                "schema_version": "kg-alignment-review/v1",
                "status": "approved",
                "entries": [
                    {
                        "local_id": s_cards["余弦定理"],
                        "decision": "MATCHED",
                        "targets": ["讲解性知识点/知识点-余弦定理.md"],
                    },
                    {
                        "local_id": s_cards["极值点偏移"],
                        "decision": "DEFER_HOLD_OUT",
                        "missing_topic": "极值点偏移",
                        "reason": "等待导数专题讲解入库",
                    },
                    {
                        "local_id": s_cards["阿波罗尼斯圆"],
                        "decision": "CREATE_STUB_K",
                        "stub_title": "阿波罗尼斯圆",
                        "stub_prerequisites": ["[[KnowledgeGraph/讲解性知识点/知识点-余弦定理.md]]"],
                    },
                ],
            }
            res_s = CardificationImport(vault, pkg_s, source_id="checklist-2026", alignment_review=review).apply(backup_dir=root / "bk_s")
            self.assertTrue(res_s["applied"])
            self.assertEqual(res_s["deferred_gap_count"], 1)
            self.assertEqual(res_s["stub_k_created_count"], 1)
            self.assertTrue((kg / "讲解性知识点/知识点-阿波罗尼斯圆.md").is_file())
            self.assertIn("来源总结:", (kg / "讲解性知识点/知识点-余弦定理.md").read_text(encoding="utf-8"))
            self.assertTrue((kg / ".kg-linker/pending-knowledge-gaps.json").is_file())

            # Reachability audit on the entire vault MUST PASS with 0 islands!
            reach = run_reachability_audit(vault)
            self.assertTrue(reach["passed"], msg=json.dumps(reach, ensure_ascii=False, indent=2))
            self.assertEqual(reach["island_count"], 0)

            # Step 4: Later textbook imports explanatory K "极值点偏移" -> detects late-binding gap resolution!
            pkg_c = _emit_pkg(
                root,
                "导数压轴讲解",
                "导数压轴讲解",
                "textbook",
                [
                    {
                        "block_id": "c1",
                        "reading_order": 1,
                        "block_type": "knowledge",
                        "title": "极值点偏移",
                        "learning_objective": "理解极值点偏移的严格证明。",
                        "markdown": "利用单调性与对称差函数严格证明极值点偏移不等式。",
                        "focus_summary": "对称构造函数证极值点偏移。",
                    }
                ],
            )
            res_c = CardificationImport(vault, pkg_c, source_id="deriv-lecture").apply(backup_dir=root / "bk_c")
            self.assertEqual(len(res_c["resolved_pending_gaps"]), 1)
            self.assertEqual(res_c["resolved_pending_gaps"][0]["missing_topic"], "极值点偏移")

    def test_migrate_vault_root_mathmap_to_knowledgegraph_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            mm = vault / "Mathmap"
            for d in ("知识点", "知识串联/人教A-必修一/第一章", "canvas/四层/人教A-必修一", ".mathmap-linker"):
                (mm / d).mkdir(parents=True)

            k_file = mm / "知识点/知识点-集合的含义.md"
            k_file.write_text(
                '---\nid: "K001"\nkind: "knowledge"\ntitle: "集合的含义"\nknowledge_number: 1\n'
                'learning_objective: "理解集合。"\n---\n正文\n',
                encoding="utf-8",
            )
            l_file = mm / "知识串联/人教A-必修一/第一章/集合的概念.md"
            l_file.write_text(
                '---\nid: "L001"\norganizer_role: "lesson-unit"\ntitle: "集合的概念"\n'
                'canvas: ["[[Mathmap/canvas/四层/人教A-必修一/canvas-集合的概念.canvas]]"]\n---\n'
                '![](../../../知识点/知识点-集合的含义.md)\n',
                encoding="utf-8",
            )
            c_file = mm / "canvas/四层/人教A-必修一/canvas-集合的概念.canvas"
            c_file.write_text(
                json.dumps(
                    {
                        "nodes": [
                            {"id": "n1", "type": "file", "file": "Mathmap/知识点/知识点-集合的含义.md"},
                        ],
                        "edges": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (mm / ".mathmap-linker/import-registry.json").write_text(
                json.dumps({"files": {"Mathmap/知识点/知识点-集合的含义.md": {"sha256": "old"}}}, ensure_ascii=False),
                encoding="utf-8",
            )

            # Dry run first: zero disk changes
            dry = plan_and_migrate_vault(vault, apply=False)
            self.assertEqual(dry["status"], "dry_run")
            self.assertTrue(mm.is_dir())
            self.assertFalse((vault / "KnowledgeGraph").exists())
            self.assertGreaterEqual(dry["summary"]["markdown_files_to_rewrite"], 1)
            self.assertEqual(dry["summary"]["canvas_files_to_rewrite"], 1)

            # Apply migration
            applied = plan_and_migrate_vault(vault, apply=True, backup_dir=root / "backup")
            self.assertTrue(applied["applied"])
            self.assertEqual(applied["post_migration_link_audit"]["broken_link_count"], 0)
            kg = vault / "KnowledgeGraph"
            self.assertTrue(kg.is_dir())
            self.assertFalse(mm.exists())
            self.assertTrue((kg / "讲解性知识点/知识点-集合的含义.md").is_file())
            self.assertTrue((kg / "总结性知识点").is_dir())
            self.assertTrue((kg / "讲解性知识点/多源讲解").is_dir())
            self.assertIn("../../../讲解性知识点/知识点-集合的含义.md", (kg / "知识串联/人教A-必修一/第一章/集合的概念.md").read_text(encoding="utf-8"))
            self.assertIn("KnowledgeGraph/讲解性知识点/知识点-集合的含义.md", (kg / "canvas/四层/人教A-必修一/canvas-集合的概念.canvas").read_text(encoding="utf-8"))
            self.assertTrue((vault / ".kg-vault.json").is_file())


if __name__ == "__main__":
    unittest.main()
