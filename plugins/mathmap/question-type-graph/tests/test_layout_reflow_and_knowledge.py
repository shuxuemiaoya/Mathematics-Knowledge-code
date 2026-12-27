from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from question_type_graph.audit import valid_solution_note
from question_type_graph.auxiliary import extract_auxiliary_atoms
from question_type_graph.common import lexical_signature, sha256_file
from question_type_graph.handoff import build_question_type_inventory
from question_type_graph.hierarchy import plan_hierarchy
from question_type_graph.knowledge import extract_and_materialize_knowledge
from question_type_graph.layout_reflow import (
    audit_symmetric_banner_order,
    build_section_column_streams,
    detect_column_split,
    inspect_page_symmetric_banners,
    reflow_page_blocks,
)
from question_type_graph.mineru import audit_printed_page_continuity


class TestLayoutReflowAndKnowledge(unittest.TestCase):
    def test_dual_column_reflow_eliminates_interleaving(self) -> None:
        blocks = [
            {"type": "text", "bbox": [337, 134, 642, 159], "text_level": 2, "text": "6.1 : 平面向量的概念", "page_idx": 10},
            {"type": "text", "bbox": [85, 167, 230, 186], "text_level": 2, "text": "图解课标要点", "page_idx": 10},
            {"type": "text", "bbox": [487, 384, 659, 408], "text_level": 2, "text": "必备知识解读", "page_idx": 10},
            # Left column interleaved in raw stream with right column
            {"type": "text", "bbox": [76, 427, 128, 442], "text_level": 2, "text": "知识点", "page_idx": 10},
            {"type": "text", "bbox": [160, 424, 371, 444], "text_level": 2, "text": "向量的实际背景与概念", "page_idx": 10},
            {"type": "text", "bbox": [659, 533, 896, 587], "text": "提示 ▶ 它们不是向量，因为只有大小没有方向。", "page_idx": 10},
            {"type": "text", "bbox": [68, 486, 635, 533], "text": "在数学中，把既有大小又有方向的量叫做向量，而把只有大小没有方向的量称为数量。(向量不能比较大小)", "page_idx": 10},
            {"type": "text", "bbox": [659, 475, 896, 530], "text": "问题 1: 给出下列物理量: 质量; 路程。它们是向量吗?", "page_idx": 10},
            {"type": "text", "bbox": [661, 457, 808, 473], "text_level": 2, "text": "想一想 问题质疑", "page_idx": 10},
            {"type": "text", "bbox": [77, 816, 130, 832], "text_level": 2, "text": "知识点", "page_idx": 10},
            {"type": "text", "bbox": [162, 814, 310, 833], "text_level": 2, "text": "向量的几何表示", "page_idx": 10},
            {"type": "text", "bbox": [646, 843, 907, 931], "text": "例2-1 如图6.1-3, B, C是线段AD的三等分点。", "page_idx": 10},
        ]
        res = reflow_page_blocks(blocks)
        self.assertIsNotNone(res["split_x"])
        self.assertEqual(len(res["left_blocks"]), 3)
        self.assertEqual(len(res["right_blocks"]), 4)
        self.assertEqual(res["left_blocks"][0]["text"], "知识点 向量的实际背景与概念")
        self.assertTrue(res["right_blocks"][0]["text"].startswith("想一想"))
        self.assertTrue(res["right_blocks"][1]["text"].startswith("问题 1:"))
        self.assertTrue(res["right_blocks"][2]["text"].startswith("提示 ▶"))
        self.assertTrue(res["right_blocks"][3]["text"].startswith("例2-1"))

    def test_detect_column_split_returns_none_for_single_column(self) -> None:
        single = [
            {"type": "text", "bbox": [80, 100, 900, 140], "text": "Full width A"},
            {"type": "text", "bbox": [80, 160, 880, 220], "text": "Full width B"},
        ]
        self.assertIsNone(detect_column_split(single))

    def test_knowledge_atomization_and_zero_canvas(self) -> None:
        pages = [
            {
                "page_idx": 10,
                "blocks": [
                    {"column": "full", "markdown": "## 图解课标要点\n\n1. 理解平面向量的意义。"},
                    {"column": "left", "markdown": "## 知识点 1 向量的实际背景与概念"},
                    {"column": "left", "markdown": "## 1 数量与向量"},
                    {"column": "left", "markdown": "在数学中, 把既有大小又有方向的量叫做向量, 而把只有大小没有方向的量称为数量. (向量不能比较大小)"},
                    {"column": "left", "markdown": "## 辨析比较 向量与矢量\n\n数学中的向量是从物理中的矢量抽象出来的。"},
                    {"column": "left", "markdown": "## 知识点 2 向量的几何表示"},
                    {"column": "left", "markdown": "<table><tr><td>概念</td><td>具有方向的线段叫做有向线段。（【关键点】起点一定要写在终点的前面）</td></tr></table>"},
                    {"column": "left", "markdown": "<table><tr><td>概念</td><td>以A为起点、B为终点的有向线段记作 $\\overrightarrow{AB}$ 。</td></tr></table>"},
                    {"column": "left", "markdown": "![](images/combined/part-001/sample.jpg)"},
                    {"column": "left", "markdown": "向量 $\\overrightarrow{AB}$ 的大小称为向量 $\\overrightarrow{AB}$ 的长度(或称模),记作 $|\\overrightarrow{AB}|$ 。（【易错点】向量不能比较大小，但向量的长度可以比较大小）"},
                    {"column": "left", "markdown": "## 4 两种特殊的向量 (印刷用黑体0, 书写用 $\\overrightarrow{0}$ , 注意区分)\n\n零向量:长度为0的向量,记作0. (【对比理解】注意0与0的区别及联系)\n\n单位向量:长度等于1个单位长度的向量。"},
                    {"column": "left", "markdown": "## 知识点 3 相等向量与共线向量"},
                    {"column": "left", "markdown": "## 1 平行向量\n\n方向相同或相反的非零向量叫做平行向量。"},
                    {"column": "left", "markdown": "规定:零向量与任意向量平行,即对于任意向量a,都有0//a."},
                    {"column": "left", "markdown": "提示 POINT 表示共线向量的有向线段可以在同一条直线上。"},
                    {"column": "right", "markdown": "## 想一想 问题质疑"},
                    {"column": "right", "markdown": "问题 1: 质量是向量吗?"},
                    {"column": "right", "markdown": "提示 ▶ 不是向量，只有大小没有方向。"},
                ],
            }
        ]
        streams = build_section_column_streams(pages, start_page_idx=10, end_page_idx=10)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            k_root = td_path / "graph" / "knowledge_atoms"
            manifest = extract_and_materialize_knowledge(
                [{"key": "toc-6-1", "title": "6.1 平面向量的概念", **streams}],
                book_title="2026教材帮 必修第二册",
                knowledge_root=k_root,
                manifest_output=td_path / "knowledge-manifest.json",
                question_entries=[
                    {"id": "toc-6-1:question:2-1:1", "number": "2-1", "source_note_key": "toc-6-1", "output": "Q00000001.md"},
                    {"id": "toc-6-1:question:3-5:2", "number": "3-5", "source_note_key": "toc-6-1", "output": "Q00000002.md"},
                ],
                image_anchor_root=td_path / "graph",
            )
            self.assertFalse(manifest["canvas_generated"])
            self.assertEqual(list(k_root.rglob("*.canvas")), [])
            self.assertEqual(manifest["counts"]["knowledge"], 3)
            self.assertEqual(manifest["counts"]["focus"], 3)
            self.assertGreaterEqual(manifest["counts"]["concept"], 4)
            self.assertGreaterEqual(manifest["counts"]["convention"], 3)
            self.assertGreaterEqual(manifest["counts"]["tip"], 4)
            self.assertEqual(manifest["counts"]["problem"], 1)
            self.assertEqual(len(manifest["example_bindings"]), 2)
            # Verify rebased image link inside 知识点 note
            kp2 = (k_root / "知识点" / "知识点-向量的几何表示.md").read_text(encoding="utf-8")
            self.assertIn("../../images/combined/part-001/sample.jpg", kp2)
            # Verify tip hint is inside collapsed callout
            prob1 = next((k_root / "问题袋").glob("*.md")).read_text(encoding="utf-8")
            self.assertIn("> [!tip]- 提示", prob1)

    def test_hierarchy_supports_arbitrary_depth_and_flags_parent_level_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "book.md"
            src.write_text("# 模块A\n## 第一章\n### 1.1\n#### 考点1\n1. 测试题\n", encoding="utf-8")
            staging = root / "staging"
            staging.mkdir()
            prof = staging / "profile.json"
            prof.write_text(json.dumps({
                "schema_version": 1,
                "title": "DepthTest",
                "sources": [{"role": "questions", "kind": "markdown", "path": str(src), "markdown_path": str(src), "sha256": __import__("hashlib").sha256(src.read_bytes()).hexdigest()}],
                "paths": {"staging_root": str(staging), "vault_root": str(root / "v"), "graph_root": str(root / "v" / "g")},
                "answers": {"mode": "unavailable"},
                "canvas": {"enabled": False},
            }), encoding="utf-8")

            base_content = {
                "question_patterns": [r"^(?P<number>[1-9]\d?)\.\s+"],
                "question_kind_rules": [{"kind": "exercise", "pattern": r"^(?P<number>[1-9]\d?)\.\s+", "answer_handling": "unavailable"}],
                "roles": [],
            }
            # Valid 4-level hierarchy works without hardcoding 3 levels
            adapter_ok = staging / "adapter_ok.json"
            adapter_ok.write_text(json.dumps({
                "schema_version": 1, "status": "passed", "reviewer_confirmed": True,
                "profile": str(prof),
                "content": base_content,
                "hierarchy": {
                    "source_role": "questions", "root_output": "index.md", "no_toc_authority": {"status": "passed", "reviewer_confirmed": True, "reason": "no-toc fixture"}, "region": {"start_line": 1, "end_line": 5},
                    "entries": [
                        {"key": "m1", "title": "模块A", "level": 1, "output": "m1.md", "structural_only": True, "body_anchor": {"start_line": 1, "kind": "source-heading", "anchor_pattern": r"^# 模块A", "reviewer_confirmed": True}},
                        {"key": "c1", "title": "第一章", "level": 2, "output": "c1.md", "structural_only": True, "parent": "m1", "body_anchor": {"start_line": 2, "anchor_pattern": r"^## 第一章", "reviewer_confirmed": True}},
                        {"key": "s1", "title": "1.1", "level": 3, "output": "s1.md", "structural_only": True, "parent": "c1", "body_anchor": {"start_line": 3, "anchor_pattern": r"^### 1\.1", "reviewer_confirmed": True}},
                        {"key": "k1", "title": "考点1", "level": 4, "output": "k1.md", "parent": "s1", "body_anchor": {"start_line": 4, "anchor_pattern": r"^#### 考点1", "reviewer_confirmed": True}},
                    ],
                },
            }), encoding="utf-8")
            adapter_ok_data = json.loads(adapter_ok.read_text())
            for e in adapter_ok_data["hierarchy"]["entries"]:
                e["body_anchor"]["kind"] = "source-heading"
            adapter_ok.write_text(json.dumps(adapter_ok_data), encoding="utf-8")
            hm_ok = plan_hierarchy(prof, adapter_ok)
            self.assertEqual(hm_ok["review_items"], [])
            self.assertEqual([e["parent"] for e in hm_ok["entries"]], [None, "m1", "c1", "s1"])

            # Bad declared parent with same level=1 must raise review_item
            adapter_bad = staging / "adapter_bad.json"
            adapter_bad.write_text(json.dumps({
                "schema_version": 1, "status": "passed", "reviewer_confirmed": True,
                "profile": str(prof),
                "content": base_content,
                "hierarchy": {
                    "source_role": "questions", "root_output": "index.md", "no_toc_authority": {"status": "passed", "reviewer_confirmed": True, "reason": "no-toc fixture"}, "region": {"start_line": 1, "end_line": 5},
                    "entries": [
                        {"key": "m1", "title": "模块A", "level": 1, "output": "m1.md", "structural_only": True, "body_anchor": {"start_line": 1, "kind": "source-heading", "anchor_pattern": r"^# 模块A", "reviewer_confirmed": True}},
                        {"key": "c1", "title": "第一章", "level": 1, "output": "c1.md", "parent": "m1", "body_anchor": {"start_line": 2, "kind": "source-heading", "anchor_pattern": r"^## 第一章", "reviewer_confirmed": True}},
                    ],
                },
            }), encoding="utf-8")
            hm_bad = plan_hierarchy(prof, adapter_bad)
            self.assertEqual(hm_bad["review_items"][0]["kind"], "declared-parent-level-mismatch")

    def test_printed_page_continuity_audit_detects_missing_page(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            prov_root = Path(td) / "provenance" / "combined" / "part-001"
            prov_root.mkdir(parents=True)
            blocks = [
                {"page_idx": 0, "type": "page_number", "text": "高中数学必修第二册 005", "bbox": [850, 950, 950, 980]},
                {"page_idx": 1, "type": "page_number", "text": "006", "bbox": [850, 950, 950, 980]},
                {"page_idx": 2, "type": "page_number", "text": "008", "bbox": [850, 950, 950, 980]},
            ]
            (prov_root / "sample_content_list.json").write_text(json.dumps(blocks, ensure_ascii=False), encoding="utf-8")
            rep = audit_printed_page_continuity(Path(td) / "provenance")
            self.assertEqual(rep["missing_printed_pages"], [7])
            self.assertEqual(len(rep["gaps"]), 1)

    def test_mindmap_whole_unit_and_critical_ability_cutoff(self) -> None:
        pages = [
            {
                "page_idx": 0,
                "blocks": [
                    {"column": "full", "markdown": "## 图解课标要点\n\n1. 掌握平面向量的核心概念。\n\n![](images/combined/part-001/mindmap.jpg)\n\n重点与难点：共线向量与相等向量"},
                    {"column": "full", "markdown": "## 必备知识解读"},
                    {"column": "left", "markdown": "## 知识点 1 数量与向量\n\n既有大小又有方向的量叫做向量。"},
                    {"column": "left", "markdown": "## 关键能力构建\n\n## 解题通法\n\n## 作向量的思路\n\n先确定起点和方向。"},
                ],
            }
        ]
        streams = build_section_column_streams(pages, start_page_idx=0, end_page_idx=0)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            k_root = td_path / "graph" / "knowledge_atoms"
            manifest = extract_and_materialize_knowledge(
                [{"key": "toc-6-1", "title": "6.1 平面向量的概念", **streams}],
                book_title="2026教材帮 必修第二册",
                knowledge_root=k_root,
                manifest_output=td_path / "knowledge-manifest.json",
                image_anchor_root=td_path / "graph",
            )
            self.assertEqual(manifest["counts"]["mindmap"], 1)
            self.assertEqual(manifest["counts"]["knowledge"], 1)
            kp_names = [p.name for p in (k_root / "知识点").glob("*.md")]
            self.assertFalse(any("作向量的思路" in name for name in kp_names))
            mm_files = list((k_root / "知识导图").glob("*.md"))
            self.assertEqual(len(mm_files), 1)
            self.assertIn("mindmap.jpg", mm_files[0].read_text(encoding="utf-8"))

    def test_auxiliary_atom_extraction_splits_four_categories_and_syncs_a1(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = root / "vault"
            graph = vault / "book"
            staging = root / "staging"
            q_dir = graph / "01_sec" / "典例详解"
            a_dir = q_dir / "answers"
            a_dir.mkdir(parents=True)
            staging.mkdir(parents=True, exist_ok=True)

            q_file = q_dir / "Q00001001.md"
            a_file = a_dir / "Q00001001A1.md"
            q_file.write_text(
                "\n".join([
                    "---",
                    'question_id: "q1"',
                    "---",
                    "<!-- question-source:start -->",
                    "例1-1 [教材改编 P4 T3] 已知向量 $\\vec{a}$，求 $|\\vec{a}|$。",
                    "",
                    "## 学审题√ 两头凑思维模型",
                    "<table><tr><td>给什么</td><td>已知向量坐标</td></tr></table>",
                    "<!-- question-source:end -->",
                    "",
                    "![[book/01_sec/典例详解/answers/Q00001001A1.md]]",
                    "",
                ]),
                encoding="utf-8",
            )
            a_text = "\n".join([
                "---",
                'answer_for: "Q00001001"',
                "answer_provenance: authoritative",
                "answer_source_body_sha256: dummy",
                "---",
                "",
                "> [!success]- 教材帮典例解析",
                ">",
                "> > [!success] **【答案】** A",
                ">",
                "> > [!note]- **【解析】**",
                "> > 解析 ▶ 方法 1（定义法）由模长定义可得结果为 1。 方法 2（几何法）由数形结合亦可得 1。",
                "> >",
                "> > 名师点评 本题考查向量的几何意义。",
                "> >",
                "> > 易错警示▶ 注意零向量方向任意。",
                "",
            ])
            a_file.write_text(a_text, encoding="utf-8")

            prof = staging / "profile.json"
            prof.write_text(json.dumps({
                "schema_version": 1,
                "title": "AuxTest",
                "sources": [],
                "paths": {"staging_root": str(staging), "vault_root": str(vault), "graph_root": str(graph)},
                "answers": {"mode": "separate"},
                "canvas": {"enabled": False},
            }), encoding="utf-8")
            (staging / "question-type-manifest.json").write_text(json.dumps({
                "questions": [{"id": "q1", "output": str(q_file), "answer_output": str(a_file)}]
            }), encoding="utf-8")
            (staging / "answer-application-report.json").write_text(json.dumps({
                "questions": [{
                    "question_id": "q1",
                    "answer_notes": [str(a_file)],
                    "answer_note_records": [{
                        "path": str(a_file),
                        "sha256": sha256_file(a_file),
                        "lexical_signature": lexical_signature(a_text),
                        "provenance": "authoritative",
                        "source_body_sha256": "dummy",
                    }],
                }]
            }), encoding="utf-8")

            res = extract_auxiliary_atoms(prof, overwrite=True)
            self.assertEqual(res["counts_by_category"]["解题思路"], 1)
            self.assertEqual(res["counts_by_category"]["总结方法"], 1)
            self.assertEqual(res["counts_by_category"]["反思知识点"], 2)
            self.assertEqual(res["counts_by_category"]["类似题目"], 1)

            rep = json.loads((staging / "answer-application-report.json").read_text(encoding="utf-8"))
            rec = rep["questions"][0]["answer_note_records"][0]
            ok, reason = valid_solution_note(a_file, rec, require_choice_answer=True, expected_choice_answer="A")
            self.assertTrue(ok, msg=f"A1 contract failed after auxiliary extraction: {reason}")

    def test_midpage_zone_transition_reflows_each_band_independently(self) -> None:
        blocks = [
            # Top half: 65/35 asymmetrical split
            {"type": "text", "bbox": [69, 50, 638, 94], "text": "当 a 与 b 反向共线时"},
            {"type": "text", "bbox": [70, 99, 634, 141], "text": "对于任意向量 a, b 均成立"},
            {"type": "text", "bbox": [655, 62, 913, 100], "text": "解析 ▶ 当 a = -b 时也成立"},
            {"type": "text", "bbox": [655, 259, 721, 273], "text": "答案 ▶ A"},
            # Mid-page zone divider
            {"type": "text", "bbox": [491, 323, 663, 345], "text_level": 2, "text": "关键能力构建"},
            # Bottom half: 50/50 symmetrical split
            {"type": "text", "bbox": [75, 367, 342, 387], "text_level": 2, "text": "题型 1 向量的加减运算"},
            {"type": "text", "bbox": [72, 398, 350, 419], "text": "例9 化简向量式"},
            {"type": "text", "bbox": [505, 430, 917, 473], "text": "例10 填空"},
            {"type": "text", "bbox": [509, 927, 775, 947], "text": "答案▶(1) -DA"},
        ]
        res = reflow_page_blocks(blocks)
        left_texts = " ".join(b.get("text", "") for b in res["left_blocks"])
        right_texts = " ".join(b.get("text", "") for b in res["right_blocks"])
        self.assertNotIn("解析 ▶", left_texts)
        self.assertNotIn("例10", left_texts)
        self.assertIn("当 a 与 b 反向共线时", left_texts)
        self.assertIn("例9", left_texts)
        self.assertIn("解析 ▶", right_texts)
        self.assertIn("例10", right_texts)

    def test_symmetric_skyline_banners_reflow_band_first_without_false_subitem_cuts(self) -> None:
        """Real geometry from 《2026高中知识清单数学》 1.1 p.004 (拓展1/2/3)."""
        blocks = [
            # Band 1 (拓展1): Left + Right above banner 2
            {"type": "text", "bbox": [79, 66, 490, 109], "text": "例 1 已知集合 A={0,1,2}", "page_idx": 27},
            {"type": "text", "bbox": [77, 114, 493, 158], "text": "解析 ①当 x=0 时", "page_idx": 27},
            {"type": "text", "bbox": [120, 163, 493, 181], "text": "②当 x=1 时, 此时 x-y 的值", "page_idx": 27},
            # Banner 2 (skyline-clear full-width graphic bar, text bbox only in left col)
            {"type": "text", "bbox": [84, 189, 317, 208], "text_level": 2, "text": "2 元素与集合的关系", "page_idx": 27},
            # Band 2 (拓展2): Left subitems 1. and 2. MUST NOT trigger horizontal splits
            {"type": "text", "bbox": [79, 216, 307, 234], "text_level": 2, "text": "1. 判断元素与集合的关系", "page_idx": 27},
            {"type": "text", "bbox": [77, 241, 493, 380], "text": "元素与集合之间只有属于和不属于", "page_idx": 27},
            {"type": "text", "bbox": [77, 387, 492, 477], "text": "例2（多选题）已知 A={y|y=x^2+1}", "page_idx": 27},
            {"type": "text", "bbox": [75, 676, 369, 693], "text_level": 2, "text": "2. 已知元素与集合的关系求参数", "page_idx": 27},
            {"type": "text", "bbox": [75, 700, 492, 792], "text": "当 a∈A 时，若集合 A 是用列举法表示的，则 a 一定等于集合 A 中的某个元", "page_idx": 27},
            # Banner 3 (skyline-clear full-width graphic bar)
            {"type": "text", "bbox": [82, 799, 333, 818], "text_level": 2, "text": "3 已知集合相等求参数", "page_idx": 27},
            # Band 3 (拓展3): Left intro
            {"type": "text", "bbox": [74, 827, 490, 918], "text": "从集合相等的定义入手，寻找元素之间的关系。", "page_idx": 27},
            # Right column emitted AFTER all left column by MinerU
            {"type": "text", "bbox": [516, 42, 661, 60], "text": "分别为1,0,-1;", "page_idx": 27},
            {"type": "text", "bbox": [556, 164, 751, 182], "text": "答案 {-2,-1,0,1,2}", "page_idx": 27},
            {"type": "text", "bbox": [512, 218, 925, 308], "text": "素. 反之，当 a∉A 时，结论恰恰相反。", "page_idx": 27},
            {"type": "text", "bbox": [514, 315, 924, 405], "text": "例3（1）已知集合 A={12,a^2+4a,a-2}", "page_idx": 27},
            {"type": "text", "bbox": [554, 769, 796, 787], "text": "答案 (1) D (2) {a|a>=2}", "page_idx": 27},
            {"type": "text", "bbox": [514, 831, 922, 892], "text": "例 4 若 {1,a,b/a}={0,a^2,a+b}", "page_idx": 27},
        ]
        res = reflow_page_blocks(blocks)
        texts = [b["text"] for b in res["ordered_blocks"]]
        # Band 1 right column MUST finish before banner 2
        self.assertLess(texts.index("答案 {-2,-1,0,1,2}"), texts.index("2 元素与集合的关系"))
        # Band 2 left subitem 2. MUST precede Band 2 right continuation '素. 反之' (proving 2. did NOT split!)
        self.assertLess(texts.index("2. 已知元素与集合的关系求参数"), texts.index("素. 反之，当 a∉A 时，结论恰恰相反。"))
        self.assertLess(texts.index("例2（多选题）已知 A={y|y=x^2+1}"), texts.index("例3（1）已知集合 A={12,a^2+4a,a-2}"))
        # Band 2 right column MUST finish before banner 3
        self.assertLess(texts.index("答案 (1) D (2) {a|a>=2}"), texts.index("3 已知集合相等求参数"))
        # Band 3 intro MUST precede 例 4
        self.assertLess(texts.index("3 已知集合相等求参数"), texts.index("从集合相等的定义入手，寻找元素之间的关系。"))
        self.assertLess(texts.index("从集合相等的定义入手，寻找元素之间的关系。"), texts.index("例 4 若 {1,a,b/a}={0,a^2,a+b}"))

    def test_symmetric_merged_banner_and_hybrid_zone_transition(self) -> None:
        """Merged banner+first-line bbox and hybrid 70/30 -> 50/50 transition page."""
        # Hybrid page: top 70/30 必备知识 清单 -> mid-page 关键能力 拓展 -> bottom 50/50 with merged banner
        blocks = [
            {"type": "text", "bbox": [75, 50, 645, 95], "text": "1. 定义: 一般地，不含任何元素的集合叫做空集", "page_idx": 29},
            {"type": "text", "bbox": [75, 105, 645, 145], "text": "2. 规定: 空集是任何集合的子集", "page_idx": 29},
            {"type": "text", "bbox": [670, 60, 915, 110], "text": "深度剖析 空集不含任何元素", "page_idx": 29},
            {"type": "text", "bbox": [400, 210, 600, 232], "text_level": 1, "text": "关键能力 拓展", "page_idx": 29},
            # Top symmetric sub-band
            {"type": "text", "bbox": [74, 250, 486, 330], "text": "例 16 已知函数 f(x) 是 R 上的增函数", "page_idx": 29},
            {"type": "text", "bbox": [72, 340, 486, 405], "text": "3. 利用单调性求参数", "text_level": 2, "page_idx": 29},
            {"type": "text", "bbox": [508, 250, 910, 395], "text": "温馨提示 若函数在区间 [a,b] 上单调", "page_idx": 29},
            # Merged tall banner (banner y=420..440 merged with first body line y=445..468)
            {"type": "text", "bbox": [72, 420, 475, 468], "text_level": 2, "text": "5 判断函数的奇偶性 判断奇偶性的步骤", "page_idx": 29},
            {"type": "text", "bbox": [74, 480, 487, 540], "text": "设 f(x), g(x) 定义域为 D1, D2: 奇+奇=奇, 奇×", "page_idx": 29},
            {"type": "text", "bbox": [508, 450, 910, 490], "text": "奇=偶,偶+偶=偶,偶×偶=偶,奇×偶=奇.", "page_idx": 29},
        ]
        res = reflow_page_blocks(blocks)
        texts = [b["text"] for b in res["ordered_blocks"]]
        self.assertLess(texts.index("深度剖析 空集不含任何元素"), texts.index("关键能力 拓展"))
        self.assertLess(texts.index("温馨提示 若函数在区间 [a,b] 上单调"), texts.index("5 判断函数的奇偶性 判断奇偶性的步骤"))
        self.assertLess(texts.index("5 判断函数的奇偶性 判断奇偶性的步骤"), texts.index("奇=偶,偶+偶=偶,偶×偶=偶,奇×偶=奇."))
        info = inspect_page_symmetric_banners(blocks)
        self.assertEqual(info["banners_with_above_right"], 1)

    def test_audit_symmetric_banner_order_detects_scrambled_and_passes_reflowed(self) -> None:
        blocks = [
            {"type": "text", "bbox": [79, 66, 490, 109], "text": "例 1 已知集合 A={0,1,2}，求集合 B", "page_idx": 0},
            {"type": "text", "bbox": [77, 114, 493, 158], "text": "解析 当 x=0 时 y 可取 0,1,2", "page_idx": 0},
            {"type": "text", "bbox": [84, 189, 317, 208], "text_level": 2, "text": "2 元素与集合的关系", "page_idx": 0},
            {"type": "text", "bbox": [77, 241, 493, 380], "text": "元素与集合之间只有属于和不属于两种关系", "page_idx": 0},
            {"type": "text", "bbox": [514, 67, 925, 109], "text": "由集合中元素的互异性得集合 B={-2,-1,0,1,2}.", "page_idx": 0},
            {"type": "text", "bbox": [512, 218, 925, 308], "text": "例3 已知集合 A={12,a^2+4a,a-2}", "page_idx": 0},
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "prov" / "part-001"
            pdir.mkdir(parents=True)
            (pdir / "001-content_list.json").write_text(json.dumps(blocks, ensure_ascii=False), encoding="utf-8")

            scrambled_md = root / "scrambled.md"
            scrambled_md.write_text(
                "\n".join([
                    "<!-- source-part:1 pages:1-1 -->",
                    "例 1 已知集合 A={0,1,2}，求集合 B",
                    "解析 当 x=0 时 y 可取 0,1,2",
                    "## 2 元素与集合的关系",
                    "元素与集合之间只有属于和不属于两种关系",
                    "由集合中元素的互异性得集合 B={-2,-1,0,1,2}.",
                    "例3 已知集合 A={12,a^2+4a,a-2}",
                ]),
                encoding="utf-8",
            )
            bad = audit_symmetric_banner_order(root / "prov", scrambled_md)
            self.assertEqual(bad["scrambled_count"], 1)
            self.assertIn("2 元素与集合的关系", bad["scrambled_banners"][0]["banner"])

            clean_md = root / "clean.md"
            clean_md.write_text(
                "\n".join([
                    "<!-- source-part:1 pages:1-1 -->",
                    "例 1 已知集合 A={0,1,2}，求集合 B",
                    "解析 当 x=0 时 y 可取 0,1,2",
                    "由集合中元素的互异性得集合 B={-2,-1,0,1,2}.",
                    "## 2 元素与集合的关系",
                    "元素与集合之间只有属于和不属于两种关系",
                    "例3 已知集合 A={12,a^2+4a,a-2}",
                ]),
                encoding="utf-8",
            )
            ok = audit_symmetric_banner_order(root / "prov", clean_md)
            self.assertEqual(ok["scrambled_count"], 0)

    def test_question_type_inventory_merges_question_type_manifest_fields(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = root / "vault"
            graph = vault / "book"
            staging = root / "staging"
            staging.mkdir(parents=True)
            sec_note = graph / "01_sec" / "sec.md"
            q_note = graph / "01_sec" / "Q00000001.md"
            sec_note.parent.mkdir(parents=True)
            sec_note.write_text("# Sec\n", encoding="utf-8")
            q_note.write_text("# Q\n", encoding="utf-8")
            prof = staging / "question-type-profile.json"
            prof.write_text(json.dumps({
                "schema_version": 1, "title": "InvTest",
                "paths": {"staging_root": str(staging), "vault_root": str(vault), "graph_root": str(graph)},
            }), encoding="utf-8")
            hm = staging / "hierarchy-manifest.json"
            hm.write_text(json.dumps({
                "notes": [{"key": "sec-1", "title": "题型 1 示例", "path": str(sec_note), "question_type": "题型 1 示例"}]
            }), encoding="utf-8")
            (staging / "question-type-manifest.json").write_text(json.dumps({
                "questions": [{"id": "q1", "source_note_key": "sec-1", "question_type": "题型 1 示例", "output": str(q_note)}]
            }), encoding="utf-8")
            app_rep = staging / "content-application-report.json"
            app_rep.write_text(json.dumps({"questions": [{"question_id": "q1", "path": str(q_note)}]}), encoding="utf-8")
            summary, md = build_question_type_inventory(prof, hm, app_rep)
            self.assertEqual(summary["leaf_organizer_count"], 1)
            self.assertEqual(summary["question_count"], 1)
            self.assertIn("题型 1 示例", md)


if __name__ == "__main__":
    unittest.main()
