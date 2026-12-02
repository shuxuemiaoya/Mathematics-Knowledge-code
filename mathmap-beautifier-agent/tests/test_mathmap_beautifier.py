#!/usr/bin/env python3
"""Unit tests for mathmap-beautifier-agent (Mathmap 11-dir native beautifier)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from beautify_core import sha256_text
from beautify_mathmap import run_mathmap_beautification


def _build_mathmap_fixture(root: Path) -> Path:
    mm = root / "Mathmap"
    for d in (
        "知识点",
        "概念或公式/概念",
        "概念或公式/重点",
        "问题袋",
        "习题/解析",
        "知识串联/人教A-测试/第一章/1.1 节",
        "题型/按章节分类/人教A-测试/第一章",
        "组织层",
        "canvas/四层/人教A-测试",
        ".mathmap-linker/concept-ownership",
    ):
        (mm / d).mkdir(parents=True, exist_ok=True)

    (mm / "知识点/attachments/aa").mkdir(parents=True, exist_ok=True)
    (mm / "知识点/attachments/aa/fig.jpg").write_bytes(b"\xff\xd8\xff\xe0fakejpg")
    kp_text = (
        '---\nid: "K11111111111111"\nkind: "knowledge"\ntitle: "描述法"\n'
        '被引用: ["[[Mathmap/知识串联/人教A-测试/第一章/1.1 节/描述法.md]]"]\n---\n\n'
        '集合可表示为 $B = \\{x \\in \\mathbf{Z} | 1 0 < x < 2 0\\}$ 。\n\n'
        '![](attachments/aa/fig.jpg)\n\n'
        '<!-- BEGIN mathmap-knowledge-contribution:demo -->\n- 外部贡献保持原样 $1 0$\n<!-- END mathmap-knowledge-contribution:demo -->\n'
    )
    (mm / "知识点/知识点-描述法.md").write_text(kp_text, encoding="utf-8")

    focus_text = (
        '---\nid: "H11111111111111"\nkind: "focus"\ntitle: "描述法"\nknowledge_id: "K11111111111111"\n---\n\n'
        '区间满足 $1 0 < x < 2 0$ 。\n'
    )
    (mm / "概念或公式/重点/重点-描述法.md").write_text(focus_text, encoding="utf-8")

    q_text = (
        '---\nid: "Q070000000001"\nkind: "question"\nanswer_ids: ["A070000000001-01"]\n---\n\n'
        '求集合元素：(1) $1 0 < x < 2 0$ ； (2) $x^2=4$ 。\n\n'
        '![](解析/A070000000001-01.md)\n'
    )
    (mm / "习题/Q070000000001.md").write_text(q_text, encoding="utf-8")

    a_text = (
        '---\nid: "A070000000001-01"\nkind: "answer"\nquestion_id: "Q070000000001"\n---\n\n'
        '> [!faq]- 人教A版测试\n'
        '> 解：(1) $B=\\{x \\in \\mathbf{Z} | 1 0 < x < 2 0\\}$ ； (2) $x = \\pm 2$ 。\n'
    )
    (mm / "习题/解析/A070000000001-01.md").write_text(a_text, encoding="utf-8")

    lesson_text = (
        '---\norganizer_role: "lesson-unit"\nsource_id: "rja-test"\ntitle: "描述法"\n---\n\n'
        '# 描述法\n\n## 知识讲解\n\n![](../../../../知识点/知识点-描述法.md)\n\n### 例题\n\n![](../../../../习题/Q070000000001.md)\n'
    )
    (mm / "知识串联/人教A-测试/第一章/1.1 节/描述法.md").write_text(lesson_text, encoding="utf-8")
    (mm / "canvas/四层/人教A-测试/canvas-描述法.canvas").write_text('{"nodes":[],"edges":[]}\n', encoding="utf-8")

    (mm / ".mathmap-linker/concept-ownership/K11111111111111.json").write_text(
        json.dumps(
            {
                "knowledge_id": "K11111111111111",
                "focus": {"id": "H11111111111111", "title": "描述法", "path": "Mathmap/概念或公式/重点/重点-描述法.md"},
                "concepts": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    reg = {
        "files": {
            "Mathmap/知识点/知识点-描述法.md": {"sha256": sha256_text(kp_text)},
            "Mathmap/概念或公式/重点/重点-描述法.md": {"sha256": sha256_text(focus_text)},
            "Mathmap/习题/Q070000000001.md": {"sha256": sha256_text(q_text)},
            "Mathmap/习题/解析/A070000000001-01.md": {"sha256": sha256_text(a_text)},
        }
    }
    (mm / ".mathmap-linker/import-registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    return root


class TestMathmapBeautifier(unittest.TestCase):
    def test_system_beautify_preserves_contracts_registry_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_mathmap_fixture(Path(tmp))
            mm = vault / "Mathmap"
            lesson_before = (mm / "知识串联/人教A-测试/第一章/1.1 节/描述法.md").read_text(encoding="utf-8")
            canvas_before = (mm / "canvas/四层/人教A-测试/canvas-描述法.canvas").read_text(encoding="utf-8")

            # 1. Dry-run preview touches nothing
            dry = run_mathmap_beautification(vault, system_name="人教A-测试", theme="minimal-callout", apply=False)
            self.assertEqual(dry["status"], "passed")
            self.assertFalse(dry["applied"])
            self.assertEqual(dry["changed_files"], 4)

            # 2. Apply with backup & registry sync
            res = run_mathmap_beautification(
                vault,
                system_name="人教A-测试",
                theme="minimal-callout",
                apply=True,
                backup_dir=vault / ".beautify-backup",
                sync_registry=True,
            )
            self.assertTrue(res["applied"])
            self.assertEqual(res["registry_hashes_updated"], 4)

            # Verify spaced digits fixed, contribution block untouched, Q embed preserved, A faq wrapper preserved, focus single-line
            kp_after = (mm / "知识点/知识点-描述法.md").read_text(encoding="utf-8")
            self.assertIn("10 < x < 20", kp_after)
            self.assertIn("外部贡献保持原样 $1 0$", kp_after)
            self.assertIn('被引用: ["[[Mathmap/知识串联/人教A-测试/第一章/1.1 节/描述法.md]]"]', kp_after)

            focus_after = (mm / "概念或公式/重点/重点-描述法.md").read_text(encoding="utf-8")
            self.assertIn("$10 < x < 20$", focus_after)
            self.assertNotIn("> [!", focus_after)

            q_after = (mm / "习题/Q070000000001.md").read_text(encoding="utf-8")
            self.assertIn("(1) $10 < x < 20$ ；\n(2) $x^2=4$ 。", q_after)
            self.assertTrue(q_after.strip().endswith("![](解析/A070000000001-01.md)"))

            a_after = (mm / "习题/解析/A070000000001-01.md").read_text(encoding="utf-8")
            self.assertIn("> [!faq]- 人教A版测试", a_after)
            self.assertIn("> **解：**\n> (1)", a_after)
            self.assertIn("10 < x < 20", a_after)

            # Read-only structural layers untouched
            self.assertEqual((mm / "知识串联/人教A-测试/第一章/1.1 节/描述法.md").read_text(encoding="utf-8"), lesson_before)
            self.assertEqual((mm / "canvas/四层/人教A-测试/canvas-描述法.canvas").read_text(encoding="utf-8"), canvas_before)

            # Registry synced to exact new SHA256
            reg_after = json.loads((mm / ".mathmap-linker/import-registry.json").read_text(encoding="utf-8"))
            self.assertEqual(reg_after["files"]["Mathmap/知识点/知识点-描述法.md"]["sha256"], sha256_text(kp_after))

            # 3. Repeat dry-run strictly 0 changes (idempotent!)
            rep = run_mathmap_beautification(vault, system_name="人教A-测试", theme="minimal-callout", apply=False)
            self.assertEqual(rep["changed_files"], 0)

    def test_all_three_themes_pass_invariants(self) -> None:
        for theme in ("minimal-clean", "minimal-callout", "rich-callout"):
            with tempfile.TemporaryDirectory() as tmp:
                vault = _build_mathmap_fixture(Path(tmp))
                res = run_mathmap_beautification(vault, system_name="人教A-测试", theme=theme, apply=False)
                self.assertEqual(res["status"], "passed", theme)
                self.assertGreaterEqual(res["changed_files"], 1, theme)


if __name__ == "__main__":
    unittest.main()
