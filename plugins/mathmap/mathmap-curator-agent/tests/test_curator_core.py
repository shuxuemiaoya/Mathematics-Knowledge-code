#!/usr/bin/env python3
"""Unit tests for scripts/curator_core.py."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from curator_core import (
    MANAGED_BACKLINK_KEYS,
    TransactionManager,
    extract_body_links,
    extract_yaml_links,
    get_yaml_map,
    sha256_text,
    split_frontmatter,
    update_frontmatter_keys,
    validate_katex,
)


class TestCuratorCore(unittest.TestCase):
    def test_yaml_order_and_body_preservation(self) -> None:
        raw = (
            '---\n'
            'id: "K123"\n'
            'title: "示例"\n'
            'canvas:\n'
            '  - "[[Mathmap/canvas/四层/book/canvas-示例.canvas]]"\n'
            '先修知识: ["[[Mathmap/知识点/前置.md]]"]\n'
            '---\n'
            '正文保留 $x^2 + y^2 = 1$。\n'
            '<!-- BEGIN mathmap-knowledge-contribution:mst -->\n'
            '贡献内容\n'
            '<!-- END mathmap-knowledge-contribution:mst -->\n'
        )
        updated = update_frontmatter_keys(
            raw,
            {"被引用": ["[[Mathmap/知识串联/book/课时.md]]"], "title": "新标题"},
            remove_keys={"不存在的键"},
        )
        ymap = get_yaml_map(updated)
        self.assertEqual(ymap["id"], "K123")
        self.assertEqual(ymap["title"], "新标题")
        self.assertEqual(ymap["canvas"], ["[[Mathmap/canvas/四层/book/canvas-示例.canvas]]"])
        self.assertEqual(ymap["被引用"], ["[[Mathmap/知识串联/book/课时.md]]"])
        # Preserve original block-list style for untouched `canvas:`
        self.assertIn('canvas:\n  - "[[Mathmap/canvas/四层/book/canvas-示例.canvas]]"', updated)
        # Preserve body bytes verbatim
        self.assertEqual(split_frontmatter(raw)[1], split_frontmatter(updated)[1])

        # Key removal
        cleaned = update_frontmatter_keys(updated, {}, remove_keys={"被引用"})
        self.assertNotIn("被引用", get_yaml_map(cleaned))

    def test_math_and_code_aware_link_extraction(self) -> None:
        body = (
            "区间 $[a, b](k\\in\\mathbf{Z})$ 不应误判。\n\n"
            "$$\n[x](y)\n$$\n\n"
            "行内代码 `[code](fake.md)` 与代码块：\n"
            "```markdown\n[block](fake2.md)\n[[FakeWiki]]\n```\n\n"
            "#### 利用单位圆作正切函数在[0,π/2)上的图象\n\n"
            "![](../知识点/知识点-正切曲线.md)\n\n"
            "在区间[0，+∞)上单调递增，如图所示：\n\n"
            "![](attachments/aa/img.jpg)\n\n"
            "真实链接：[斜率](../概念或公式/直线的斜率.md) 和 [[Mathmap/知识点/真实.md|真实]] 与 [[Mathmap/知识点/知识点-利用单位圆画正弦函数在[0,2π]上的图象|知识点-利用单位圆画正弦函数在[0,2π]上的图象]]。\n"
        )
        refs = extract_body_links(body)
        targets = [(r.is_embed, r.target) for r in refs]
        self.assertEqual(
            targets,
            [
                (True, "../知识点/知识点-正切曲线.md"),
                (True, "attachments/aa/img.jpg"),
                (False, "../概念或公式/直线的斜率.md"),
                (False, "Mathmap/知识点/真实.md"),
                (False, "Mathmap/知识点/知识点-利用单位圆画正弦函数在[0,2π]上的图象"),
            ],
        )

    def test_yaml_links_skip_managed_backlink_keys(self) -> None:
        fm = (
            '先修知识: ["[[Mathmap/知识点/前置.md]]"]\n'
            '被引用: ["[[Mathmap/知识串联/课时.md]]"]\n'
            '被题型引用: ["[[Mathmap/题型/题型1.md]]"]\n'
            '被画布引用: ["[[Mathmap/canvas/四层/a.canvas]]"]\n'
        )
        refs = extract_yaml_links(fm, exclude_keys=MANAGED_BACKLINK_KEYS)
        self.assertEqual([r.target for r in refs], ["Mathmap/知识点/前置.md"])

    def test_validate_katex(self) -> None:
        self.assertEqual(validate_katex("正常公式 $a+b=c$ 与 $$x^2\\tag{1}$$"), [])
        self.assertIn("inline_math_tag_forbidden", validate_katex("非法行内 $x^2\\tag{1}$"))
        self.assertIn("unbalanced_inline_math", validate_katex("未闭合 $a+b"))
        self.assertIn("unbalanced_display_math", validate_katex("未闭合 $$a+b"))
        self.assertIn("unbalanced_tex_braces", validate_katex("花括号错误 $\\frac{1}{2$"))

    def test_transaction_rollback_and_registry_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            mm = vault / "Mathmap"
            linker = mm / ".mathmap-linker"
            (mm / "知识点").mkdir(parents=True)
            linker.mkdir(parents=True)

            f1 = mm / "知识点" / "A.md"
            f2 = mm / "知识点" / "B.md"
            f1.write_text("orig-A\n", encoding="utf-8")
            f2.write_text("drifted-B\n", encoding="utf-8")

            reg = {
                "version": 1,
                "files": {
                    "Mathmap/知识点/A.md": sha256_text("orig-A\n"),
                    "Mathmap/知识点/B.md": sha256_text("registered-old-B\n"),
                },
                "owners": {},
                "sources": {},
            }
            (linker / "import-registry.json").write_text(json.dumps(reg), encoding="utf-8")

            # Test rollback
            tx = TransactionManager(vault, linker / "repairs" / "t1" / "backup")
            tx.write_text(f1, "new-A\n")
            new_file = mm / "知识点" / "C.md"
            tx.write_text(new_file, "created-C\n")
            tx.rollback()
            self.assertEqual(f1.read_text(encoding="utf-8"), "orig-A\n")
            self.assertFalse(new_file.exists())

            # Test selective registry sync (updates A, does NOT mask drifted B)
            tx2 = TransactionManager(vault, linker / "repairs" / "t2" / "backup")
            tx2.write_text(f1, "updated-A\n")
            tx2.write_text(f2, "updated-B\n")
            sync_stats = tx2.sync_registries(sync_contributions=False)
            self.assertEqual(sync_stats["import_registry_updated"], 1)
            new_reg = json.loads((linker / "import-registry.json").read_text(encoding="utf-8"))
            self.assertEqual(new_reg["files"]["Mathmap/知识点/A.md"], sha256_text("updated-A\n"))
            self.assertEqual(new_reg["files"]["Mathmap/知识点/B.md"], sha256_text("registered-old-B\n"))


            # Verify load_atom_ids works even when YAML frontmatter exceeds 3000 bytes
            big_kp = mm / "知识点" / "大属性.md"
            huge_list = [f"[[Mathmap/题型/t{i}.md]]" for i in range(120)]
            big_kp.write_text(
                f'---\nid: "Kbigfrontmatter"\nkind: "knowledge"\n被题型引用: {json.dumps(huge_list)}\n---\n正文。\n',
                encoding="utf-8",
            )
            from curator_core import VaultIndex

            vi = VaultIndex(vault)
            vi.load_atom_ids()
            self.assertEqual(vi.id_to_rel.get("Kbigfrontmatter"), "知识点/大属性.md")


if __name__ == "__main__":
    unittest.main()
