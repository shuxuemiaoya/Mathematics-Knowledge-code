from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from concept_extraction import (
    knowledge_concepts,
    link_concepts_in_knowledge,
    merge_and_materialize_concepts,
    render_concept_note,
    validate_concept_definition,
)
from refine_knowledge import teaching_issues


class ConceptExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        (self.vault / "Mathmap/知识点/attachments/ab").mkdir(parents=True)
        (self.vault / "Mathmap/概念或公式").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_validate_concept_rejects_dangling_refs_headings_and_inline_tag(self):
        good = (
            "当 $D^2 + E^2 - 4F > 0$ 时，方程\n\n"
            "$$\nx^2 + y^2 + Dx + Ey + F = 0\n$$\n\n"
            "表示一个圆，我们把该方程叫做圆的一般方程。"
        )
        self.assertEqual(
            validate_concept_definition("圆的一般方程", good, ["高中选择性必修 第一册·人教A版数学"]),
            [],
        )
        self.assertIn(
            "concept_dangling_reference",
            validate_concept_definition("圆的一般方程", "当 $D^2+E^2-4F>0$ 时，方程(2)表示圆。", ["教材A"]),
        )
        self.assertIn(
            "concept_dangling_reference",
            validate_concept_definition("基本不等式", "用 $\\sqrt{a}$ 代替上式中的 $a$。", ["教材A"]),
        )
        self.assertIn(
            "inline_math_tag",
            validate_concept_definition("圆的一般方程", "方程 $x^2+y^2+Dx+Ey+F=0\\tag{2}$ 表示圆。", ["教材A"]),
        )
        self.assertIn(
            "unbalanced_inline_math",
            validate_concept_definition("圆的一般方程", "当 $D^2+E^2-4F>0 时表示圆。", ["教材A"]),
        )
        self.assertIn(
            "concept_has_h1_heading",
            validate_concept_definition("圆的一般方程", "# 圆的一般方程\n\n定义内容。", ["教材A"]),
        )
        self.assertIn(
            "single_source_concept_has_h2_heading",
            validate_concept_definition("圆的一般方程", "## 教材A\n\n定义内容。", ["教材A"]),
        )
        # Multi-source note ALLOWS ## <source> headings cleanly
        multi_body = "## 北师大版初中数学·八年级上册\n\n初中定义。\n\n## 人教A版高中数学·必修第一册\n\n高中定义。"
        self.assertEqual(
            validate_concept_definition("函数", multi_body, ["北师大版初中数学·八年级上册", "人教A版高中数学·必修第一册"]),
            [],
        )

    def test_merge_materialize_preserves_existing_cid_copies_images_and_links_kp(self):
        # Pre-existing single-source concept with a fixed CID
        existing_path = self.vault / "Mathmap/概念或公式/函数.md"
        existing_path.write_text(
            render_concept_note("C1234567890abcd", "函数", {"北师大版初中数学·八年级上册": "初中变量对应定义。"}),
            encoding="utf-8",
        )
        img_rel = "attachments/ab/ab01.jpg"
        img_src = self.vault / "Mathmap/知识点" / img_rel
        img_src.write_bytes(b"fake-jpg-bytes")

        kp_path = self.vault / "Mathmap/知识点/圆的一般方程与成立条件.md"
        kp_path.write_text(
            '---\nid: "K1"\nkind: "knowledge"\ntitle: "圆的一般方程与成立条件"\n---\n'
            '在公式 $圆的一般方程 = 0$ 中不加链，正文中我们把该方程叫做圆的一般方程。\n',
            encoding="utf-8",
        )
        entries = [
            {
                "title": "函数",
                "source": "人教A版高中数学·必修第一册",
                "kp_file": "Mathmap/知识点/圆的一般方程与成立条件.md",
                "definition": "设 $A, B$ 是非空实数集，对应关系 $f: A \\to B$ 称为函数。",
                "images": [],
                "link_term": "",
            },
            {
                "title": "圆的一般方程",
                "source": "高中选择性必修 第一册·人教A版数学",
                "kp_file": "Mathmap/知识点/圆的一般方程与成立条件.md",
                "definition": f"当 $D^2+E^2-4F>0$ 时，方程 $x^2+y^2+Dx+Ey+F=0$ 叫做圆的一般方程。\n\n![]({img_rel})",
                "images": [img_rel],
                "link_term": "圆的一般方程",
            },
        ]
        summary = merge_and_materialize_concepts(self.vault, entries)
        self.assertEqual(summary["created"], 1)
        self.assertEqual(summary["merged"], 1)
        self.assertEqual(summary["copied_images"], 1)
        self.assertEqual(summary["links_added"], 1)

        # Verify CID preserved and multi-source sections rendered
        merged_text = existing_path.read_text(encoding="utf-8")
        self.assertIn('id: "C1234567890abcd"', merged_text)
        self.assertIn("## 北师大版初中数学·八年级上册", merged_text)
        self.assertIn("## 人教A版高中数学·必修第一册", merged_text)

        # Verify single-source concept has pure body (no # or ##) and copied image
        new_c = (self.vault / "Mathmap/概念或公式/圆的一般方程.md").read_text(encoding="utf-8")
        self.assertNotIn("# 圆的一般方程", new_c)
        self.assertNotIn("## 高中选择性必修 第一册·人教A版数学", new_c)
        self.assertIn('来源: ["高中选择性必修 第一册·人教A版数学"]', new_c)
        self.assertTrue((self.vault / "Mathmap/概念或公式" / img_rel).is_file())
        self.assertTrue(img_src.is_file())  # Original untouched

        # Verify safe inline link skipped math span and linked prose only
        kp_text = kp_path.read_text(encoding="utf-8")
        self.assertIn("$圆的一般方程 = 0$", kp_text)
        self.assertIn("叫做[圆的一般方程](../%E6%A6%82%E5%BF%B5%E6%88%96%E5%85%AC%E5%BC%8F/%E5%9C%86%E7%9A%84%E4%B8%80%E8%88%AC%E6%96%B9%E7%A8%8B.md)。", kp_text)
        # Idempotent re-link adds 0
        _, second_count = link_concepts_in_knowledge(kp_text, [("圆的一般方程", "圆的一般方程.md")])
        self.assertEqual(second_count, 0)

    def test_reviewed_ownership_dry_run_reuse_and_shared_targets_without_inline_links(self):
        first = "Mathmap/知识点/第一知识点.md"
        second = "Mathmap/知识点/第二知识点.md"
        first_text = b'---\r\nid: "K1"\r\nkind: "knowledge"\r\ntitle: "First"\r\n---\r\nBody\r\n'
        (self.vault / first).write_bytes(first_text)
        (self.vault / second).write_text('---\nid: "K2"\nkind: "knowledge"\ntitle: "Second"\n---\nBody\n')
        existing = self.vault / "Mathmap/概念或公式/稳定路径.md"
        existing_text = render_concept_note("C123", "甲结论", {"教材A": "已有定义。"})
        existing.write_text(existing_text)
        entries = [
            {"title": "甲结论", "kp_file": first, "reuse_existing": True, "link_term": "Body"},
            {"title": "乙公式", "kp_file": first, "source": "教材A", "definition": "乙的定义为 $a=1$。"},
            {"title": "乙公式", "kp_file": second, "reuse_existing": True},
            {"title": "甲结论", "kp_file": first, "reuse_existing": True},
        ]
        preview = merge_and_materialize_concepts(self.vault, entries, link_knowledge=False, dry_run=True)
        self.assertEqual(preview["created"], 1)
        self.assertEqual(preview["ownership_records_changed"], 2)
        self.assertEqual(knowledge_concepts(self.vault, first), [])
        self.assertFalse((self.vault / "Mathmap/概念或公式/乙公式.md").exists())

        result = merge_and_materialize_concepts(self.vault, entries, link_knowledge=False)
        self.assertEqual(result["knowledge_concepts"], preview["knowledge_concepts"])
        first_concepts = knowledge_concepts(self.vault, first)
        self.assertEqual(first_concepts[0], {"id": "C123", "title": "甲结论", "path": "Mathmap/概念或公式/稳定路径.md"})
        self.assertEqual(first_concepts[1:], knowledge_concepts(self.vault, second))
        self.assertEqual((self.vault / first).read_bytes(), first_text)
        self.assertEqual(existing.read_text(), existing_text)
        rerun = merge_and_materialize_concepts(self.vault, entries, link_knowledge=False)
        self.assertEqual((rerun["created"], rerun["merged"], rerun["ownership_records_changed"]), (0, 0, 0))
        self.assertEqual(knowledge_concepts(self.vault, first), first_concepts)

        existing.write_text(render_concept_note("C456", "甲结论", {"教材A": "另一个定义。"}))
        with self.assertRaisesRegex(ValueError, "Concept identity changed"):
            knowledge_concepts(self.vault, first)

    def test_invalid_review_leaves_concept_notes_and_ownership_unwritten(self):
        missing = "Mathmap/知识点/不存在.md"
        proposal = {"title": "样例", "source": "教材A", "definition": "完整定义。", "kp_file": missing}
        with self.assertRaises(FileNotFoundError):
            merge_and_materialize_concepts(self.vault, [proposal])
        with self.assertRaisesRegex(ValueError, "Expected a vault-relative Markdown path"):
            merge_and_materialize_concepts(self.vault, [{**proposal, "kp_file": "Mathmap/知识串联/课程.md"}])
        with self.assertRaisesRegex(ValueError, "conflicting_proposed_definitions"):
            merge_and_materialize_concepts(self.vault, [proposal, {**proposal, "definition": "另一种定义。"}])
        self.assertEqual(list((self.vault / "Mathmap/概念或公式").iterdir()), [])
        self.assertFalse((self.vault / "Mathmap/.mathmap-linker").exists())

    def test_inline_link_ignores_code_and_respects_existing_plain_path_or_wikilink(self):
        concepts = [("斜率", "直线的斜率.md")]
        for link in ("[斜率](../概念或公式/直线的斜率.md)", "[[Mathmap/概念或公式/直线的斜率|斜率]]"):
            text = f"斜率的说明。{link}"
            self.assertEqual(link_concepts_in_knowledge(text, concepts), (text, 0))
        code = "```text\n斜率\n```\n行内代码 `斜率`，公式 $斜率$。"
        updated, count = link_concepts_in_knowledge(code + "正文斜率。", concepts)
        self.assertTrue(updated.startswith(code + "正文[斜率]("))
        self.assertEqual(count, 1)

    def test_teaching_issues_detects_bare_activity_labels_and_inline_math_errors(self):
        self.assertIn("knowledge-bare-activity-label", teaching_issues("思考\n\n圆的一般方程定义。"))
        self.assertIn("knowledge-bare-activity-label", teaching_issues("探究\n\n配方推导如下。"))
        self.assertIn("knowledge-inline-math-tag", teaching_issues("方程 $x^2+y^2=1\\tag{1}$ 表示单位圆。"))
        self.assertIn("knowledge-unclosed-inline-math", teaching_issues("圆的半径为 $r > 0。"))
        self.assertEqual(teaching_issues("一般地，方程 $x^2+y^2=r^2$ 表示以原点为圆心的圆。"), [])


if __name__ == "__main__":
    unittest.main()
