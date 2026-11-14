"""Tests for generalized textbook recognition and TOC-to-draft generation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import build_draft_from_toc
import materialize_book
import semantic_atomization


class TextbookGeneralizationsTest(unittest.TestCase):
    def test_activity_exercise_and_definition_cues_cover_general_editions(self) -> None:
        self.assertIsNotNone(semantic_atomization.ACTIVITY_MARKER_RE.match("## 回顾·反思"))
        self.assertIsNotNone(semantic_atomization.ACTIVITY_HEADING_RE.match("## 回顾·反思"))
        self.assertIsNotNone(semantic_atomization.ACTIVITY_MARKER_RE.match("## 阅读·欣赏"))
        self.assertIsNotNone(materialize_book.ACTIVITY_TITLE_RE.match("回顾·反思"))
        self.assertIsNotNone(materialize_book.ACTIVITY_TITLE_RE.match("阅读·思考"))
        self.assertIsNotNone(semantic_atomization.EXERCISE_HEADING_RE.match("## 随堂练习"))
        self.assertIsNotNone(semantic_atomization.EXERCISE_RE.match("※8. 计算下列各式的值："))
        top_match = semantic_atomization.TOP_LEVEL_EXERCISE_NUM_RE.match("※8. 计算下列各式的值：")
        self.assertIsNotNone(top_match)
        assert top_match is not None
        self.assertEqual(top_match.group(1), "8")
        self.assertIsNotNone(
            semantic_atomization.FORMAL_DEFINITION_OR_THEOREM_RE.search(
                "我们把这样的图形叫作轴对称图形。"
            )
        )
        self.assertIsNotNone(
            semantic_atomization.FORMAL_DEFINITION_OR_THEOREM_RE.search(
                "同底数幂的乘法有如下性质："
            )
        )
        self.assertIsNotNone(semantic_atomization.EXAMPLE_RE.match("例 计算:"))
        self.assertIsNone(semantic_atomization.EXAMPLE_RE.match("例如，在计算面积时"))
        self.assertIsNone(
            semantic_atomization.FORMAL_DEFINITION_OR_THEOREM_RE.search(
                "这个图形是轴对称图形，直线 l 是它的对称轴。"
            )
        )
        self.assertIsNotNone(
            semantic_atomization.SECTION_SCOPE_QUESTION_RE.search(
                "前面我们用频率估计了概率，对于等可能事件，能否直接计算出概率？"
            )
        )
        self.assertIsNotNone(
            semantic_atomization.REFLECTION_LANGUAGE_RE.search(
                "你还可以通过查阅资料了解更多相关知识。"
            )
        )
        self.assertIsNotNone(
            semantic_atomization.REFLECTION_LANGUAGE_RE.search(
                "在方格纸上画出图形，并与同伴讨论各自画图的正确性。"
            )
        )
        self.assertIsNotNone(
            semantic_atomization.INTRODUCTION_LANGUAGE_RE.search(
                "运用这些基本事实和已知定理，我们还可以证明有关几何图形的一些结论。"
            )
        )

    def test_build_draft_from_toc_normalizes_split_headings_and_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_md = root / "book.raw.md"
            raw_md.write_text(
                "\n".join([
                    "封面版权信息",
                    "致同学：数学很有趣。",
                    "# 目录",
                    "第一章 整式的乘除……1",
                    "## 第一章",
                    "## 整式的乘除",
                    "章节导语正文。",
                    "## 幂的乘除",
                    "探索幂的运算。",
                    "## #",
                    "## 例1 计算下列各式：",
                    "解：略。",
                    "## 随堂练习",
                    "1. 计算 $a^2 \\cdot a^3$。",
                    "## 习题 1.1",
                    "※1. 拓展题。",
                    "后记信息",
                ]) + "\n",
                encoding="utf-8",
            )
            profile_path = root / "book-profile.json"
            profile_path.write_text(
                json.dumps({
                    "schema_version": 1,
                    "book": {"title": "七年级下册数学"},
                    "source": {"sha256": "deadbeef"},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            toc_plan_path = root / "toc-plan.json"
            toc_plan_path.write_text(
                json.dumps({
                    "schema_version": 1,
                    "drop_lines": [10],
                    "excluded_ranges": [
                        {"start": 1, "end": 1, "reason": "封面"},
                        {"start": 3, "end": 4, "reason": "目录"},
                        {"start": 17, "end": 17, "reason": "后记"},
                    ],
                    "front_matter_runs": [
                        {"title": "致同学", "category": "scenario", "start_line": 2, "end_line": 2},
                    ],
                    "entries": [
                        {
                            "key": "toc-001",
                            "title": "第一章 整式的乘除",
                            "level": 1,
                            "category": "knowledge",
                            "match": {"start_line": 5, "end_line": 6},
                        },
                        {
                            "key": "toc-002",
                            "title": "1.1 幂的乘除",
                            "level": 2,
                            "category": "knowledge",
                            "match": {"start_line": 8, "end_line": 8},
                        },
                        {
                            "key": "toc-003",
                            "title": "习题 1.1",
                            "level": 3,
                            "category": "exercise",
                            "match": {"start_line": 15, "end_line": 15},
                        },
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            out_md = root / "book.toc-formatted.md"
            out_report = root / "toc-format-report.json"
            out_draft = root / "draft-book-graph.json"
            report, draft = build_draft_from_toc.build_from_toc(
                profile_path, raw_md, toc_plan_path, out_md, out_report, out_draft, overwrite=True
            )

            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["composite_toc_headings"], 1)
            self.assertEqual(report["dropped_noise_lines"], 1)
            self.assertEqual(report["demoted_non_toc_headings"], 3)

            fmt_lines = out_md.read_text(encoding="utf-8").splitlines()
            self.assertIn("# 第一章 整式的乘除", fmt_lines)
            self.assertIn("## 1.1 幂的乘除", fmt_lines)
            self.assertIn("#### 例1 计算下列各式：", fmt_lines)
            self.assertIn("#### 随堂练习", fmt_lines)
            self.assertIn("### 习题 1.1", fmt_lines)
            self.assertNotIn("## #", fmt_lines)

            nodes = {node["key"]: node for node in draft["nodes"]}
            self.assertIn("node-toc-001", nodes)
            self.assertIn("node-toc-002", nodes)
            self.assertIn("node-toc-003", nodes)
            self.assertEqual(nodes["node-toc-003"]["parent_key"], "node-toc-002")
            self.assertEqual(nodes["node-toc-003"]["organizer_level"], 4)

    def test_build_from_toc_layout_repairs_split_and_relocate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile_path = root / "book-profile.json"
            profile_path.write_text(
                json.dumps({"book": {"title": "测试数学"}, "source": {"sha256": "abc123"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            raw_md = root / "book.raw.md"
            raw_md.write_text(
                "\n".join([
                    "# 第一章 练习",
                    "",
                    "## 习题 1.1",
                    "1. 如图，求角度。",
                    "2. 请举一个例子。※3. 分析右图情境。",
                    "![](images/q1.jpg)",
                    "(第1题)",
                    "![](images/q3.jpg)",
                    "(第3题)",
                ]) + "\n",
                encoding="utf-8",
            )
            toc_plan_path = root / "toc-plan.json"
            toc_plan_path.write_text(
                json.dumps({
                    "schema_version": 1,
                    "line_splits": [
                        {"line": 5, "before_substring": "※3."}
                    ],
                    "relocate_ranges": [
                        {"start_line": 6, "end_line": 7, "after_line": 4},
                        {"start_line": 8, "end_line": 9, "after_line": 5},
                    ],
                    "entries": [
                        {"key": "toc-001", "title": "第一章 练习", "level": 1, "category": "knowledge", "match": {"start_line": 1, "end_line": 1}},
                        {"key": "toc-002", "title": "习题 1.1", "level": 2, "category": "exercise", "match": {"start_line": 3, "end_line": 3}},
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            report, _ = build_draft_from_toc.build_from_toc(
                profile_path,
                raw_md,
                toc_plan_path,
                root / "book.toc-formatted.md",
                root / "toc-format-report.json",
                root / "draft-book-graph.json",
                overwrite=True,
            )
            self.assertEqual(report["line_splits_applied"], 1)
            self.assertEqual(report["relocated_ranges_applied"], 2)
            out_lines = [line for line in (root / "book.toc-formatted.md").read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(
                out_lines,
                [
                    "# 第一章 练习",
                    "## 习题 1.1",
                    "1. 如图，求角度。",
                    "![](images/q1.jpg)",
                    "(第1题)",
                    "2. 请举一个例子。",
                    "※3. 分析右图情境。",
                    "![](images/q3.jpg)",
                    "(第3题)",
                ],
            )

    def test_topic_leaf_organizer_formula_folder_and_verbatim_knowledge(self) -> None:
        nodes = {
            "root": {"key": "root", "layer": "organizer", "parent_key": None, "filename": "组织层/书.md", "children": ["sec"]},
            "sec": {"key": "sec", "layer": "organizer", "parent_key": "root", "filename": "组织层/第一章/1 幂的乘除/1 幂的乘除.md", "children": ["topic", "ex", "k1"]},
            "topic": {"key": "topic", "layer": "organizer", "parent_key": "sec", "filename": "组织层/第一章/1 幂的乘除/topic-e10768c1/1.1.1 同底数幂的乘法.md", "children": ["k1"]},
            "ex": {"key": "ex", "layer": "organizer", "parent_key": "sec", "filename": "组织层/第一章/1 幂的乘除/01 习题 1.1/习题 1.1.md", "children": ["k1"]},
            "k1": {"key": "k1", "layer": "atom", "parent_key": "topic", "category": "knowledge", "coverage_role": "primary", "filename": "原子层/知识点/同底数幂的乘法法则--000001.md", "source_range": [1, 3]},
        }
        materialize_book.flatten_leaf_organizer_filenames(nodes, "root")
        self.assertEqual(nodes["topic"]["filename"], "组织层/第一章/1 幂的乘除/1.1.1 同底数幂的乘法.md")
        self.assertEqual(nodes["ex"]["filename"], "组织层/第一章/1 幂的乘除/01 习题 1.1.md")

        source_lines = ["一般地，同底数幂相乘叫作同底数幂的乘法法则。", "$a^m \\cdot a^n = a^{m+n}$。", "同底数幂相乘，底数不变，指数相加。"]
        relation_final = {
            "concepts": [{
                "key": "c1",
                "preferred_label": "同底数幂的乘法法则",
                "kind": "law",
                "aliases": [],
                "definition": "同底数幂相乘法则",
                "evidence": [{"atom_key": "k1", "source_range": [1, 1]}],
            }],
            "formulas": [{
                "key": "f1",
                "title": "同底数幂的乘法法则",
                "expression": "$a^m \\cdot a^n = a^{m+n}$",
                "derived_from_key": "k1",
                "source_range": [2, 3],
            }],
            "atom_roles": [],
        }
        all_nodes, _, _, _ = materialize_book.add_derived_nodes([nodes["root"], nodes["sec"], nodes["topic"], nodes["k1"]], relation_final, source_lines)
        derived_files = sorted(n["filename"] for n in all_nodes if n.get("coverage_role") == "derived")
        self.assertEqual(len(derived_files), 2)
        self.assertTrue(all(path.startswith("原子层/概念/同底数幂的乘法法则--") and path.endswith(".md") for path in derived_files))

        concept_nodes = [n for n in all_nodes if n.get("category") == "concept"]
        verbatim = materialize_book.render_knowledge_source(source_lines, [1, 3], concept_nodes)
        self.assertNotIn("[[", verbatim)
        self.assertIn("一般地，同底数幂相乘叫作同底数幂的乘法法则。", verbatim)


if __name__ == "__main__":
    unittest.main()
