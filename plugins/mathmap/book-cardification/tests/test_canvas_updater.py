#!/usr/bin/env python3
"""Unit tests for Module 1: canvas_audit.py and canvas_updater.py."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from canvas_audit import run_audit
from canvas_updater import (
    apply_master_link_mapping,
    batch_attach_concepts,
    build_full_scope_canvases,
    build_lesson_canvas_update,
    serialize_canvas,
    validate_canvas_payload,
)
from canvas_core import VaultIndex


def _build_fixture_vault(root: Path) -> Path:
    mm = root / "Mathmap"
    for d in [
        "知识点",
        "概念或公式",
        "问题袋",
        "习题",
        "知识串联/人教A/第二章/2.1 节",
        "题型/按章节分类/人教A/第二章",
        "canvas/三层/人教A",
        "canvas/四层/人教A",
        ".mathmap-linker/concept-ownership",
    ]:
        (mm / d).mkdir(parents=True, exist_ok=True)

    (mm / "知识点" / "平行判定.md").write_text(
        '---\nid: "K11111111111111"\nkind: "knowledge"\ntitle: "平行判定"\nknowledge_number: 1\n---\n两条直线斜率相等。\n',
        encoding="utf-8",
    )
    (mm / "概念或公式" / "平行斜率公式.md").write_text(
        '---\nid: "C11111111111111"\nkind: "concept_formula"\ntitle: "平行斜率公式"\n来源: ["人教A"]\n---\n两直线不重合且斜率存在时 $l_1 \\parallel l_2 \\iff k_1 = k_2$。\n',
        encoding="utf-8",
    )
    (mm / ".mathmap-linker" / "concept-ownership" / "K11111111111111.json").write_text(
        json.dumps(
            {
                "knowledge_id": "K11111111111111",
                "concepts": [
                    {
                        "id": "C11111111111111",
                        "title": "平行斜率公式",
                        "path": "Mathmap/概念或公式/平行斜率公式.md",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (mm / "问题袋" / "思考-平行条件.md").write_text(
        '---\nid: "P11111111111111"\nkind: "problem"\ntitle: "思考-平行条件"\n引出知识点: ["[[Mathmap/知识点/平行判定.md]]"]\n来源: ["人教A"]\n---\n两直线平行时斜率有何关系？\n',
        encoding="utf-8",
    )
    (mm / "习题" / "Q070000000001.md").write_text(
        '---\nid: "Q070000000001"\nkind: "question"\n---\n已知直线平行，求参数。\n',
        encoding="utf-8",
    )
    (mm / "题型/按章节分类/人教A/第二章/平行判定练习.md").write_text(
        '---\nid: "ex1"\norganizer_role: "source-exercise-page"\n---\n![](../../../../习题/Q070000000001.md)\n',
        encoding="utf-8",
    )
    (mm / "题型/按章节分类/人教A/第二章/习题2.1.md").write_text(
        '---\nid: "ex_sec"\norganizer_role: "source-exercise-page"\n---\n![](../../../../习题/Q070000000001.md)\n',
        encoding="utf-8",
    )
    (mm / "知识串联/人教A/第二章/2.1 节/平行判定.md").write_text(
        '---\n'
        'id: "lesson1"\n'
        'organizer_role: "lesson-unit"\n'
        'source_id: "rja-1"\n'
        'source_organizer_key: "sec-21"\n'
        'knowledge_ids: ["K11111111111111"]\n'
        'title: "平行判定"\n'
        '相关练习组织: ["[[Mathmap/题型/按章节分类/人教A/第二章/平行判定练习.md]]"]\n'
        '相关练习组织（范围关联）: ["[[Mathmap/题型/按章节分类/人教A/第二章/习题2.1.md]]"]\n'
        'canvas:\n'
        '  - "[[Mathmap/canvas/四层/人教A/canvas-平行判定.canvas]]"\n'
        '---\n'
        '# 平行判定\n\n'
        '## 情境引入与思考\n\n'
        '![](../../../../问题袋/思考-平行条件.md)\n\n'
        '## 知识讲解\n\n'
        '![](../../../../知识点/平行判定.md)\n\n'
        '### 例题\n\n'
        '![](../../../../习题/Q070000000001.md)\n\n'
        '## 本节练习\n\n'
        '![](../../../../题型/按章节分类/人教A/第二章/平行判定练习.md)\n',
        encoding="utf-8",
    )
    # Parent L3 canvas
    (mm / "canvas/三层/人教A/canvas-平行判定.canvas").write_text(
        json.dumps(
            {
                "nodes": [
                    {"id": "1111111111111111", "type": "text", "text": "# 2.1", "x": 0, "y": -240, "width": 700, "height": 130},
                    {"id": "2222222222222222", "type": "text", "text": "[[Mathmap/知识点/平行判定|平行判定]]", "x": 400, "y": 200, "width": 250, "height": 60},
                ],
                "edges": [],
                "mathmap": {"contract": "knowledge-canvas/v1", "level": "三层", "source_id": "rja-1"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return root


class TestCanvasModule(unittest.TestCase):
    def test_create_lesson_canvas_preserves_manual_edits_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            index = VaultIndex(vault)
            lesson_abs = vault / "Mathmap/知识串联/人教A/第二章/2.1 节/平行判定.md"
            canvas_abs = vault / "Mathmap/canvas/四层/人教A/canvas-平行判定.canvas"
            parent_abs = vault / "Mathmap/canvas/三层/人教A/canvas-平行判定.canvas"

            # 1. Create fresh L4 canvas
            data, changes = build_lesson_canvas_update(index, lesson_abs, canvas_abs, parent_abs)
            self.assertEqual(validate_canvas_payload(index, canvas_abs, data), [])
            texts = [n["text"] for n in data["nodes"]]
            self.assertTrue(any("思考-平行条件" in t for t in texts))
            self.assertTrue(any("平行判定|平行判定" in t for t in texts))
            self.assertTrue(any("Q070000000001|Q070000000001" in t for t in texts))
            self.assertTrue(any("平行判定练习|平行判定练习" in t for t in texts))
            # Range-only exercise page must NOT be added as lesson practice card
            self.assertFalse(any("习题2.1" in t for t in texts))
            # Concise non-duplicate formula embedded INSIDE the knowledge card (no separate concept box!)
            kp_node = next(n for n in data["nodes"] if "Mathmap/知识点/平行判定|" in n["text"])
            self.assertIn("![[Mathmap/概念或公式/平行斜率公式|平行斜率公式]]", kp_node["text"])
            self.assertEqual(sum(1 for n in data["nodes"] if "平行斜率公式" in n["text"]), 1)
            self.assertGreaterEqual(kp_node["width"], 330)
            self.assertGreaterEqual(kp_node["height"], 200)

            # Write to disk, then manually drag kp_node and add a manual annotation
            kp_node["x"] = 512
            kp_node["y"] = 333
            kp_node["color"] = "4"
            data["nodes"].append(
                {"id": "deadbeef12345678", "type": "text", "text": "我的手工批注", "x": 100, "y": 600, "width": 200, "height": 80}
            )
            canvas_abs.write_text(serialize_canvas(data), encoding="utf-8")

            # 2. Re-run incrementally: zero changes and manual edits intact
            index2 = VaultIndex(vault)
            data2, changes2 = build_lesson_canvas_update(index2, lesson_abs, canvas_abs, parent_abs)
            self.assertEqual(changes2, [])
            kp_node2 = next(n for n in data2["nodes"] if n["id"] == kp_node["id"])
            self.assertEqual((kp_node2["x"], kp_node2["y"], kp_node2["color"]), (512, 333, "4"))
            self.assertTrue(any(n["id"] == "deadbeef12345678" for n in data2["nodes"]))

    def test_forbidden_canvas_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            index = VaultIndex(vault)
            lesson_abs = vault / "Mathmap/知识串联/人教A/第二章/2.1 节/平行判定.md"
            bad_canvas = vault / "Mathmap/题型/按章节分类/人教A/第二章/平行判定练习.canvas"
            with self.assertRaises(ValueError):
                build_lesson_canvas_update(index, lesson_abs, bad_canvas)

    def test_canvas_audit_catches_missing_concepts_and_l3_defects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            rep = run_audit(vault)
            summary = rep["issue_summary"]
            # L3 canvas has knowledge node without in-node focus/concise formula embed, and lacks intro & section exercise
            self.assertGreaterEqual(summary.get("missing_innode_focus_embed", 0), 1)
            self.assertGreaterEqual(summary.get("l3_missing_section_intro", 0), 1)
            self.assertGreaterEqual(summary.get("l3_missing_section_exercise", 0), 1)

            # Adding a standalone external concept box or putting an atom link on L1 must fail audit
            mm = vault / "Mathmap"
            (mm / "canvas/一层").mkdir(parents=True, exist_ok=True)
            (mm / "canvas/一层/canvas-人教A.canvas").write_text(
                json.dumps(
                    {
                        "nodes": [
                            {"id": "a1" * 8, "type": "text", "text": "[[Mathmap/概念或公式/平行斜率公式|平行斜率公式]]", "x": 0, "y": 0, "width": 250, "height": 60}
                        ],
                        "edges": [],
                        "mathmap": {"contract": "knowledge-canvas/v1", "level": "一层", "source_id": "rja-1"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            l3_path = mm / "canvas/三层/人教A/canvas-平行判定.canvas"
            l3_data = json.loads(l3_path.read_text(encoding="utf-8"))
            l3_data["nodes"].append(
                {"id": "b1" * 8, "type": "text", "text": "[[Mathmap/概念或公式/平行斜率公式|平行斜率公式]]", "x": 400, "y": 400, "width": 250, "height": 56}
            )
            l3_path.write_text(serialize_canvas(l3_data), encoding="utf-8")
            rep2 = run_audit(vault)
            self.assertGreaterEqual(rep2["issue_summary"].get("standalone_concept_card_forbidden", 0), 1)
            self.assertGreaterEqual(rep2["issue_summary"].get("higher_layer_forbidden_atom_link", 0), 1)

    def test_master_link_mapping_preserves_aliases_and_geometry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            canvas_abs = Path(tmp) / "mathmap.canvas"
            orig = {
                "nodes": [
                    {
                        "id": "aaaaaaaaaaaaaaaa",
                        "type": "text",
                        "text": "[[Mathmap/知识串联/人教A/旧路径|圆的标准方程]]",
                        "x": 123,
                        "y": 456,
                        "width": 300,
                        "height": 70,
                    }
                ],
                "edges": [],
            }
            canvas_abs.write_text(json.dumps(orig, ensure_ascii=False), encoding="utf-8")
            updated, changes = apply_master_link_mapping(
                canvas_abs,
                {"Mathmap/知识串联/人教A/旧路径": "Mathmap/知识串联/人教A/圆的标准方程及其推导"},
            )
            self.assertEqual(len(changes), 1)
            node = updated["nodes"][0]
            self.assertEqual(node["text"], "[[Mathmap/知识串联/人教A/圆的标准方程及其推导|圆的标准方程]]")
            self.assertEqual((node["x"], node["y"]), (123, 456))

    def test_batch_attach_concepts_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            dry = batch_attach_concepts(vault, apply=False)
            self.assertEqual(dry["canvases_to_update"], 1)
            self.assertEqual(dry["total_concept_cards_added"], 1)
            res = batch_attach_concepts(
                vault,
                apply=True,
                backup_dir=vault / "Mathmap/.mathmap-linker/repairs/batch-c/backup",
            )
            self.assertTrue(res["applied"])
            repeat = batch_attach_concepts(vault, apply=False)
            self.assertEqual(repeat["canvases_to_update"], 0)

    def test_full_scope_builds_l1_l2_l3_l4_focus_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            mm = vault / "Mathmap"
            # Add a focus card and article-review record for K11111111111111
            (mm / "概念或公式/重点").mkdir(parents=True, exist_ok=True)
            (mm / "概念或公式/重点/重点-平行判定.md").write_text(
                '---\nid: "H11111111111111"\nkind: "focus"\ntitle: "平行判定"\nknowledge_id: "K11111111111111"\n---\n\n$l_1 \\parallel l_2 \\iff k_1=k_2$\n',
                encoding="utf-8",
            )
            (mm / ".mathmap-linker/article-reviews").mkdir(parents=True, exist_ok=True)
            (mm / ".mathmap-linker/article-reviews/K11111111111111.json").write_text(
                json.dumps(
                    {
                        "knowledge_id": "K11111111111111",
                        "focus": {"id": "H11111111111111", "title": "平行判定", "path": "Mathmap/概念或公式/重点/重点-平行判定.md"},
                        "concepts": [{"id": "C11111111111111", "title": "平行斜率公式", "path": "Mathmap/概念或公式/平行斜率公式.md"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            dry = build_full_scope_canvases(vault, "人教A", apply=False)
            self.assertEqual(dry["validation_errors"], [])
            self.assertEqual(dry["canvases_to_write"], 4)  # L4 + L3 + L2 + L1
            res = build_full_scope_canvases(
                vault,
                "人教A",
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/full-scope/backup",
            )
            self.assertTrue(res["applied"])
            self.assertTrue((mm / "canvas/一层/canvas-人教A.canvas").is_file())
            self.assertTrue((mm / "canvas/二层/人教A/canvas-第二章.canvas").is_file())
            self.assertTrue((mm / "canvas/三层/人教A/canvas-节.canvas").is_file())
            self.assertTrue((mm / "canvas/四层/人教A/canvas-平行判定.canvas").is_file())
            self.assertTrue((mm / "canvas/索引.md").is_file())

            # Verify focus card embedded inside KP in L4 and duplicate formula omitted (zero standalone concept boxes)
            l4_data = json.loads((mm / "canvas/四层/人教A/canvas-平行判定.canvas").read_text(encoding="utf-8"))
            l4_kp = next(n for n in l4_data["nodes"] if "Mathmap/知识点/平行判定|" in str(n.get("text", "")))
            self.assertIn("![[Mathmap/概念或公式/重点/重点-平行判定|重点-平行判定]]", str(l4_kp.get("text", "")))
            self.assertFalse(any("平行斜率公式" in str(n.get("text", "")) for n in l4_data["nodes"]))

            # Repeat dry-run must be strictly zero changes (idempotent!)
            rep = build_full_scope_canvases(vault, "人教A", apply=False)
            self.assertEqual(rep["canvases_to_write"], 0)
            self.assertEqual(rep["lessons_to_update"], 0)
            self.assertFalse(rep["index_to_update"])
            caudit_full = run_audit(
                vault,
                scopes=[
                    "Mathmap/知识串联/人教A",
                    "Mathmap/canvas/一层",
                    "Mathmap/canvas/二层",
                    "Mathmap/canvas/三层/人教A/canvas-节.canvas",
                    "Mathmap/canvas/四层",
                ],
            )
            self.assertTrue(caudit_full["gate_passed"], caudit_full)

    def test_full_scope_builds_chapter_extension_units_and_passes_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            mm = vault / "Mathmap"
            kp_path = mm / "知识点/平行判定.md"
            kp_path.write_text(
                kp_path.read_text(encoding="utf-8") + "\n像这样两条直线平行的判定方法叫做斜率判定法。\n",
                encoding="utf-8",
            )
            (mm / "知识串联/人教A/第二章/阅读与思考 解析几何起源（学习单元）.md").write_text(
                '---\norganizer_role: "lesson-unit"\nsource_id: "rja-test"\ntitle: "阅读与思考 解析几何起源"\n'
                'knowledge_ids: ["K11111111111111"]\n---\n\n# 阅读与思考 解析几何起源\n\n## 知识讲解\n\n'
                '![](../../../知识点/平行判定.md)\n',
                encoding="utf-8",
            )
            (mm / "知识串联/人教A/第二章/小结（学习单元）.md").write_text(
                '---\norganizer_role: "lesson-unit"\nsource_id: "rja-test"\ntitle: "小结"\n'
                'knowledge_ids: ["K11111111111111"]\n---\n\n# 小结\n\n## 知识讲解\n\n'
                '![](../../../知识点/平行判定.md)\n',
                encoding="utf-8",
            )
            res = build_full_scope_canvases(
                vault,
                "人教A",
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/full-ext/backup",
            )
            self.assertTrue(res["applied"])
            # Extension & summary units MUST link directly from L2 without creating L3 Canvases
            self.assertFalse((mm / "canvas/三层/人教A/canvas-阅读与思考 解析几何起源.canvas").exists())
            self.assertFalse((mm / "canvas/三层/人教A/canvas-第二章 小结.canvas").exists())
            l2_text = (mm / "canvas/二层/人教A/canvas-第二章.canvas").read_text(encoding="utf-8")
            self.assertIn("%E9%98%85%E8%AF%BB%E4%B8%8E%E6%80%9D%E8%80%83", l2_text)
            self.assertIn("%E5%B0%8F%E7%BB%93", l2_text)

            # Repeat dry-run strictly 0 changes
            repeat = build_full_scope_canvases(vault, "人教A", apply=False)
            self.assertEqual(repeat["canvases_to_write"], 0)
            self.assertEqual(repeat["lessons_to_update"], 0)

            # L2/L3/L4 generated canvases & lesson properties pass canvas_audit cleanly
            caudit = run_audit(
                vault,
                scopes=[
                    "Mathmap/知识串联/人教A",
                    "Mathmap/canvas/二层/人教A/canvas-第二章.canvas",
                    "Mathmap/canvas/三层/人教A/canvas-2.1 节.canvas",
                    "Mathmap/canvas/四层/人教A/canvas-平行判定.canvas",
                ],
            )
            self.assertTrue(caudit["gate_passed"], caudit)

    def test_single_source_chunk_out_dot_output_and_global_master_canvas_audit_exemption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chunk_out = Path(tmp) / "chunk_book"
            for sub in (
                "知识点",
                "概念或公式/重点",
                "问题袋",
                "题型/按章节分类/人教A/第一章",
                "知识串联/人教A/第一章/1.1 集合",
            ):
                (chunk_out / sub).mkdir(parents=True, exist_ok=True)
            (chunk_out / "知识点/知识点-集合的概念.md").write_text(
                '---\nlocal_id: "LK001"\nkind: "knowledge"\ntitle: "集合的概念"\n---\n集合由元素组成。\n',
                encoding="utf-8",
            )
            (chunk_out / "概念或公式/重点/重点-集合的概念.md").write_text(
                '---\nlocal_id: "LH001"\nkind: "focus"\ntitle: "重点-集合的概念"\n---\n集合元素具确定性、互异性、无序性。\n',
                encoding="utf-8",
            )
            (chunk_out / "问题袋/情境引入-集合.md").write_text(
                '---\nlocal_id: "LP001"\nkind: "problem"\ntitle: "情境引入-集合"\n---\n观察全体偶数。\n',
                encoding="utf-8",
            )
            (chunk_out / "题型/按章节分类/人教A/第一章/1.1 集合练习.md").write_text(
                '---\nkind: "exercise_page"\ntitle: "1.1 集合练习"\n---\n练习内容。\n',
                encoding="utf-8",
            )
            (chunk_out / "知识串联/人教A/第一章/1.1 集合/集合的概念.md").write_text(
                '---\norganizer_role: "lesson-unit"\nsource_id: "rja-1"\ntitle: "集合的概念"\n---\n\n'
                '# 集合的概念\n\n![](../../../../问题袋/情境引入-集合.md)\n\n![](../../../../知识点/知识点-集合的概念.md)\n\n'
                '## 本节练习\n\n![](../../../../题型/按章节分类/人教A/第一章/1.1 集合练习.md)\n',
                encoding="utf-8",
            )
            (chunk_out / "chunking-report.json").write_text(
                json.dumps(
                    {
                        "article_reviews": {
                            "LK001": {
                                "knowledge_local_id": "LK001",
                                "kp_path": "知识点/知识点-集合的概念.md",
                                "focus": {
                                    "local_id": "LH001",
                                    "path": "概念或公式/重点/重点-集合的概念.md",
                                },
                                "concepts": [],
                            }
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = build_full_scope_canvases(
                chunk_out,
                system_name="人教A",
                output_dir=".",
                apply=True,
                backup_dir=Path(tmp) / "bak",
                sync_lesson_props=True,
            )
            self.assertTrue(res["applied"])
            self.assertTrue((chunk_out / "canvas/一层/canvas-人教A.canvas").is_file())
            self.assertTrue((chunk_out / "canvas/四层/人教A/canvas-集合的概念.canvas").is_file())
            audit = run_audit(chunk_out, output_dir=".")
            self.assertTrue(audit["gate_passed"], audit)

            # Verify canvas/miaomathmap.canvas is recognized as global fused master canvas
            (chunk_out / "canvas/miaomathmap.canvas").write_text(
                json.dumps(
                    {
                        "nodes": [
                            {
                                "id": "aaaabbbbccccdddd",
                                "type": "text",
                                "text": "[[知识点/知识点-集合的概念|集合的概念]]",
                                "x": 0,
                                "y": 0,
                                "width": 260,
                                "height": 64,
                            }
                        ],
                        "edges": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            audit2 = run_audit(chunk_out, output_dir=".")
            self.assertTrue(audit2["gate_passed"], audit2)

    def test_l3_leading_problem_fallback_and_example_only_section_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mm = root / "Mathmap"
            for sub in ("知识点", "概念或公式/重点", "问题袋", "习题", "题型/按章节分类/人教A/第三章", "知识串联/人教A/第三章/3.3 幂函数", "知识串联/人教A/第三章/3.4 函数应用", ".mathmap-linker/concept-ownership"):
                (mm / sub).mkdir(parents=True, exist_ok=True)
            (mm / "知识点/知识点-幂函数.md").write_text('---\nid: "K33"\nkind: "knowledge"\ntitle: "幂函数"\n---\n定义正文。\n', encoding="utf-8")
            (mm / "知识点/知识点-函数模型应用.md").write_text('---\nid: "K34"\nkind: "knowledge"\ntitle: "函数模型应用"\n---\n应用导言。\n', encoding="utf-8")
            (mm / "问题袋/观察-五个幂函数实例.md").write_text('---\nid: "P33"\nkind: "problem"\n---\n观察共同特征。\n', encoding="utf-8")
            (mm / "问题袋/思考-后置读图反思.md").write_text('---\nid: "P34post"\nkind: "problem"\n---\n后置思考。\n', encoding="utf-8")
            (mm / "习题/Q070000000101.md").write_text('---\nid: "Q070000000101"\nkind: "question"\n---\n例题。\n', encoding="utf-8")
            (mm / "题型/按章节分类/人教A/第三章/习题3.3.md").write_text('---\nid: "ex33"\norganizer_role: "source-exercise-page"\n---\n![](../../../../习题/Q070000000101.md)\n', encoding="utf-8")
            (mm / "题型/按章节分类/人教A/第三章/习题3.4.md").write_text('---\nid: "ex34"\norganizer_role: "source-exercise-page"\n---\n![](../../../../习题/Q070000000101.md)\n', encoding="utf-8")
            (mm / "知识串联/人教A/第三章/3.3 幂函数/幂函数.md").write_text(
                '---\nid: "L33"\norganizer_role: "lesson-unit"\nsource_id: "rja-1"\nsource_organizer_key: "lesson-3.3.1"\n'
                'knowledge_ids: ["K33"]\ntitle: "幂函数"\n'
                '相关练习组织: ["[[Mathmap/题型/按章节分类/人教A/第三章/习题3.3.md]]"]\n'
                '相关练习组织（范围关联）: ["[[Mathmap/题型/按章节分类/人教A/第三章/习题3.3.md]]"]\n---\n\n'
                '## 知识讲解\n\n![](../../../../问题袋/观察-五个幂函数实例.md)\n\n![](../../../../知识点/知识点-幂函数.md)\n',
                encoding="utf-8",
            )
            (mm / "知识串联/人教A/第三章/3.4 函数应用/函数应用.md").write_text(
                '---\nid: "L34"\norganizer_role: "lesson-unit"\nsource_id: "rja-1"\nsource_organizer_key: "lesson-3.4.1"\n'
                'knowledge_ids: ["K34"]\ntitle: "函数应用"\n'
                '相关练习组织: ["[[Mathmap/题型/按章节分类/人教A/第三章/习题3.4.md]]"]\n'
                '相关练习组织（范围关联）: ["[[Mathmap/题型/按章节分类/人教A/第三章/习题3.4.md]]"]\n---\n\n'
                '## 知识讲解\n\n![](../../../../知识点/知识点-函数模型应用.md)\n\n![](../../../../习题/Q070000000101.md)\n\n![](../../../../问题袋/思考-后置读图反思.md)\n',
                encoding="utf-8",
            )
            res = build_full_scope_canvases(root, "人教A", apply=True, backup_dir=root / "bak")
            self.assertTrue(res["applied"])
            l3_33 = json.loads((mm / "canvas/三层/人教A/canvas-幂函数.canvas").read_text(encoding="utf-8"))
            self.assertTrue(any("观察-五个幂函数实例" in str(n.get("text", "")) or "%E8%A7%82%E5%AF%9F-" in str(n.get("text", "")) for n in l3_33["nodes"]))
            caudit = run_audit(root)
            self.assertTrue(caudit["gate_passed"], caudit)

    def test_migrate_legacy_stacked_concepts_and_preserve_manual_innode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            mm = vault / "Mathmap"
            for sub in ("概念或公式/重点", "概念或公式/公式", "概念或公式/概念"):
                (mm / sub).mkdir(parents=True, exist_ok=True)
            (mm / "知识点/知识点-人工已改.md").write_text(
                '---\nid: "K22222222222222"\nkind: "knowledge"\ntitle: "人工已改"\n---\n正文。\n',
                encoding="utf-8",
            )
            (mm / "概念或公式/重点/重点-平行判定.md").write_text(
                '---\nid: "H1"\nkind: "focus"\ntitle: "平行判定"\nknowledge_id: "K11111111111111"\n---\n两条直线斜率存在且不重合时，$l_1 \\parallel l_2 \\iff k_1 = k_2$。\n',
                encoding="utf-8",
            )
            (mm / "概念或公式/重点/重点-人工已改.md").write_text(
                '---\nid: "H2"\nkind: "focus"\ntitle: "人工已改"\nknowledge_id: "K22222222222222"\n---\n重点。\n',
                encoding="utf-8",
            )
            # Concise non-duplicate formula (<=2 lines, <=140 chars, distinct math) -> MUST be included as 2nd embed
            (mm / "概念或公式/公式/公式-辅助距离公式.md").write_text(
                '---\nid: "Fshort"\nkind: "concept_formula"\n---\n垂直距离简式：\n$$d = \\frac{|c_1-c_2|}{\\sqrt{A^2+B^2}}$$\n',
                encoding="utf-8",
            )
            # Long table formula (>2 lines / >140 chars / has table) -> MUST be skipped
            (mm / "概念或公式/公式/公式-长表公式.md").write_text(
                '---\nid: "Flong"\nkind: "concept_formula"\n---\n| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n',
                encoding="utf-8",
            )
            # Ordinary concept note -> MUST NOT be embedded on canvas
            (mm / "概念或公式/概念/概念-倾斜角定义.md").write_text(
                '---\nid: "Cconc"\nkind: "concept_formula"\n---\n定义说明。\n',
                encoding="utf-8",
            )
            (mm / ".mathmap-linker/concept-ownership/K11111111111111.json").write_text(
                json.dumps(
                    {
                        "knowledge_id": "K11111111111111",
                        "focus": {"id": "H1", "title": "平行判定", "path": "Mathmap/概念或公式/重点/重点-平行判定.md"},
                        "concepts": [
                            {"id": "C11111111111111", "title": "平行斜率公式", "path": "Mathmap/概念或公式/平行斜率公式.md"},
                            {"id": "Flong", "title": "长表公式", "path": "Mathmap/概念或公式/公式/公式-长表公式.md"},
                            {"id": "Fshort", "title": "辅助距离公式", "path": "Mathmap/概念或公式/公式/公式-辅助距离公式.md"},
                            {"id": "Cconc", "title": "倾斜角定义", "path": "Mathmap/概念或公式/概念/概念-倾斜角定义.md"},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (mm / ".mathmap-linker/concept-ownership/K22222222222222.json").write_text(
                json.dumps(
                    {
                        "knowledge_id": "K22222222222222",
                        "focus": {"id": "H2", "title": "人工已改", "path": "Mathmap/概念或公式/重点/重点-人工已改.md"},
                        "concepts": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # Build legacy L4 canvas with stacked boxes under KP1 and a manually tailored KP2 (311x178)
            l4_abs = mm / "canvas/四层/人教A/canvas-平行判定.canvas"
            l4_abs.write_text(
                json.dumps(
                    {
                        "nodes": [
                            {"id": "1000000000000001", "type": "text", "text": "# 平行判定", "x": 0, "y": -240, "width": 700, "height": 130},
                            {"id": "2000000000000001", "type": "text", "text": "[[Mathmap/知识点/平行判定|平行判定]]", "x": 200, "y": 200, "width": 260, "height": 60},
                            {"id": "2000000000000002", "type": "text", "text": "[[Mathmap/概念或公式/重点/重点-平行判定|重点-平行判定]]", "x": 200, "y": 282, "width": 260, "height": 56},
                            {"id": "2000000000000003", "type": "text", "text": "[[Mathmap/概念或公式/公式/公式-长表公式|公式-长表公式]]", "x": 200, "y": 356, "width": 260, "height": 56},
                            {"id": "2000000000000004", "type": "text", "text": "[[Mathmap/概念或公式/公式/公式-辅助距离公式|公式-辅助距离公式]]", "x": 200, "y": 430, "width": 260, "height": 56},
                            {"id": "2000000000000005", "type": "text", "text": "[[Mathmap/概念或公式/概念/概念-倾斜角定义|概念-倾斜角定义]]", "x": 200, "y": 504, "width": 260, "height": 56},
                            {
                                "id": "3000000000000001",
                                "type": "text",
                                "text": "[[Mathmap/知识点/知识点-人工已改|知识点-人工已改]]\n![[Mathmap/概念或公式/重点/重点-人工已改|重点-人工已改]]",
                                "x": 620,
                                "y": 200,
                                "width": 311,
                                "height": 178,
                            },
                        ],
                        "edges": [],
                        "mathmap": {"contract": "knowledge-canvas/v1", "level": "四层", "source_id": "rja-1"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            res = batch_attach_concepts(
                vault,
                scopes=["Mathmap/canvas/四层/人教A/canvas-平行判定.canvas"],
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/mig/backup",
            )
            self.assertTrue(res["applied"])
            self.assertEqual(res["removed_standalone_concept_cards"], 4)
            self.assertEqual(res["innode_embeds_added"], 2)

            migrated = json.loads(l4_abs.read_text(encoding="utf-8"))
            self.assertEqual(len(migrated["nodes"]), 3)
            kp1 = next(n for n in migrated["nodes"] if n["id"] == "2000000000000001")
            self.assertIn("![[Mathmap/概念或公式/重点/重点-平行判定|重点-平行判定]]", kp1["text"])
            self.assertIn("![[Mathmap/概念或公式/公式/公式-辅助距离公式|公式-辅助距离公式]]", kp1["text"])
            self.assertNotIn("公式-长表公式", kp1["text"])
            self.assertNotIn("概念-倾斜角定义", kp1["text"])
            self.assertNotIn("平行斜率公式", kp1["text"])
            self.assertGreaterEqual(kp1["height"], 265)

            # Manual card dimensions & text remain 100% untouched
            kp2 = next(n for n in migrated["nodes"] if n["id"] == "3000000000000001")
            self.assertEqual((kp2["width"], kp2["height"]), (311, 178))

            # Passes L4 audit and repeat dry-run yields zero changes
            aud = run_audit(vault, scopes=["Mathmap/canvas/四层/人教A/canvas-平行判定.canvas"])
            self.assertEqual(aud["canvases_with_issues"], 0, aud)
            rep = batch_attach_concepts(vault, scopes=["Mathmap/canvas/四层/人教A/canvas-平行判定.canvas"], apply=False)
            self.assertEqual(rep["canvases_to_update"], 0)

    def test_l2_direct_extension_unit_links_without_canvas_pass_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            mm = vault / "Mathmap"
            chap_dir = mm / "知识串联/人教A/第一章 集合"
            chap_dir.mkdir(parents=True, exist_ok=True)
            (mm / "canvas/二层/人教A").mkdir(parents=True, exist_ok=True)
            (mm / "canvas/三层/人教A/canvas-1.1 节.canvas").write_text(
                serialize_canvas(
                    {
                        "nodes": [
                            {"id": "1000000000000010", "type": "text", "text": "[[Mathmap/知识点/平行判定|平行判定]]", "x": 0, "y": 0, "width": 260, "height": 60}
                        ],
                        "edges": [],
                        "mathmap": {"contract": "knowledge-canvas/v1", "level": "三层", "source_id": "rja-1"},
                    }
                ),
                encoding="utf-8",
            )
            (chap_dir / "1.1 节（学习单元）.md").write_text(
                '---\nkind: "lesson-unit"\ncanvas:\n  - "[[Mathmap/canvas/三层/人教A/canvas-1.1 节.canvas]]"\n---\n# 1.1\n',
                encoding="utf-8",
            )
            (chap_dir / "阅读与思考 集合中元素的个数（学习单元）.md").write_text(
                '---\nkind: "lesson-unit"\n---\n# 阅读与思考\n',
                encoding="utf-8",
            )
            (chap_dir / "小结（学习单元）.md").write_text(
                '---\nkind: "lesson-unit"\n---\n# 小结\n',
                encoding="utf-8",
            )
            l2_rel = "Mathmap/canvas/二层/人教A/canvas-第一章.canvas"
            (mm.parent / l2_rel).write_text(
                serialize_canvas(
                    {
                        "nodes": [
                            {
                                "id": "5148e76838ce10c4",
                                "type": "text",
                                "text": (
                                    "# 第一章\n"
                                    "[1.1 节](../../%E4%B8%89%E5%B1%82/%E4%BA%BA%E6%95%99A/canvas-1.1%20%E8%8A%82.canvas)\n"
                                    "[阅读与思考 集合中元素的个数](../../../%E7%9F%A5%E8%AF%86%E4%B8%B2%E8%81%94/%E4%BA%BA%E6%95%99A/%E7%AC%AC%E4%B8%80%E7%AB%A0%20%E9%9B%86%E5%90%88/%E9%98%85%E8%AF%BB%E4%B8%8E%E6%80%9D%E8%80%83%20%E9%9B%86%E5%90%88%E4%B8%AD%E5%85%83%E7%B4%A0%E7%9A%84%E4%B8%AA%E6%95%B0%EF%BC%88%E5%AD%A6%E4%B9%A0%E5%8D%95%E5%85%83%EF%BC%89.md)\n"
                                    "[第一章 小结](../../../%E7%9F%A5%E8%AF%86%E4%B8%B2%E8%81%94/%E4%BA%BA%E6%95%99A/%E7%AC%AC%E4%B8%80%E7%AB%A0%20%E9%9B%86%E5%90%88/%E5%B0%8F%E7%BB%93%EF%BC%88%E5%AD%A6%E4%B9%A0%E5%8D%95%E5%85%83%EF%BC%89.md)\n"
                                ),
                                "x": 0,
                                "y": -220,
                                "width": 700,
                                "height": 200,
                            }
                        ],
                        "edges": [],
                        "mathmap": {"contract": "knowledge-canvas/v1", "level": "二层", "source_id": "rja-1"},
                    }
                ),
                encoding="utf-8",
            )
            aud = run_audit(vault, scopes=[l2_rel, "Mathmap/知识串联/人教A/第一章 集合"])
            self.assertEqual(aud["canvases_with_issues"], 0, aud)
            self.assertEqual(aud["lesson_property_findings_count"], 0, aud)

    def test_l2_minimalist_chapter_canvas_build_and_audit_guards(self) -> None:
        from canvas_updater import build_chapter_canvas_update
        from canvas_core import VaultIndex

        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            mm = vault / "Mathmap"
            (mm / "canvas/一层").mkdir(parents=True, exist_ok=True)
            (mm / "canvas/二层/人教A").mkdir(parents=True, exist_ok=True)
            (mm / "canvas/三层/人教A").mkdir(parents=True, exist_ok=True)
            (mm / "题型/按章节分类/人教A/第二章").mkdir(parents=True, exist_ok=True)
            (mm / "题型/按章节分类/人教A/第二章/复习参考题2.md").write_text("# 复习参考题2\n", encoding="utf-8")
            l1_abs = mm / "canvas/一层/canvas-人教A.canvas"
            l1_abs.write_text(serialize_canvas({"nodes": [], "edges": [], "mathmap": {"level": "一层"}}), encoding="utf-8")
            l3_abs = mm / "canvas/三层/人教A/canvas-节.canvas"
            l3_data = {
                "nodes": [
                    {"id": "a100000000000001", "type": "text", "text": "[[Mathmap/知识点/平行判定|平行判定]]\n![[Mathmap/概念或公式/平行斜率公式|平行斜率公式]]", "x": 400, "y": 200, "width": 330, "height": 200},
                ],
                "edges": [],
                "mathmap": {"contract": "knowledge-canvas/v1", "level": "三层", "source_id": "rja-test"},
            }
            l3_abs.write_text(serialize_canvas(l3_data), encoding="utf-8")
            l2_abs = mm / "canvas/二层/人教A/canvas-第二章.canvas"

            index = VaultIndex(vault)
            data, changes = build_chapter_canvas_update(
                index,
                title="第二章",
                section_entries=[("2.1 节", l3_abs, l3_data)],
                extension_entries=[],
                canvas_abs=l2_abs,
                parent_canvas_abs=l1_abs,
                chapter_exercise_rel="题型/按章节分类/人教A/第二章/复习参考题2.md",
                chapter_themes=[{"title": "直线", "sections": ["2.1 节"], "sequential": False}],
                source_id="rja-test",
            )
            self.assertTrue(changes)
            l2_abs.write_text(serialize_canvas(data), encoding="utf-8")

            # Verify minimalist top-down invariants: zero groups, zero colors, zero embeds, arrowless hierarchy edges
            self.assertFalse(any(n.get("type") == "group" or n.get("color") for n in data["nodes"]))
            self.assertFalse(any("![[" in str(n.get("text", "")) for n in data["nodes"]))
            self.assertTrue(any("Mathmap/知识点/平行判定|" in str(n.get("text", "")) for n in data["nodes"]))
            self.assertTrue(any("复习参考题2" in str(n.get("text", "")) for n in data["nodes"]))
            self.assertTrue(data["edges"])
            self.assertTrue(all(e.get("fromSide") == "bottom" and e.get("toSide") == "top" and e.get("toEnd") == "none" for e in data["edges"]))

            # Passes canvas_audit cleanly and repeat run is strictly idempotent
            aud = run_audit(vault, scopes=["Mathmap/canvas/二层/人教A/canvas-第二章.canvas"])
            self.assertTrue(aud["gate_passed"], aud)
            _, changes2 = build_chapter_canvas_update(
                VaultIndex(vault),
                title="第二章",
                section_entries=[("2.1 节", l3_abs, l3_data)],
                extension_entries=[],
                canvas_abs=l2_abs,
                parent_canvas_abs=l1_abs,
                chapter_exercise_rel="题型/按章节分类/人教A/第二章/复习参考题2.md",
                chapter_themes=[{"title": "直线", "sections": ["2.1 节"], "sequential": False}],
                source_id="rja-test",
            )
            self.assertEqual(changes2, [])

            # Audit MUST block group/color decoration, embeds, and forbidden concept links on L2
            bad = json.loads(l2_abs.read_text(encoding="utf-8"))
            bad["nodes"].append({"id": "b100000000000001", "type": "group", "label": "分组", "color": "5", "x": -100, "y": 500, "width": 300, "height": 200})
            bad["nodes"].append({"id": "b100000000000002", "type": "text", "text": "![[Mathmap/概念或公式/平行斜率公式|平行斜率公式]]", "x": 900, "y": 500, "width": 300, "height": 120})
            l2_abs.write_text(serialize_canvas(bad), encoding="utf-8")
            bad_aud = run_audit(vault, scopes=["Mathmap/canvas/二层/人教A/canvas-第二章.canvas"])
            self.assertFalse(bad_aud["gate_passed"])
            self.assertIn("l2_non_minimal_decoration", bad_aud["issue_summary"])
            self.assertIn("l2_embed_forbidden", bad_aud["issue_summary"])
            self.assertIn("higher_layer_forbidden_atom_link", bad_aud["issue_summary"])

    def test_l4_and_l3_dx250_dy60_grid_tips_and_consolidated_portals(self) -> None:
        from canvas_updater import build_chapter_canvas_update, build_section_canvas_update
        from canvas_core import VaultIndex

        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_fixture_vault(Path(tmp))
            mm = vault / "Mathmap"
            (mm / "canvas/一层").mkdir(parents=True, exist_ok=True)
            (mm / "canvas/二层/人教A").mkdir(parents=True, exist_ok=True)
            (mm / "canvas/三层/人教A").mkdir(parents=True, exist_ok=True)
            (mm / "小提示").mkdir(parents=True, exist_ok=True)
            (mm / "习题/解析").mkdir(parents=True, exist_ok=True)
            (mm / "题型/按章节分类/人教A/第二章").mkdir(parents=True, exist_ok=True)
            (mm / "概念或公式/重点").mkdir(parents=True, exist_ok=True)
            (mm / "小提示/小提示-数轴辅助.md").write_text("---\ntitle: \"小提示-数轴辅助\"\n---\n\n可在数轴上标出区间。\n", encoding="utf-8")
            (mm / "习题/解析/A070000000001-01.md").write_text(
                "---\ntitle: \"A070000000001-01\"\n---\n\n> [!faq]- 人教A\n> 解：参见 [[Mathmap/小提示/小提示-数轴辅助|小提示-数轴辅助]]。\n",
                encoding="utf-8",
            )
            (mm / "习题/Q070000000001.md").write_text(
                "---\ntitle: \"Q070000000001\"\n---\n\n已知两直线斜率相等。\n\n![](解析/A070000000001-01.md)\n",
                encoding="utf-8",
            )
            (mm / "知识点/前置定义.md").write_text(
                "---\nid: \"K00000000000001\"\ntitle: \"前置定义\"\n---\n\n集合定义。\n",
                encoding="utf-8",
            )
            (mm / "概念或公式/重点/重点-前置定义.md").write_text(
                "---\nid: \"C00000000000001\"\ntitle: \"重点-前置定义\"\n---\n\n确定性、互异性、无序性。\n",
                encoding="utf-8",
            )
            (mm / "概念或公式/重点/重点-垂直判定.md").write_text(
                "---\nid: \"C22222222222222\"\ntitle: \"重点-垂直判定\"\n---\n\n斜率之积为 $-1$。\n",
                encoding="utf-8",
            )
            (mm / "知识点/垂直判定.md").write_text(
                "---\nid: \"K22222222222222\"\ntitle: \"垂直判定\"\n先修知识:\n  - \"[[Mathmap/知识点/平行判定|平行判定]]\"\n---\n\n两条直线垂直。\n",
                encoding="utf-8",
            )
            for kid, cid, title_c, path_c in (
                ("K00000000000001", "C00000000000001", "重点-前置定义", "Mathmap/概念或公式/重点/重点-前置定义.md"),
                ("K22222222222222", "C22222222222222", "重点-垂直判定", "Mathmap/概念或公式/重点/重点-垂直判定.md"),
            ):
                (mm / ".mathmap-linker/concept-ownership" / f"{kid}.json").write_text(
                    json.dumps(
                        {
                            "knowledge_id": kid,
                            "concepts": [{"id": cid, "title": title_c, "path": path_c}],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

            lesson_abs = mm / "知识串联/人教A/第二章/2.1 节/平行判定.md"
            l4_abs = mm / "canvas/四层/人教A/canvas-平行判定.canvas"
            l3_abs = mm / "canvas/三层/人教A/canvas-直线的判定.canvas"
            l2_abs = mm / "canvas/二层/人教A/canvas-第二章.canvas"
            l2_abs.write_text(serialize_canvas({"nodes": [], "edges": [], "mathmap": {"level": "二层"}}), encoding="utf-8")
            l1_abs = mm / "canvas/一层/canvas-人教A.canvas"
            l1_abs.write_text(serialize_canvas({"nodes": [], "edges": [], "mathmap": {"level": "一层"}}), encoding="utf-8")
            (mm / "题型/按章节分类/人教A/第二章/复习参考题2.md").write_text("# 复习参考题2\n", encoding="utf-8")

            # Add second KP inside ## 知识讲解 (before ## 本节练习) to test intra-lesson prereq + dx=250 + tip via A*
            orig_lesson = lesson_abs.read_text(encoding="utf-8")
            lesson_abs.write_text(
                orig_lesson.replace(
                    "## 本节练习",
                    "![](../../../../知识点/垂直判定.md)\n\n## 本节练习",
                ),
                encoding="utf-8",
            )
            index = VaultIndex(vault)
            l4_data, _ = build_lesson_canvas_update(index, lesson_abs, l4_abs, parent_canvas_abs=l3_abs)
            left_n = next(n for n in l4_data["nodes"] if "问题袋/思考-平行条件" in n["text"])
            kp1_n = next(n for n in l4_data["nodes"] if "Mathmap/知识点/平行判定|" in n["text"])
            kp2_n = next(n for n in l4_data["nodes"] if "Mathmap/知识点/垂直判定|" in n["text"])
            q_n = next(n for n in l4_data["nodes"] if "Q070000000001|" in n["text"])
            tip_n = next(n for n in l4_data["nodes"] if "小提示-数轴辅助|" in n["text"])

            # Verify strict dx = 250 across columns & dy = 60 vertically
            self.assertEqual(kp1_n["x"] - (left_n["x"] + left_n["width"]), 250)
            self.assertEqual(q_n["x"] - (kp1_n["x"] + kp1_n["width"]), 250)
            self.assertEqual(tip_n["x"] - (q_n["x"] + q_n["width"]), 250)
            self.assertEqual(kp2_n["y"] - (kp1_n["y"] + kp1_n["height"]), 60)
            self.assertTrue(any(e["fromNode"] == kp1_n["id"] and e["toNode"] == kp2_n["id"] for e in l4_data["edges"]))

            # L3 consolidates [课时详图] inside # title card, supports embedded foundational KP premise, dx = 250, passes audit
            l4_abs.write_text(serialize_canvas(l4_data), encoding="utf-8")
            l3_data, _ = build_section_canvas_update(
                index,
                "2.1 节",
                [lesson_abs],
                l3_abs,
                system_name="人教A",
                parent_canvas_abs=l2_abs,
                l4_canvas_map={lesson_abs: l4_abs},
                section_exercise_rel="题型/按章节分类/人教A/第二章/习题2.1.md",
                section_spec={"opening_premise": "Mathmap/知识点/前置定义.md"},
            )
            l3_abs.write_text(serialize_canvas(l3_data), encoding="utf-8")
            l3_title = next(n for n in l3_data["nodes"] if str(n["text"]).lstrip().startswith("# "))
            self.assertIn("课时详图：", l3_title["text"])
            self.assertEqual(sum(1 for n in l3_data["nodes"] if "课时详图：" in str(n["text"])), 1)
            self.assertFalse(any("Q070000000001" in str(n["text"]) or "小提示" in str(n["text"]) for n in l3_data["nodes"]))

            prem_n = next(n for n in l3_data["nodes"] if n["text"].startswith("![[Mathmap/知识点/前置定义"))
            l3_kp1 = next(n for n in l3_data["nodes"] if "Mathmap/知识点/平行判定|" in n["text"])
            l3_kp2 = next(n for n in l3_data["nodes"] if "Mathmap/知识点/垂直判定|" in n["text"])
            self.assertEqual(l3_kp1["x"] - (prem_n["x"] + prem_n["width"]), 250)
            self.assertEqual(l3_kp2["x"] - (l3_kp1["x"] + l3_kp1["width"]), 250)

            aud = run_audit(vault, scopes=["Mathmap/canvas/三层/人教A/canvas-直线的判定.canvas"])
            self.assertEqual(aud["canvases_with_issues"], 0, aud)

            # L2 chapter_spec: dx = 50 leaf gap + Row 4 bidirectional arrow + clean audit
            l2_data, _ = build_chapter_canvas_update(
                VaultIndex(vault),
                title="第二章",
                section_entries=[("2.1 节", l3_abs, l3_data)],
                extension_entries=[],
                canvas_abs=l2_abs,
                parent_canvas_abs=l1_abs,
                chapter_exercise_rel="题型/按章节分类/人教A/第二章/复习参考题2.md",
                chapter_spec={
                    "themes": [{"title": "直线", "sections": ["2.1 节"]}],
                    "sections": {
                        "2.1 节": {
                            "core_kps": ["Mathmap/知识点/前置定义.md", "Mathmap/知识点/平行判定.md"],
                            "aliases": {
                                "Mathmap/知识点/前置定义.md": "集合含义",
                                "Mathmap/知识点/平行判定.md": "平行判定",
                            },
                            "paired_cards": [
                                {
                                    "parent_kp": "Mathmap/知识点/平行判定.md",
                                    "target": "Mathmap/知识点/垂直判定.md",
                                    "alias": "垂直判定",
                                    "bidirectional": True,
                                }
                            ],
                        }
                    },
                },
            )
            l2_abs.write_text(serialize_canvas(l2_data), encoding="utf-8")
            c_a = next(n for n in l2_data["nodes"] if "前置定义|" in str(n["text"]))
            c_b = next(n for n in l2_data["nodes"] if "平行判定|" in str(n["text"]))
            c_r4 = next(n for n in l2_data["nodes"] if "垂直判定|" in str(n["text"]))
            self.assertEqual(c_b["x"] - (c_a["x"] + c_a["width"]), 50)
            self.assertEqual(c_r4["y"] - c_b["y"], 130)
            self.assertTrue(any(e["fromNode"] == c_b["id"] and e["toNode"] == c_r4["id"] and e.get("fromEnd") == "arrow" and e.get("toEnd") == "arrow" for e in l2_data["edges"]))
            aud_l2 = run_audit(vault, scopes=["Mathmap/canvas/二层/人教A/canvas-第二章.canvas"])
            self.assertEqual(aud_l2["canvases_with_issues"], 0, aud_l2)


    def test_l3_audit_skips_section_exercise_only_when_no_lesson_scope_exercise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mm = root / "Mathmap"
            for sub in (
                "知识点",
                "概念或公式/重点",
                "问题袋",
                "习题",
                "题型/按章节分类/人教A/第六章",
                "知识串联/人教A/数学探究 用向量法研究三角形的性质/用向量法研究三角形的性质",
                "知识串联/人教A/第六章/6.1 平面向量的概念",
                ".mathmap-linker/concept-ownership",
            ):
                (mm / sub).mkdir(parents=True, exist_ok=True)
            (mm / "知识点/知识点-用向量法证明勾股定理.md").write_text(
                '---\nid: "K_inq"\nkind: "knowledge"\ntitle: "用向量法证明勾股定理"\n---\n正文。\n',
                encoding="utf-8",
            )
            (mm / "知识点/知识点-向量的概念.md").write_text(
                '---\nid: "K_vec"\nkind: "knowledge"\ntitle: "向量的概念"\n---\n正文。\n',
                encoding="utf-8",
            )
            (mm / "问题袋/情境引入-向量探究引入.md").write_text(
                '---\nid: "P_inq"\nkind: "problem"\n---\n引入。\n',
                encoding="utf-8",
            )
            (mm / "习题/Q070000000001.md").write_text(
                '---\nid: "Q070000000001"\nkind: "question"\n---\n题干。\n',
                encoding="utf-8",
            )
            (mm / "题型/按章节分类/人教A/第六章/习题6.1.md").write_text(
                '---\nid: "ex61"\norganizer_role: "source-exercise-page"\n---\n![](../../../../习题/Q070000000001.md)\n',
                encoding="utf-8",
            )
            # Inquiry unit genuinely has NO section exercise -> L3 audit must pass
            (mm / "知识串联/人教A/数学探究 用向量法研究三角形的性质/用向量法研究三角形的性质/用向量法研究三角形的性质.md").write_text(
                '---\nid: "L_inq"\norganizer_role: "lesson-unit"\nsource_id: "rja-2"\nsource_organizer_key: "lesson-inquiry-1"\n'
                'knowledge_ids: ["K_inq"]\ntitle: "用向量法研究三角形的性质"\n---\n\n'
                '## 知识讲解\n\n![](../../../../问题袋/情境引入-向量探究引入.md)\n\n![](../../../../知识点/知识点-用向量法证明勾股定理.md)\n',
                encoding="utf-8",
            )
            # Regular 6.1 lesson DOES declare 相关练习组织（范围关联） -> L3 audit must still require 习题6.1 on L3
            (mm / "知识串联/人教A/第六章/6.1 平面向量的概念/向量的概念.md").write_text(
                '---\nid: "L_61"\norganizer_role: "lesson-unit"\nsource_id: "rja-2"\nsource_organizer_key: "lesson-6.1.1"\n'
                'knowledge_ids: ["K_vec"]\ntitle: "向量的概念"\n'
                '相关练习组织（范围关联）: ["[[Mathmap/题型/按章节分类/人教A/第六章/习题6.1.md]]"]\n---\n\n'
                '## 知识讲解\n\n![](../../../../问题袋/情境引入-向量探究引入.md)\n\n![](../../../../知识点/知识点-向量的概念.md)\n',
                encoding="utf-8",
            )
            res = build_full_scope_canvases(root, "人教A", apply=True, backup_dir=root / "bak")
            self.assertTrue(res["applied"])
            aud = run_audit(root)
            self.assertTrue(aud["gate_passed"], aud)

            # Remove 习题6.1 card from L3 6.1 canvas and confirm audit still catches it
            l3_61_abs = mm / "canvas/三层/人教A/canvas-平面向量的概念.canvas"
            l3_61 = json.loads(l3_61_abs.read_text(encoding="utf-8"))
            l3_61["nodes"] = [n for n in l3_61["nodes"] if "习题6.1" not in str(n.get("text", ""))]
            l3_61_abs.write_text(serialize_canvas(l3_61), encoding="utf-8")
            aud_fail = run_audit(root, scopes=["Mathmap/canvas/三层/人教A/canvas-平面向量的概念.canvas"])
            self.assertFalse(aud_fail["gate_passed"])
            self.assertIn("l3_missing_section_exercise", aud_fail["issue_summary"])

    def test_v3_style_transitive_reduction_barycenter_and_label_restraint(self) -> None:
        from canvas_updater import _clean_visual_edge_label, _topological_kp_layers, build_section_canvas_update

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mm = root / "Mathmap"
            for sub in ("知识点", "知识串联/人教A/第一章/1.1 集合", "canvas/三层/人教A", "题型/按章节分类/人教A/第一章"):
                (mm / sub).mkdir(parents=True, exist_ok=True)
            for kid, name in [("KA", "知识点-甲.md"), ("KB", "知识点-乙.md"), ("KC", "知识点-丙.md"), ("KD", "知识点-丁.md")]:
                (mm / "知识点" / name).write_text(f'---\nid: "{kid}"\nkind: "knowledge"\ntitle: "{name}"\n---\n正文。\n', encoding="utf-8")
            lesson = mm / "知识串联/人教A/第一章/1.1 集合/集合.md"
            lesson.write_text(
                '---\nid: "L1"\norganizer_role: "lesson-unit"\ntitle: "集合"\n---\n'
                '![](../../../../知识点/知识点-甲.md)\n![](../../../../知识点/知识点-乙.md)\n'
                '![](../../../../知识点/知识点-丙.md)\n![](../../../../知识点/知识点-丁.md)\n',
                encoding="utf-8",
            )
            idx = VaultIndex(root)
            kps = ["知识点/知识点-甲.md", "知识点/知识点-乙.md", "知识点/知识点-丙.md", "知识点/知识点-丁.md"]

            # 1. Transitive reduction removes redundant A->C chord when A->B->C exists
            cols, edges = _topological_kp_layers(
                idx,
                kps[:3],
                explicit_edges=[(kps[0], kps[1]), (kps[1], kps[2]), (kps[0], kps[2])],
            )
            self.assertEqual(edges, [(kps[0], kps[1]), (kps[1], kps[2])])
            self.assertEqual(len(cols), 3)

            # 2. 2-pass Barycenter ordering untangles crossed adjacent columns: A->D, B->C
            cols2, _ = _topological_kp_layers(
                idx,
                kps,
                explicit_edges=[(kps[0], kps[3]), (kps[1], kps[2])],
            )
            self.assertEqual(len(cols2), 2)
            # In col 1, D must align beside A and C beside B (same vertical order -> zero crossing!)
            pos0 = {k: i for i, k in enumerate(cols2[0])}
            pos1 = {k: i for i, k in enumerate(cols2[1])}
            self.assertEqual(pos0[kps[0]], pos1[kps[3]])
            self.assertEqual(pos0[kps[1]], pos1[kps[2]])

            # 3. Generic filler labels suppressed; concise pivotal labels + color="2" preserved
            self.assertIsNone(_clean_visual_edge_label("递进"))
            self.assertIsNone(_clean_visual_edge_label("延伸"))
            self.assertEqual(_clean_visual_edge_label("诱导公式"), "诱导公式")

            l3_abs = mm / "canvas/三层/人教A/canvas-集合.canvas"
            data, _ = build_section_canvas_update(
                idx,
                "1.1 集合",
                [lesson],
                l3_abs,
                system_name="人教A",
                section_spec={
                    "edges": [
                        {"from": kps[0], "to": kps[1], "label": "递进"},
                        {"from": kps[1], "to": kps[2], "label": "诱导公式", "color": "2"},
                        {"from": kps[0], "to": kps[2], "label": "冗余弦"},
                    ]
                },
            )
            e_labels = [e.get("label") for e in data["edges"]]
            e_colors = [e.get("color") for e in data["edges"]]
            self.assertNotIn("递进", e_labels)
            self.assertNotIn("冗余弦", e_labels)
            self.assertIn("诱导公式", e_labels)
            self.assertIn("2", e_colors)
            self.assertEqual(len(data["edges"]), 2)

    def test_canvas_audit_knowledge_graph_and_topology_rules(self) -> None:
        from canvas_audit import run_audit

        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            kg = vault / "KnowledgeGraph"
            (kg / "讲解性知识点").mkdir(parents=True)
            (kg / "问题袋").mkdir(parents=True)
            (kg / "习题").mkdir(parents=True)
            (kg / "canvas/三层/人教A").mkdir(parents=True)
            (kg / "canvas/四层/人教A").mkdir(parents=True)

            # A is prereq of both B and C (B and C are siblings)
            (kg / "讲解性知识点/知识点-A.md").write_text('---\nid: "KA"\ntitle: "A"\n---\nA\n', encoding="utf-8")
            (kg / "讲解性知识点/知识点-B.md").write_text(
                '---\nid: "KB"\ntitle: "B"\n先修知识: ["[[KnowledgeGraph/讲解性知识点/知识点-A.md]]"]\n---\nB\n',
                encoding="utf-8",
            )
            (kg / "讲解性知识点/知识点-C.md").write_text(
                '---\nid: "KC"\ntitle: "C"\n先修知识: ["[[KnowledgeGraph/讲解性知识点/知识点-A.md]]"]\n---\nC\n',
                encoding="utf-8",
            )
            (kg / "讲解性知识点/知识点-D.md").write_text('---\nid: "KD"\ntitle: "D"\n---\nD\n', encoding="utf-8")
            (kg / "问题袋/情境引入-导言.md").write_text('---\nid: "P1"\ntitle: "导言"\n---\nP\n', encoding="utf-8")
            (kg / "习题/Q070000000001.md").write_text('---\nid: "Q1"\ntitle: "Q1"\n---\nQ\n', encoding="utf-8")

            # 1. L3: backward edge C(1000)->D(400) AND sibling prereq mismatch A->B->C
            l3_path = kg / "canvas/三层/人教A/canvas-测试节.canvas"
            l3_bad = {
                "nodes": [
                    {"id": "p1", "type": "text", "text": "[[KnowledgeGraph/问题袋/情境引入-导言|导言]]", "x": -100, "y": 100, "width": 200, "height": 60},
                    {"id": "na", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-A|A]]", "x": 100, "y": 100, "width": 200, "height": 100},
                    {"id": "nb", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-B|B]]", "x": 500, "y": 100, "width": 200, "height": 100},
                    {"id": "nd", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-D|D]]", "x": 500, "y": 300, "width": 200, "height": 100},
                    {"id": "nc", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-C|C]]", "x": 1000, "y": 100, "width": 200, "height": 100},
                ],
                "edges": [
                    {"id": "ep", "fromNode": "p1", "toNode": "na", "fromSide": "right", "toSide": "left"},
                    {"id": "e1", "fromNode": "na", "toNode": "nb", "fromSide": "right", "toSide": "left"},
                    {"id": "e2", "fromNode": "nb", "toNode": "nc", "fromSide": "right", "toSide": "left"},
                    {"id": "e3", "fromNode": "nc", "toNode": "nd", "fromSide": "left", "toSide": "right"},
                ],
            }
            l3_path.write_text(json.dumps(l3_bad, ensure_ascii=False), encoding="utf-8")

            # 2. L4: KP placed in left problem col and right exercise col + backward side edge
            l4_path = kg / "canvas/四层/人教A/canvas-测试课.canvas"
            l4_bad = {
                "nodes": [
                    {"id": "p1", "type": "text", "text": "[[KnowledgeGraph/问题袋/情境引入-导言|导言]]", "x": -50, "y": 100, "width": 200, "height": 60},
                    {"id": "na", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-A|A]]", "x": 450, "y": 100, "width": 300, "height": 120},
                    {"id": "nb", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-B|B]]", "x": 450, "y": 350, "width": 300, "height": 120},
                    {"id": "nc", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-C|C]]", "x": -50, "y": 350, "width": 300, "height": 120},
                    {"id": "nd", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-D|D]]", "x": 1030, "y": 350, "width": 300, "height": 120},
                    {"id": "q1", "type": "text", "text": "[[KnowledgeGraph/习题/Q070000000001|Q1]]", "x": 1030, "y": 600, "width": 200, "height": 60},
                ],
                "edges": [
                    {"id": "ep", "fromNode": "p1", "toNode": "na", "fromSide": "right", "toSide": "left"},
                    {"id": "e1", "fromNode": "na", "toNode": "nb", "fromSide": "bottom", "toSide": "top"},
                    {"id": "e2", "fromNode": "nb", "toNode": "nc", "fromSide": "left", "toSide": "right"},
                    {"id": "e3", "fromNode": "nb", "toNode": "nd", "fromSide": "right", "toSide": "left"},
                ],
            }
            l4_path.write_text(json.dumps(l4_bad, ensure_ascii=False), encoding="utf-8")

            # 3. Master: KP inside large container group but outside leaf topic group
            m_path = kg / "canvas/miaomathmap.canvas"
            m_bad = {
                "nodes": [
                    {"id": "gc", "type": "group", "label": "学科一", "x": 0, "y": 0, "width": 4000, "height": 4000},
                    {"id": "gt", "type": "group", "label": "专题一", "x": 100, "y": 100, "width": 600, "height": 300},
                    {"id": "na", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-A|A]]", "x": 150, "y": 150, "width": 200, "height": 60},
                    {"id": "nb", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-B|B]]", "x": 150, "y": 500, "width": 200, "height": 60},
                ],
                "edges": [],
            }
            m_path.write_text(json.dumps(m_bad, ensure_ascii=False), encoding="utf-8")

            res_bad = run_audit(vault, output_dir="KnowledgeGraph")
            summary = res_bad["issue_summary"]
            self.assertIn("l3_backward_edge", summary)
            self.assertIn("l4_column_violation", summary)
            self.assertIn("master_ungrouped_kp_node", summary)
            self.assertIn("canvas_prereq_mismatch", summary)

            # Fix all 4 issues and verify they all clear
            l3_good = {
                "nodes": l3_bad["nodes"],
                "edges": [
                    {"id": "ep", "fromNode": "p1", "toNode": "na", "fromSide": "right", "toSide": "left"},
                    {"id": "e1", "fromNode": "na", "toNode": "nb", "fromSide": "right", "toSide": "left"},
                    {"id": "e2", "fromNode": "na", "toNode": "nc", "fromSide": "right", "toSide": "left"},
                    {"id": "e3", "fromNode": "nd", "toNode": "nc", "fromSide": "right", "toSide": "left"},
                ],
            }
            l3_path.write_text(json.dumps(l3_good, ensure_ascii=False), encoding="utf-8")

            l4_good = {
                "nodes": [
                    {"id": "p1", "type": "text", "text": "[[KnowledgeGraph/问题袋/情境引入-导言|导言]]", "x": -50, "y": 100, "width": 200, "height": 60},
                    {"id": "na", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-A|A]]", "x": 450, "y": 100, "width": 300, "height": 120},
                    {"id": "nb", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-B|B]]", "x": 450, "y": 300, "width": 300, "height": 120},
                    {"id": "nc", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-C|C]]", "x": 450, "y": 500, "width": 300, "height": 120},
                    {"id": "nd", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-D|D]]", "x": 450, "y": 700, "width": 300, "height": 120},
                    {"id": "q1", "type": "text", "text": "[[KnowledgeGraph/习题/Q070000000001|Q1]]", "x": 1030, "y": 600, "width": 200, "height": 60},
                ],
                "edges": [
                    {"id": "ep", "fromNode": "p1", "toNode": "na", "fromSide": "right", "toSide": "left"},
                    {"id": "e1", "fromNode": "na", "toNode": "nb", "fromSide": "bottom", "toSide": "top"},
                    {"id": "e2", "fromNode": "na", "toNode": "nc", "fromSide": "bottom", "toSide": "top"},
                    {"id": "e3", "fromNode": "nc", "toNode": "nd", "fromSide": "bottom", "toSide": "top"},
                ],
            }
            l4_path.write_text(json.dumps(l4_good, ensure_ascii=False), encoding="utf-8")

            m_good = {
                "nodes": [
                    {"id": "gc", "type": "group", "label": "学科一", "x": 0, "y": 0, "width": 4000, "height": 4000},
                    {"id": "gt", "type": "group", "label": "专题一", "x": 100, "y": 100, "width": 600, "height": 600},
                    {"id": "na", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-A|A]]", "x": 150, "y": 150, "width": 200, "height": 60},
                    {"id": "nb", "type": "text", "text": "[[KnowledgeGraph/讲解性知识点/知识点-B|B]]", "x": 150, "y": 500, "width": 200, "height": 60},
                ],
                "edges": [],
            }
            m_path.write_text(json.dumps(m_good, ensure_ascii=False), encoding="utf-8")

            res_good = run_audit(vault, output_dir="KnowledgeGraph")
            for code in ("l3_backward_edge", "l4_column_violation", "master_ungrouped_kp_node", "canvas_prereq_mismatch"):
                self.assertNotIn(code, res_good["issue_summary"], res_good)


if __name__ == "__main__":
    unittest.main()
