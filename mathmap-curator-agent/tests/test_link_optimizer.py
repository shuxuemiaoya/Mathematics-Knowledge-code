#!/usr/bin/env python3
"""Unit tests for Module 3: link_audit.py and backlink_sync.py."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from backlink_sync import run_backlink_sync
from curator_core import get_yaml_map, split_frontmatter
from link_audit import apply_reviewed_link_mapping, run_link_audit


def _build_link_vault(root: Path) -> Path:
    mm = root / "Mathmap"
    for d in [
        "知识点",
        "概念或公式",
        "问题袋",
        "习题",
        "知识串联/人教A/第二章",
        "题型/按题型分类/专题",
        "组织层",
        "canvas/四层/人教A",
        ".mathmap-linker/concept-ownership",
    ]:
        (mm / d).mkdir(parents=True, exist_ok=True)

    # Knowledge A cites Concept C in body and has Prereq -> B
    (mm / "知识点/知识点A.md").write_text(
        '---\nid: "K00000000000001"\nkind: "knowledge"\ntitle: "知识点A"\n先修知识: ["[[Mathmap/知识点/知识点B.md]]"]\n---\n'
        '引入 [概念C](../概念或公式/概念C.md)，区间 $[a, b](k\\in\\mathbf{Z})$ 非链接。\n',
        encoding="utf-8",
    )
    # Knowledge B has ownership over Concept D (even with NO inline body link!)
    (mm / "知识点/知识点B.md").write_text(
        '---\nid: "K00000000000002"\nkind: "knowledge"\ntitle: "知识点B"\n---\n基础内容。\n',
        encoding="utf-8",
    )
    (mm / "概念或公式/概念C.md").write_text(
        '---\nid: "C00000000000001"\nkind: "concept_formula"\ntitle: "概念C"\n来源: ["人教A"]\n---\n定义 C。\n',
        encoding="utf-8",
    )
    (mm / "概念或公式/概念D.md").write_text(
        '---\nid: "C00000000000002"\nkind: "concept_formula"\ntitle: "概念D"\n来源: ["人教A"]\n---\n定义 D。\n',
        encoding="utf-8",
    )
    (mm / ".mathmap-linker/concept-ownership/K00000000000002.json").write_text(
        json.dumps(
            {
                "knowledge_id": "K00000000000002",
                "concepts": [{"id": "C00000000000002", "title": "概念D", "path": "Mathmap/概念或公式/概念D.md"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # Lesson embeds Knowledge A and Problem P, plus contribution block
    (mm / "问题袋/问题P.md").write_text(
        '---\nid: "P00000000000001"\nkind: "problem"\ntitle: "问题P"\n来源: ["人教A"]\n引出知识点: ["[[Mathmap/知识点/知识点A.md]]"]\n---\n如何引入？\n',
        encoding="utf-8",
    )
    (mm / "知识串联/人教A/第二章/课时1.md").write_text(
        '---\nid: "L1"\norganizer_role: "lesson-unit"\n相关练习组织（范围关联）: ["[[Mathmap/题型/按题型分类/专题/弱关联题型.md]]"]\n'
        'canvas:\n  - "[[Mathmap/canvas/四层/人教A/canvas-课时1.canvas]]"\n---\n'
        '# 课时1\n\n![](../../../问题袋/问题P.md)\n\n![](../../../知识点/知识点A.md)\n\n'
        '## 后续知识\n\n- [知识点B](../../../知识点/知识点B.md)\n\n'
        '<!-- BEGIN mathmap-knowledge-contribution:test -->\n[弱关联题型](../../../题型/按题型分类/专题/弱关联题型.md)\n<!-- END mathmap-knowledge-contribution:test -->\n',
        encoding="utf-8",
    )
    # Indirect knowledge note citing Knowledge A ONLY in `## 相关原子` (must NOT be linked!)
    (mm / "知识点/间接知识点.md").write_text(
        '---\nid: "K00000000000003"\nkind: "knowledge"\ntitle: "间接知识点"\n---\n独立正文。\n\n'
        '## 相关原子\n\n- [知识点A](知识点A.md)\n',
        encoding="utf-8",
    )
    # Question type page directly cites Knowledge A as 主要知识
    (mm / "题型/按题型分类/专题/题型1.md").write_text(
        '---\nid: "T1"\n---\n## 知识与方法依据\n\n主要知识：[知识点A](../../../知识点/知识点A.md)\n',
        encoding="utf-8",
    )
    # Question type page has Knowledge B as 主要知识 and Knowledge A ONLY in 关联知识 (must NOT link to A!)
    (mm / "题型/按题型分类/专题/弱关联题型.md").write_text(
        '---\nid: "T2"\n---\n## 知识与方法依据\n\n'
        '主要知识：[知识点B](../../../知识点/知识点B.md)\n\n'
        '关联知识：[知识点A](../../../知识点/知识点A.md)\n',
        encoding="utf-8",
    )
    # Atomic exercise cites Knowledge A (must be excluded from 被引用 by default!)
    (mm / "习题/Q070000000001.md").write_text(
        '---\nid: "Q070000000001"\n相关知识点: ["[[Mathmap/知识点/知识点A.md]]"]\n---\n设 $[a,b](k\\in\\mathbf{Z})$。\n',
        encoding="utf-8",
    )
    # Canvas cites Knowledge A and Lesson 1
    (mm / "canvas/四层/人教A/canvas-课时1.canvas").write_text(
        json.dumps(
            {
                "nodes": [
                    {"id": "1111111111111111", "type": "text", "text": "[[Mathmap/知识点/知识点A|知识点A]]", "x": 0, "y": 0, "width": 250, "height": 60},
                    {"id": "2222222222222222", "type": "text", "text": "[[Mathmap/知识串联/人教A/第二章/课时1|课时1]]", "x": 300, "y": 0, "width": 250, "height": 60},
                ],
                "edges": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # Broken link sample (old renamed target) + broken heading anchor
    (mm / "组织层/人教A.md").write_text(
        '---\nid: "org1"\n---\n# 目录\n\n- [旧名](../知识点/知识点A旧名.md)\n- [坏锚点](../知识点/知识点A.md#不存在章节)\n',
        encoding="utf-8",
    )
    return root


class TestLinkOptimizerModule(unittest.TestCase):
    def test_link_audit_skips_math_and_fixes_reviewed_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_link_vault(Path(tmp))
            # Add regression fixtures: decimal-numbered filename (`习题2.1.md`) and percent-encoded heading anchor
            (vault / "Mathmap/题型/按题型分类/专题/习题2.1.md").write_text("---\nid: \"ex21\"\n---\n# 2.1 习题\n", encoding="utf-8")
            (vault / "Mathmap/组织层/人教A.md").write_text(
                (vault / "Mathmap/组织层/人教A.md").read_text(encoding="utf-8")
                + "- [[Mathmap/题型/按题型分类/专题/习题2.1|习题2.1]]\n"
                + "- [编码锚点](../题型/按题型分类/专题/习题2.1.md#2.1%20%E4%B9%A0%E9%A2%98)\n",
                encoding="utf-8",
            )
            rep = run_link_audit(vault)
            # Math `$[a, b](k\in\mathbf{Z})$`, decimal filename `习题2.1`, and percent-encoded valid anchor are NOT broken
            self.assertEqual(rep["broken_link_count"], 1)
            self.assertEqual(rep["broken_links"][0]["resolved_target"], "知识点/知识点A旧名.md")
            self.assertEqual(rep["broken_anchor_count"], 1)

            # Apply reviewed fix mapping
            fix_res = apply_reviewed_link_mapping(
                vault,
                {"Mathmap/知识点/知识点A旧名.md": "Mathmap/知识点/知识点A.md"},
                apply=True,
                backup_dir=vault / "Mathmap/.mathmap-linker/repairs/fix-links/backup",
            )
            self.assertEqual(fix_res["files_changed"], 1)
            rep2 = run_link_audit(vault)
            self.assertEqual(rep2["broken_link_count"], 0)

    def test_backlink_sync_layered_cycle_free_idempotent_and_self_healing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_link_vault(Path(tmp))
            backup = vault / "Mathmap/.mathmap-linker/repairs/bl1/backup"

            # 1. Dry-run preview
            plan = run_backlink_sync(vault, mode="layered", apply=False)
            self.assertGreater(plan["files_to_update"], 0)
            # Ensure dry-run did not mutate files
            self.assertNotIn("被引用", get_yaml_map((vault / "Mathmap/知识点/知识点A.md").read_text(encoding="utf-8")))

            # 2. Apply layered backlinks
            res = run_backlink_sync(vault, mode="layered", apply=True, backup_dir=backup)
            self.assertTrue(res["applied"])

            # Verify 知识点A: has ONLY direct references!
            # Excluded: 间接知识点 (`## 相关原子`), 弱关联题型 (`关联知识：`), and 习题/Q...!
            kp_a = get_yaml_map((vault / "Mathmap/知识点/知识点A.md").read_text(encoding="utf-8"))
            self.assertEqual(
                kp_a["被引用"],
                [
                    "[[Mathmap/组织层/人教A.md]]",
                    "[[Mathmap/知识串联/人教A/第二章/课时1.md]]",
                    "[[Mathmap/问题袋/问题P.md]]",
                ],
            )
            self.assertEqual(kp_a["被题型引用"], ["[[Mathmap/题型/按题型分类/专题/题型1.md]]"])
            self.assertEqual(kp_a["被画布引用"], ["[[Mathmap/canvas/四层/人教A/canvas-课时1.canvas]]"])

            # Verify 知识点B: receives direct 先修知识 from 知识点A and 主要知识 from 弱关联题型,
            # but NOT `## 后续知识` from 课时1!
            kp_b = get_yaml_map((vault / "Mathmap/知识点/知识点B.md").read_text(encoding="utf-8"))
            self.assertEqual(kp_b["被引用"], ["[[Mathmap/知识点/知识点A.md]]"])
            self.assertEqual(kp_b["被题型引用"], ["[[Mathmap/题型/按题型分类/专题/弱关联题型.md]]"])

            # Verify 弱关联题型 does NOT receive indirect `相关练习组织（范围关联）` or contribution-block link from 课时1
            weak_tx = get_yaml_map((vault / "Mathmap/题型/按题型分类/专题/弱关联题型.md").read_text(encoding="utf-8"))
            self.assertNotIn("被引用", weak_tx)

            # Verify 概念C (direct body link -> included) vs 概念D (JSON-only concept-ownership -> excluded by default!)
            c_c = get_yaml_map((vault / "Mathmap/概念或公式/概念C.md").read_text(encoding="utf-8"))
            self.assertEqual(c_c["被引用"], ["[[Mathmap/知识点/知识点A.md]]"])
            c_d = get_yaml_map((vault / "Mathmap/概念或公式/概念D.md").read_text(encoding="utf-8"))
            self.assertNotIn("被引用", c_d)

            # Opt-in include_concept_ownership=True still works when explicitly requested
            opt_in_plan = run_backlink_sync(vault, mode="layered", include_concept_ownership=True, apply=False)
            self.assertGreater(opt_in_plan["files_to_update"], 0)

            # Verify 课时1 skips 被画布引用 (already has canvas property) and preserves contribution block
            l1_text = (vault / "Mathmap/知识串联/人教A/第二章/课时1.md").read_text(encoding="utf-8")
            self.assertNotIn("被画布引用", get_yaml_map(l1_text))
            self.assertIn("<!-- BEGIN mathmap-knowledge-contribution:test -->", l1_text)

            # 3. Cycle-free idempotence: 2nd run MUST report 0 files_to_update, and 知识点A must NOT receive 概念C in 被引用!
            repeat = run_backlink_sync(vault, mode="layered", apply=False)
            self.assertEqual(repeat["files_to_update"], 0)
            self.assertNotIn("[[Mathmap/概念或公式/概念C.md]]", kp_a["被引用"])

            # 4. Self-healing pruning: remove forward link from 知识点A -> 概念C and re-run
            kp_a_path = vault / "Mathmap/知识点/知识点A.md"
            kp_a_path.write_text(
                kp_a_path.read_text(encoding="utf-8").replace("[概念C](../概念或公式/概念C.md)", "概念C"),
                encoding="utf-8",
            )
            run_backlink_sync(vault, mode="layered", apply=True, backup_dir=vault / "Mathmap/.mathmap-linker/repairs/bl2/backup")
            c_c_after = get_yaml_map((vault / "Mathmap/概念或公式/概念C.md").read_text(encoding="utf-8"))
            self.assertNotIn("被引用", c_c_after)

    def test_scoped_sync_preserves_cross_folder_graph_and_typed_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = _build_link_vault(Path(tmp))
            # Scoped write to 概念或公式/ ONLY
            run_backlink_sync(
                vault,
                scopes=["Mathmap/概念或公式"],
                mode="layered",
                apply=True,
                backup_dir=vault / "Mathmap/.mathmap-linker/repairs/scoped/backup",
            )
            # 概念C receives cross-folder backlink from 知识点A, while 知识点A itself was untouched!
            self.assertEqual(
                get_yaml_map((vault / "Mathmap/概念或公式/概念C.md").read_text(encoding="utf-8"))["被引用"],
                ["[[Mathmap/知识点/知识点A.md]]"],
            )
            self.assertNotIn("被引用", get_yaml_map((vault / "Mathmap/知识点/知识点A.md").read_text(encoding="utf-8")))

            # Typed mode verifies `后续知识` inverse of `先修知识`
            run_backlink_sync(
                vault,
                mode="typed",
                apply=True,
                backup_dir=vault / "Mathmap/.mathmap-linker/repairs/typed/backup",
            )
            kp_b = get_yaml_map((vault / "Mathmap/知识点/知识点B.md").read_text(encoding="utf-8"))
            self.assertEqual(kp_b["后续知识"], ["[[Mathmap/知识点/知识点A.md]]"])
            self.assertEqual(kp_b["被知识点引用"], ["[[Mathmap/知识点/知识点A.md]]"])


if __name__ == "__main__":
    unittest.main()
