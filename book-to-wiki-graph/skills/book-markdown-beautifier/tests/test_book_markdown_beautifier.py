from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import apply_reviewed_content_repairs
import beautify_book_markdown


class BookMarkdownBeautifierTests(unittest.TestCase):
    def test_callout_recognition_boundary_closure_and_deduplication(self) -> None:
        raw = (
            "---\n"
            'title: "集合的概念"\n'
            'atom_type: "knowledge"\n'
            "---\n\n"
            "#### 观察·思考\n\n"
            "观察·思考\n"
            "看下面的例子：\n"
            "（1）1~10 之间的所有偶数；\n"
            "（2）立德中学今年入学的全体高一学生。\n\n"
            "一般地，我们把研究对象统称为元素，把一些元素组成的总体叫做[[集合]]。\n"
        )
        after, changes = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge"
        )
        self.assertEqual(changes["converted_headings"], 1)
        self.assertIn("> [!question] 观察·思考", after)
        # Duplicate label removed
        self.assertNotIn("> 观察·思考\n", after)
        # Closed before formal definition "一般地...叫做[[集合]]" and preserves single definition wikilink
        self.assertIn("\n\n一般地，我们把研究对象统称为元素", after)
        self.assertEqual(after.count("[[集合]]"), 1)
        checks, issues = beautify_book_markdown.check_note_invariants(raw, after)
        self.assertTrue(all(checks.values()), f"Invariant failed: {checks}, {issues}")

    def test_three_selectable_themes_on_worked_example(self) -> None:
        raw = (
            "例 1 用列举法表示下列集合：\n"
            "(1) 小于 10 的所有自然数组成的集合； (2) 方程 $x^2 = x$ 的所有实数根组成的集合。\n"
            "分析：先明确集合中的元素，再写成列举法。\n"
            "解：(1) 设小于 10 的所有自然数组成的集合为 $A$，\n\n\n"
            "那么 $A = \\{0, 1, 2, 3, 4, 5, 6, 7, 8, 9\\}$。\n\n"
            "(2) 设方程 $x^2 = x$ 的所有实数根组成的集合为 $B$，那么 $B = \\{0, 1\\}$。\n"
        )
        # Theme 1: minimal-clean (No Callouts, bold lead-in labels)
        clean_out, clean_changes = beautify_book_markdown.beautify_markdown_text(
            raw, category="worked-example", node_title="例 1", theme="minimal-clean"
        )
        self.assertEqual(clean_changes["converted_examples"], 1)
        self.assertEqual(clean_changes["split_subparts"], 1)
        self.assertNotIn("> [!", clean_out)
        self.assertIn("**例 1** 用列举法表示下列集合：", clean_out)
        self.assertIn("**分析：** 先明确集合中的元素，再写成列举法。", clean_out)
        self.assertIn("**解：** (1) 设小于 10 的所有自然数组成的集合为 $A$，", clean_out)
        checks, issues = beautify_book_markdown.check_note_invariants(raw, clean_out)
        self.assertTrue(all(checks.values()), f"minimal-clean invariant failed: {checks}, {issues}")
        # Verify idempotency on second run
        clean_second, _ = beautify_book_markdown.beautify_markdown_text(
            clean_out, category="worked-example", node_title="例 1", theme="minimal-clean"
        )
        self.assertEqual(clean_out, clean_second)

        # Theme 2: minimal-callout (Default: Question Type Graph plain stem + 4-part > [!success]- Callout)
        min_callout_out, _ = beautify_book_markdown.beautify_markdown_text(
            raw, category="worked-example", node_title="例 1", theme="minimal-callout"
        )
        self.assertIn("例 1 用列举法表示下列集合：", min_callout_out)
        self.assertNotIn("> [!example]", min_callout_out)
        self.assertIn("> [!success]- 例题解析", min_callout_out)
        self.assertIn("> > [!success] **【答案】** 详见解析", min_callout_out)
        self.assertIn("> > [!note]- **【分析】**\n> > 先明确集合中的元素，再写成列举法。", min_callout_out)
        self.assertIn(
            "> > [!note]- **【解析】**\n"
            "> > 解：(1) 设小于 10 的所有自然数组成的集合为 $A$，\n"
            "> > 那么 $A = \\{0, 1, 2, 3, 4, 5, 6, 7, 8, 9\\}$。\n"
            "> >\n"
            "> > (2) 设方程 $x^2 = x$ 的所有实数根组成的集合为 $B$，那么 $B = \\{0, 1\\}$。",
            min_callout_out,
        )
        checks, issues = beautify_book_markdown.check_note_invariants(raw, min_callout_out)
        self.assertTrue(all(checks.values()), f"minimal-callout invariant failed: {checks}, {issues}")
        # Verify idempotency on second run
        min_callout_second, _ = beautify_book_markdown.beautify_markdown_text(
            min_callout_out, category="worked-example", node_title="例 1", theme="minimal-callout"
        )
        self.assertEqual(min_callout_out, min_callout_second)

        # Theme 3: rich-callout (Also uses Question Type Graph 4-part > [!success]- Callout on examples/exercises)
        rich_out, _ = beautify_book_markdown.beautify_markdown_text(
            raw, category="worked-example", node_title="例 1", theme="rich-callout"
        )
        self.assertEqual(rich_out, min_callout_out)
        checks, issues = beautify_book_markdown.check_note_invariants(raw, rich_out)
        self.assertTrue(all(checks.values()), f"rich-callout invariant failed: {checks}, {issues}")

    def test_question_type_graph_exercise_callout_alignment(self) -> None:
        raw = (
            "1. 写出集合 $\\{a, b, c\\}$ 的所有子集.\n\n"
            "【答案】$\\varnothing, \\{a\\}, \\{b\\}, \\{c\\}, \\{a, b\\}, \\{a, c\\}, \\{b, c\\}, \\{a, b, c\\}$\n"
            "【分析】按子集中元素的个数由少到多分类列举，做到不重不漏.\n"
            "【解析】含 $0$ 个元素的子集：$\\varnothing$；含 $1$ 个元素的子集：$\\{a\\}, \\{b\\}, \\{c\\}$；"
            "含 $2$ 个元素的子集：$\\{a, b\\}, \\{a, c\\}, \\{b, c\\}$；含 $3$ 个元素的子集：$\\{a, b, c\\}$.\n"
            "【总结】含 $n$ 个元素的集合共有 $2^n$ 个子集.\n"
        )
        out, _ = beautify_book_markdown.beautify_markdown_text(
            raw, category="exercise", theme="minimal-callout"
        )
        self.assertTrue(out.startswith("1. 写出集合 $\\{a, b, c\\}$ 的所有子集.\n\n> [!success]- 答案与解析"))
        self.assertIn(
            "> > [!success] **【答案】** $\\varnothing, \\{a\\}, \\{b\\}, \\{c\\}, \\{a, b\\}, \\{a, c\\}, \\{b, c\\}, \\{a, b, c\\}$",
            out,
        )
        self.assertIn(
            "> > [!note]- **【分析】**\n> > 按子集中元素的个数由少到多分类列举，做到不重不漏.",
            out,
        )
        self.assertIn(
            "> > [!note]- **【解析】**\n> > 含 $0$ 个元素的子集：$\\varnothing$；",
            out,
        )
        self.assertIn(
            "> > [!tip]- **【总结】**\n> > 含 $n$ 个元素的集合共有 $2^n$ 个子集.",
            out,
        )
        checks, issues = beautify_book_markdown.check_note_invariants(raw, out)
        self.assertTrue(all(checks.values()), f"Exercise QTG callout invariant failed: {checks}, {issues}")
        # Verify idempotency
        second, _ = beautify_book_markdown.beautify_markdown_text(
            out, category="exercise", theme="minimal-callout"
        )
        self.assertEqual(out, second)

    def test_paired_conclusion_across_three_themes(self) -> None:
        raw = (
            "思考·交流\n"
            "1. 请你仿照上面的方法说明 $(-2) \\times (-5) = 10$。\n"
            "2. 再写一些算式进行计算。你能发现什么规律？\n"
            "有理数乘法法则\n"
            "两数相乘，同号得正，异号得负，并把绝对值相乘。\n"
            "任何数与 $0$ 相乘，积仍为 $0$。\n"
        )
        clean_out, _ = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge", theme="minimal-clean"
        )
        self.assertNotIn("> [!", clean_out)
        self.assertIn("**思考·交流**", clean_out)
        self.assertIn("**有理数乘法法则**", clean_out)

        min_callout_out, _ = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge", theme="minimal-callout"
        )
        self.assertIn("> [!question] 思考·交流", min_callout_out)
        self.assertIn("> **有理数乘法法则**", min_callout_out)
        self.assertNotIn("> > [!", min_callout_out)

        rich_out, _ = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge", theme="rich-callout"
        )
        self.assertIn("> [!question] 思考·交流", rich_out)
        self.assertIn("> > [!abstract] 有理数乘法法则", rich_out)
        self.assertIn("> > 两数相乘，同号得正，异号得负，并把绝对值相乘。", rich_out)
        for candidate in (clean_out, min_callout_out, rich_out):
            checks, issues = beautify_book_markdown.check_note_invariants(raw, candidate)
            self.assertTrue(all(checks.values()), f"Invariant failed: {checks}, {issues}")

    def test_obsidian_native_image_preservation_without_html_wrappers(self) -> None:
        raw = (
            "观察下列两个图形的变化：\n"
            "![](../../资源/images/fig1a.png)\n"
            "(1) 图甲\n\n"
            '<img src="../../资源/images/fig1b.png" width="80%" />\n'
            "(2) 图乙\n\n"
            "再看单独的示意图：\n"
            "![](../../资源/images/fig2.jpg)\n\n"
            "图 1.2-3 函数的图象\n"
        )
        after, changes = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge"
        )
        self.assertEqual(changes["single_images_centered"], 3)
        # Never emit HTML <table>, <div align="center">, or <img .../> wrappers
        self.assertNotIn("<table", after)
        self.assertNotIn("<div", after)
        self.assertNotIn("<img", after)
        # Keep Obsidian-native Markdown ![alt](path) with adjacent captions
        self.assertIn("![](../../资源/images/fig1a.png)\n(1) 图甲", after)
        self.assertIn("![](../../资源/images/fig1b.png)\n(2) 图乙", after)
        self.assertIn("![](../../资源/images/fig2.jpg)\n图 1.2-3 函数的图象", after)
        checks, issues = beautify_book_markdown.check_note_invariants(raw, after)
        self.assertTrue(all(checks.values()), f"Invariant failed: {checks}, {issues}")

    def test_math_ocr_repairs_choices_and_footnotes(self) -> None:
        raw = (
            "#### ● ●\n"
            "#### 人民教育出版社\n"
            "我国古代数学名著《九章算术》①中记载了开方术。\n"
            "已知 $$x = 3 . 1 4$$，求满足方程 $y = 1 0 x + 2$ ① 的解：\n"
            "\\tag{1} 当 $x > 0$ 时；\n"
            "A. 31.4   B. 33.4   C. 35.4   D. 37.4\n\n"
            "①《九章算术》是中国古代张苍、耿寿昌所撰写的一部数学专著。\n"
        )
        after, changes = beautify_book_markdown.beautify_markdown_text(
            raw, category="exercise"
        )
        self.assertEqual(changes["removed_artifact_headings"], 2)
        self.assertGreaterEqual(changes["repaired_spaced_digits"], 2)
        self.assertEqual(changes["repaired_tag_subparts"], 1)
        self.assertEqual(changes["normalized_inline_math"], 1)
        self.assertEqual(changes["normalized_choices"], 1)
        self.assertEqual(changes["converted_footnotes"], 1)
        self.assertIn("《九章算术》[^1]中记载了开方术。", after)
        self.assertIn("[^1]: 《九章算术》是中国古代张苍、耿寿昌所撰写的一部数学专著。", after)
        self.assertIn("$x = 3.14$", after)
        self.assertIn("$y = 10 x + 2$ ①", after)
        self.assertIn("(1) 当 $x > 0$ 时；", after)
        self.assertIn("A. 31.4\nB. 33.4\nC. 35.4\nD. 37.4", after)
        checks, issues = beautify_book_markdown.check_note_invariants(raw, after)
        self.assertTrue(all(checks.values()), f"Invariant failed: {checks}, {issues}")

    def test_manifest_run_and_reviewed_content_repairs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book_root = root / "book"
            staging = root / "staging"
            (book_root / "原子层" / "例题").mkdir(parents=True)
            (book_root / "组织层" / "第一章").mkdir(parents=True)
            staging.mkdir(parents=True)

            atom_path = book_root / "原子层" / "例题" / "0001-W.md"
            atom_path.write_text(
                "---\ntitle: \"例 1\"\natom_type: \"worked-example\"\n---\n\n"
                "例 1 求函数 $f(x) = x^2 + 1 0$ 的最小值。\n"
                "分析：利用平方非负性。解：因为 $x^2 \\ge 0$，所以 $f(x) \\ge 10$。\n",
                encoding="utf-8",
            )
            org_path = book_root / "组织层" / "第一章" / "第一章.md"
            org_path.write_text(
                "---\ntitle: \"第一章\"\nnode_type: \"organizer\"\n---\n\n"
                "![例 1](../../原子层/例题/0001-W.md)\n",
                encoding="utf-8",
            )
            profile_path = staging / "book-profile.json"
            profile_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "source": {"path": str(root / "src.pdf"), "sha256": "abc123"},
                        "paths": {"book_root": str(book_root), "staging_root": str(staging)},
                    }
                ),
                encoding="utf-8",
            )
            manifest_path = book_root / "book-graph.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "profile": str(profile_path),
                        "nodes": [
                            {
                                "key": "org-1",
                                "title": "第一章",
                                "layer": "organizer",
                                "filename": "组织层/第一章/第一章.md",
                            },
                            {
                                "key": "atom-1",
                                "title": "例 1",
                                "layer": "atom",
                                "category": "worked-example",
                                "filename": "原子层/例题/0001-W.md",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            report_path = staging / "markdown-beautification-report.json"
            # Default theme is minimal-callout
            report = beautify_book_markdown.run_beautification(
                manifest_path, book_root, report_path
            )
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["theme"], "minimal-callout")
            self.assertEqual(report["image_mode"], "obsidian-native-markdown")
            self.assertEqual(report["counts"]["changed_atoms"], 1)
            updated_atom = atom_path.read_text(encoding="utf-8")
            self.assertIn("例 1 求函数 $f(x) = x^2 + 10$ 的最小值。", updated_atom)
            self.assertIn("> [!success]- 例题解析", updated_atom)
            self.assertIn("> > [!success] **【答案】** 详见解析", updated_atom)
            self.assertIn("> > [!note]- **【分析】**\n> > 利用平方非负性。", updated_atom)
            self.assertIn("> > [!note]- **【解析】**\n> > 解：因为 $x^2 \\ge 0$，所以 $f(x) \\ge 10$。", updated_atom)

            # Test apply_reviewed_content_repairs
            before_sha = beautify_book_markdown.sha256_text(updated_atom)
            repairs_path = staging / "repairs.json"
            repairs_path.write_text(
                json.dumps(
                    {
                        "reviewer_confirmed": True,
                        "profile": str(profile_path),
                        "source_sha256": "abc123",
                        "repairs": [
                            {
                                "path": "原子层/例题/0001-W.md",
                                "operation": "replace-text",
                                "old": "f(x) \\ge 10",
                                "new": "f(x)_{\\min} = 10",
                                "before_sha256": before_sha,
                                "reason": "Match printed conclusion notation",
                                "evidence": "PDF p.12 line 8",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            repair_report = apply_reviewed_content_repairs.apply_repairs(
                repairs_path,
                profile_path=profile_path,
                report_path=staging / "repair-report.json",
                reviewer_confirmed=True,
            )
            self.assertEqual(repair_report["status"], "passed")
            self.assertIn("f(x)_{\\min} = 10", atom_path.read_text(encoding="utf-8"))

    def test_integration_with_validate_book_graph_across_themes(self) -> None:
        main_scripts = Path(__file__).resolve().parents[2] / "book-to-wiki-graph" / "scripts"
        if str(main_scripts) not in sys.path:
            sys.path.insert(0, str(main_scripts))
        import init_book
        import validate_book_graph

        for theme in ("minimal-clean", "minimal-callout", "rich-callout"):
            with self.subTest(theme=theme), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                staging = root / "staging"
                book = root / "vault" / "book"
                staging.mkdir(parents=True)
                book.mkdir(parents=True)

                source_lines = [
                    "# 第一章 集合",
                    "#### 观察·思考",
                    "看下面的例子：",
                    "（1）1~10 之间的所有偶数；",
                    "一般地，我们把研究对象统称为元素。",
                    "例 1 用列举法表示小于 5 的自然数集合。",
                    "分析：明确自然数范围。",
                    "解：集合为 $\\{0, 1, 2, 3, 4\\}$。",
                ]
                source = staging / "book.md"
                source.write_text("\n".join(source_lines) + "\n", encoding="utf-8")
                profile = init_book.create_profile(source, staging, book)
                # Beautification is optional (disabled) by default in init_book
                self.assertFalse(profile["markdown_beautification"]["enabled"])
                self.assertEqual(profile["markdown_beautification"]["theme"], "minimal-callout")
                self.assertEqual(
                    profile["markdown_beautification"]["available_themes"],
                    ["minimal-clean", "minimal-callout", "rich-callout"],
                )
                profile.pop("atomization", None)
                profile.pop("markdown_rendering", None)
                profile.pop("relation_analysis", None)
                profile_path = staging / "book-profile.json"
                profile_path.write_text(
                    json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

                nodes = [
                    {
                        "key": "book",
                        "title": "第一章 集合",
                        "layer": "organizer",
                        "parent_key": None,
                        "organizer_level": 1,
                        "filename": "组织层/第一章 集合.md",
                        "heading_ranges": [[1, 1]],
                        "children": ["atom-k", "atom-w"],
                    },
                    {
                        "key": "atom-k",
                        "title": "集合的概念",
                        "layer": "atom",
                        "parent_key": "book",
                        "category": "knowledge",
                        "filename": "原子层/知识点/0001-K.md",
                        "source_range": [2, 5],
                    },
                    {
                        "key": "atom-w",
                        "title": "例 1",
                        "layer": "atom",
                        "parent_key": "book",
                        "category": "worked-example",
                        "filename": "原子层/例题/0001-W.md",
                        "source_range": [6, 8],
                    },
                ]
                manifest = {
                    "schema_version": 1,
                    "profile": str(profile_path.resolve()),
                    "source_sha256": profile["source"]["sha256"],
                    "source_markdown": str(source.resolve()),
                    "source_markdown_sha256": validate_book_graph.sha256_file(source),
                    "review": {
                        "status": "passed",
                        "reviewed_entire_book": True,
                        "toc_hierarchy": "passed",
                        "source_coverage": "passed",
                        "atom_link_free": "passed",
                    },
                    "excluded_ranges": [],
                    "source_order": ["atom-k", "atom-w"],
                    "nodes": nodes,
                    "relations": [],
                }
                org_file = book / "组织层" / "第一章 集合.md"
                org_file.parent.mkdir(parents=True, exist_ok=True)
                org_file.write_text(
                    "# 第一章 集合\n\n"
                    "![集合的概念](../原子层/知识点/0001-K.md)\n\n"
                    "![例 1](../原子层/例题/0001-W.md)\n",
                    encoding="utf-8",
                )
                atom_k = book / "原子层" / "知识点" / "0001-K.md"
                atom_k.parent.mkdir(parents=True, exist_ok=True)
                atom_k.write_text(
                    "\n".join(source_lines[1:5]) + "\n",
                    encoding="utf-8",
                )
                atom_w = book / "原子层" / "例题" / "0001-W.md"
                atom_w.parent.mkdir(parents=True, exist_ok=True)
                atom_w.write_text(
                    "\n".join(source_lines[5:8]) + "\n",
                    encoding="utf-8",
                )
                manifest_path = book / "book-graph.json"
                manifest_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

                beautify_book_markdown.run_beautification(
                    manifest_path,
                    book,
                    staging / "markdown-beautification-report.json",
                    theme=theme,
                )
                validation = validate_book_graph.validate_graph(manifest_path, book)
                self.assertEqual(validation["status"], "passed", f"Validation failed for {theme}: {validation}")

    def test_scoped_organizer_md_target_and_dry_run_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = root / "book"
            (book / "组织层" / "第一章").mkdir(parents=True)
            (book / "原子层" / "例题").mkdir(parents=True)

            sec1_md = book / "组织层" / "第一章" / "1.1.md"
            sec2_md = book / "组织层" / "第一章" / "1.2.md"
            sec1_md.write_text("# 1.1\n\n![例 1](../../原子层/例题/0001-W.md)\n", encoding="utf-8")
            sec2_md.write_text("# 1.2\n\n![例 2](../../原子层/例题/0002-W.md)\n", encoding="utf-8")

            atom1 = book / "原子层" / "例题" / "0001-W.md"
            atom2 = book / "原子层" / "例题" / "0002-W.md"
            raw1 = "例 1 求集合 $A$ 的子集。\n解：子集为 $\\varnothing$。\n"
            raw2 = "例 2 判断集合 $A$ 与 $B$ 的关系。\n解：$A \\subseteq B$。\n"
            atom1.write_text(raw1, encoding="utf-8")
            atom2.write_text(raw2, encoding="utf-8")

            manifest_path = book / "book-graph.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "nodes": [
                            {
                                "key": "sec-1",
                                "title": "1.1",
                                "layer": "organizer",
                                "filename": "组织层/第一章/1.1.md",
                                "children": ["a-1"],
                            },
                            {
                                "key": "sec-2",
                                "title": "1.2",
                                "layer": "organizer",
                                "filename": "组织层/第一章/1.2.md",
                                "children": ["a-2"],
                            },
                            {
                                "key": "a-1",
                                "title": "例 1",
                                "layer": "atom",
                                "category": "worked-example",
                                "filename": "原子层/例题/0001-W.md",
                            },
                            {
                                "key": "a-2",
                                "title": "例 2",
                                "layer": "atom",
                                "category": "worked-example",
                                "filename": "原子层/例题/0002-W.md",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            # Dry-run on sec2_md does not mutate atom2 or atom1
            dry_report = beautify_book_markdown.run_beautification(
                sec2_md, dry_run=True, theme="minimal-callout"
            )
            self.assertEqual(dry_report["mode"], "dry-run")
            self.assertTrue(dry_report["scoped"])
            self.assertEqual(dry_report["counts"]["processed_atoms"], 1)
            self.assertEqual(dry_report["counts"]["changed_atoms"], 1)
            self.assertEqual(atom1.read_text(encoding="utf-8"), raw1)
            self.assertEqual(atom2.read_text(encoding="utf-8"), raw2)

            # Scoped run on sec2_md mutates ONLY atom2 and leaves atom1 untouched
            live_report = beautify_book_markdown.run_beautification(
                sec2_md, theme="minimal-callout"
            )
            self.assertEqual(live_report["mode"], "beautify")
            self.assertTrue(live_report["scoped"])
            self.assertEqual(atom1.read_text(encoding="utf-8"), raw1)
            self.assertIn("例 2 判断集合 $A$ 与 $B$ 的关系。", atom2.read_text(encoding="utf-8"))
            self.assertIn("> [!success]- 例题解析", atom2.read_text(encoding="utf-8"))
            self.assertIn("> > [!note]- **【解析】**\n> > 解：$A \\subseteq B$。", atom2.read_text(encoding="utf-8"))

    def test_bsnu_publisher_header_and_jiao_zuo_definition_cue(self) -> None:
        raw = (
            "#### 北京师范大学出版社\n"
            "尝试·思考\n"
            "1. 观察下面两幅图，你有什么发现？\n"
            "如果两个角的两边互为反向延长线，那么这两个角叫作对顶角。\n"
        )
        after, changes = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge", theme="minimal-callout"
        )
        self.assertEqual(changes["removed_artifact_headings"], 1)
        self.assertNotIn("北京师范大学出版社", after)
        self.assertIn("> [!question]", after)
        # Formal definition cue "叫作" must terminate the activity callout rather than staying quoted inside it
        def_line = [line for line in after.splitlines() if "叫作对顶角" in line][0]
        self.assertFalse(def_line.startswith(">"))

    def test_question_callout_stops_before_derivation_and_formula_rule(self) -> None:
        raw = (
            "#### 尝试·交流\n"
            "如果 m, n 都是正整数，那么 $a^{m} \\cdot a^{n}$ 等于什么？为什么？与同伴进行交流。\n\n"
            "$$\n"
            "a^{m} \\cdot a^{n} = a^{m+n},\n"
            "$$\n\n"
            "即\n\n"
            "$a^{m} \\cdot a^{n} = a^{m+n} (m, n \\text{都是正整数})$ 。\n\n"
            "同底数幂相乘，底数____，指数____。\n"
        )
        after, _ = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge", theme="minimal-callout"
        )
        lines = after.splitlines()
        question_lines = [line for line in lines if line.startswith(">")]
        self.assertEqual(
            question_lines,
            [
                "> [!question] 尝试·交流",
                "> 如果 m, n 都是正整数，那么 $a^{m} \\cdot a^{n}$ 等于什么？为什么？与同伴进行交流。",
            ],
        )
        self.assertNotIn("> $$", after)
        self.assertNotIn("> 即", after)
        cat_prob, _ = beautify_book_markdown._infer_category_from_path_or_frontmatter(
            Path("/tmp/book/原子层/问题/尝试·交流.md"),
            "原子层/问题/尝试·交流.md",
        )
        cat_strategy, _ = beautify_book_markdown._infer_category_from_path_or_frontmatter(
            Path("/tmp/book/组织层/第四章 三角形/问题解决策略-特殊化.md"),
            "组织层/第四章 三角形/问题解决策略-特殊化.md",
        )
        self.assertEqual(cat_prob, "reflection-question")
        self.assertEqual(cat_strategy, "knowledge")

    def test_domain_agnostic_deduction_cues_and_publisher_header_removal(self) -> None:
        raw = (
            "#### 江苏凤凰教育出版社\n\n"
            "#### 思考·交流\n"
            "直角三角形两直角边与斜边之间有什么数量关系？\n\n"
            "由勾股定理的性质可知，直角边平方和等于斜边平方。\n\n"
            "#### 观察·思考\n"
            "为什么函数图象每隔一个周期重复出现？\n"
            "由上述周期定义可得什么？请说明理由。\n"
        )
        after, changes = beautify_book_markdown.beautify_markdown_text(
            raw, category="knowledge", theme="minimal-callout"
        )
        self.assertEqual(changes["removed_artifact_headings"], 1)
        self.assertNotIn("江苏凤凰教育出版社", after)
        self.assertNotIn("> 由勾股定理的性质可知", after)
        self.assertIn("> 由上述周期定义可得什么？请说明理由。", after)


if __name__ == "__main__":
    unittest.main()
