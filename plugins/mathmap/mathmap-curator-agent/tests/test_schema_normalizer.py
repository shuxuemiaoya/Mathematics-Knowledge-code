#!/usr/bin/env python3
"""Unit tests for Module 4 (mathmap-schema-normalizer: schema_audit.py & schema_normalizer.py)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import curator_core as cc
import link_audit as la
import schema_audit as sa
import schema_normalizer as sn


class ReviewedActivityLabelsTests(unittest.TestCase):
    def test_reviewed_label_supports_new_subject_columns(self):
        self.assertIsNone(sa.classify_problem_prefix("演示-场的分布", "原文", "演示")[0])
        self.assertIsNone(sa.classify_problem_prefix("资料研习-实验发现", "原文", "资料研习*")[0])
        self.assertEqual(sa.classify_problem_prefix("资料研习：实验发现", "原文", "资料研习")[0], "资料研习-实验发现")
        self.assertIsNotNone(sa.classify_problem_prefix("未审栏目-实验发现", "原文")[0])


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _build_fixture_vault(root: Path, include_collision: bool = False) -> Path:
    mm = root / "Mathmap"
    linker = mm / ".mathmap-linker"

    # 1. Exercise with 2 answers (preserving Q.answer_ids order) + 1 duplicate typo answer
    _write(
        mm / "习题/Q070000001120.md",
        """---
id: "Q070000001120"
kind: "question"
subject_code: "070"
chapter_classifications: ["c1"]
question_type_classifications: []
answer_ids: ["A070000000999", "A070000000125"]
knowledge_points: ["K11111111111111"]
knowledge_point_scopes: ["K11111111111111"]
相关知识点: ["[[Mathmap/知识点/直线的斜率.md]]"]
来源: ["测试教材"]
solution_status: "provided"
verified_corrections: ["manual-ok"]
---

求直线斜率。

![](%E8%A7%A3%E6%9E%90/A070000000999.md)

![](解析/A070000000125.md)
""",
    )
    _write(
        mm / "习题/解析/A070000000999.md",
        """---
id: "A070000000999"
kind: "answer"
subject_code: "070"
question_id: "Q070000001120"
来源: ["测试教材"]
---

解法一。
""",
    )
    _write(
        mm / "习题/解析/A070000000125.md",
        """---
id: "A070000000125"
kind: "answer"
subject_code: "070"
question_id: "Q070000001120"
来源: ["测试教材"]
---

解法二。
""",
    )
    # Duplicate typo answer file (stem != yaml id) -> must be flagged, NEVER overwritten
    _write(
        mm / "习题/解析/A07000000125.md",
        """---
id: "A070000000125"
kind: "answer"
subject_code: "070"
question_id: "Q070000001120"
来源: ["测试教材"]
---

重复错名副本。
""",
    )

    # 2. Knowledge points: one unprefixed with missing knowledge_number + v1 legacy keys + Module 3 backlinks
    _write(
        mm / "知识点/直线的斜率.md",
        """---
id: "K11111111111111"
kind: "knowledge"
title: "直线的斜率"
learning_objective: "理解直线斜率的定义。"
source_id: "old-v1"
source: "旧教材"
source_files: ["a.md"]
source_node_keys: ["n1"]
所属组织: ["[[Mathmap/组织层/测试册.md]]"]
来源: ["旧教材"]
verified_corrections: ["keep-me"]
被引用: ["[[Mathmap/知识串联/测试册/第一章/直线的斜率课时.md]]"]
被画布引用: ["[[Mathmap/canvas/四层/未加前缀画布.canvas]]"]
---

直线斜率定义正文，参考 [公式](../概念或公式/过两点的直线斜率公式.md)。
""",
    )
    _write(
        mm / "知识点/知识点-已规范知识点.md",
        """---
id: "K22222222222222"
kind: "knowledge"
title: "已规范知识点"
knowledge_number: 10
learning_objective: "保持不变。"
---

已规范正文。
""",
    )

    if include_collision:
        _write(
            mm / "知识点/等式的基本性质.md",
            """---
id: "K33333333333333"
kind: "knowledge"
title: "等式的基本性质"
knowledge_number: 11
learning_objective: "测试冲突。"
---

冲突文件 A。
""",
        )
        _write(
            mm / "知识点/知识点-等式的基本性质.md",
            """---
id: "K44444444444444"
kind: "knowledge"
title: "等式的基本性质"
knowledge_number: 12
learning_objective: "已存在目标。"
---

冲突文件 B。
""",
        )

    # 3. 小提示 & 约定与规定
    _write(
        mm / "小提示/坡度类比.md",
        """---
id: "T11111111111111"
kind: "tip"
title: "坡度类比"
类别: "直觉类比"
来源: ["测试教材"]
来源知识点: ["[[Mathmap/知识点/直线的斜率.md]]"]
---

上坡越陡，斜率越大。
""",
    )
    _write(
        mm / "约定与规定/默认两条直线不重合.md",
        """---
id: "R11111111111111"
kind: "convention"
title: "默认两条直线不重合"
类别: "几何约定"
来源: ["测试教材"]
来源知识点: ["[[Mathmap/知识点/直线的斜率.md]]"]
---

不特别说明时两条直线指不重合的两条直线。
""",
    )

    # 4. 概念或公式 (formula, concept, focus subdir, and kind mismatch anomaly)
    _write(
        mm / "概念或公式/过两点的直线斜率公式.md",
        """---
id: "C11111111111111"
kind: "concept_formula"
title: "过两点的直线斜率公式"
来源: ["测试教材"]
---

$$k = \\frac{y_2 - y_1}{x_2 - x_1}$$
""",
    )
    _write(
        mm / "概念或公式/直线的倾斜角.md",
        """---
id: "C22222222222222"
kind: "concept_formula"
title: "直线的倾斜角"
来源: ["测试教材"]
---

直线向上的方向与 $x$ 轴正方向所成的角叫做直线的倾斜角。
""",
    )
    _write(
        mm / "概念或公式/重点/重点-直线的斜率.md",
        """---
id: "H11111111111111"
kind: "focus"
title: "直线的斜率"
knowledge_id: "K11111111111111"
知识点: "[[Mathmap/知识点/直线的斜率.md]]"
---

核心结论。
""",
    )
    _write(
        mm / "概念或公式/错放的知识点.md",
        """---
id: "K99999999999999"
kind: "knowledge"
title: "错放的知识点"
knowledge_number: 99
learning_objective: "异常测试。"
来源: ["测试教材"]
---

异常正文。
""",
    )

    # 5. 问题袋 (already compliant, colon separator, callout body, first-line tag, prose-only + v1 keys + curated 相关知识点)
    _write(
        mm / "问题袋/思考-已有前缀问题.md",
        """---
id: "P11111111111111"
kind: "problem"
title: "已有前缀问题"
引出知识点: []
来源: ["测试教材"]
相关知识点: ["[[Mathmap/知识点/直线的斜率.md]]"]
---

已有前缀正文。
""",
    )
    _write(
        mm / "问题袋/思考·交流：数位交换规律.md",
        """---
id: "P22222222222222"
kind: "problem"
title: "思考·交流：数位交换规律"
source_id: "v1"
source: "旧版"
source_files: ["x.md"]
source_node_keys: ["k1"]
所属组织: ["[[Mathmap/组织层/测试册.md]]"]
相关知识组织: ["[[Mathmap/组织层/测试册.md]]"]
canvas: ["[[Mathmap/canvas/四层/未加前缀画布.canvas]]"]
来源: ["北师大版初中数学·七年级上册"]
---

> [!question] 思考·交流
> 交换十位与个位后有什么规律？
""",
    )
    _write(
        mm / "问题袋/两位数求和规律.md",
        """---
id: "P33333333333333"
kind: "problem"
title: "两位数求和规律"
引出知识点: ["[[Mathmap/知识点/直线的斜率.md]]"]
来源: ["北师大版初中数学·七年级上册"]
---

> [!question] 尝试·思考
> 请试着计算几个两位数。
""",
    )
    _write(
        mm / "问题袋/倾斜角与斜率关系.md",
        """---
id: "P44444444444444"
kind: "problem"
title: "倾斜角与斜率关系"
引出知识点: ["[[Mathmap/知识点/直线的斜率.md]]"]
来源: ["人教A版"]
---

探究
当倾斜角增大时，斜率如何变化？
""",
    )
    _write(
        mm / "问题袋/无栏目背景故事.md",
        """---
id: "P55555555555555"
kind: "problem"
title: "无栏目背景故事"
引出知识点: []
来源: ["人教A版"]
---

滑梯的陡峭程度可以用什么量来刻画？
""",
    )

    # 6. Protected tree containers: 知识串联 (lesson-unit missing knowledge_ids) & 题型
    _write(
        mm / "组织层/测试册.md",
        """---
id: "org-1"
title: "测试册"
---

- [[Mathmap/知识串联/测试册/第一章/直线的斜率课时.md]]
""",
    )
    _write(
        mm / "知识串联/测试册/第一章/直线的斜率课时.md",
        """---
id: "test:unit:K11111111111111"
node_type: "organizer"
view: "knowledge"
organizer_role: "lesson-unit"
system_id: "test"
source_id: "test"
source: "测试教材"
source_file: "a.md"
source_organizer_key: "s1"
parent_source_key: "p1"
knowledge_id: "K11111111111111"
title: "直线的斜率课时"
learning_objective: "掌握斜率。"
所属组织: ["[[Mathmap/组织层/测试册.md]]"]
相关练习组织: ["[[Mathmap/题型/按章节分类/测试册/第一章/习题2.1.md]]"]
相关练习组织（范围关联）: []
canvas: ["[[Mathmap/canvas/四层/未加前缀画布.canvas]]"]
被引用: ["[[Mathmap/组织层/测试册.md]]"]
---
# 直线的斜率课时

![](../../../问题袋/思考·交流：数位交换规律.md)
![](../../../问题袋/两位数求和规律.md)
![](../../../知识点/直线的斜率.md)
![](../../../知识点/知识点-已规范知识点.md)
![](../../../小提示/坡度类比.md)
![](../../../约定与规定/默认两条直线不重合.md)

参见 [[直线的倾斜角|倾斜角概念]] 与 [[Mathmap/概念或公式/过两点的直线斜率公式#推导]]。

<!-- BEGIN mathmap-knowledge-contribution:ext-1 -->
## 外部补充
参考 [斜率](../../../知识点/直线的斜率.md)
<!-- END mathmap-knowledge-contribution:ext-1 -->
""",
    )
    _write(
        mm / "题型/按章节分类/测试册/第一章/习题2.1.md",
        """---
id: "ex-tree-1"
title: "习题2.1"
---

![](../../../../习题/Q070000001120.md)
""",
    )

    # 7. Canvases: root mathmap.canvas (protected) + unprefixed L4 canvas
    _write(
        mm / "mathmap.canvas",
        json.dumps(
            {
                "nodes": [
                    {
                        "id": "n1",
                        "type": "file",
                        "file": "Mathmap/canvas/四层/未加前缀画布.canvas",
                        "x": 0,
                        "y": 0,
                        "width": 300,
                        "height": 100,
                    }
                ],
                "edges": [],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    _write(
        mm / "canvas/四层/未加前缀画布.canvas",
        json.dumps(
            {
                "nodes": [
                    {
                        "id": "k1",
                        "type": "file",
                        "file": "Mathmap/知识点/直线的斜率.md",
                        "mathmap_file": "Mathmap/知识点/直线的斜率.md",
                        "x": 0,
                        "y": 0,
                        "width": 300,
                        "height": 100,
                    },
                    {
                        "id": "c1",
                        "type": "file",
                        "file": "Mathmap/概念或公式/过两点的直线斜率公式.md",
                        "x": 0,
                        "y": 200,
                        "width": 300,
                        "height": 100,
                    },
                    {
                        "id": "t1",
                        "type": "text",
                        "text": "重点提示：[[Mathmap/小提示/坡度类比.md]]",
                        "x": 400,
                        "y": 0,
                        "width": 300,
                        "height": 100,
                    },
                ],
                "edges": [],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )

    # 8. .mathmap-linker/ ledgers, concept-ownership, article-reviews, contributions, registries
    _write(
        linker / "exercise-number-ledger.json",
        json.dumps(
            {
                "version": 1,
                "subjects": {"070": {"next_answer": 1000, "next_question": 1200}},
                "assignments": {
                    "answer:test:1": {"id": "A070000000999", "kind": "answer", "status": "active", "subject_code": "070"},
                    "answer:test:2": {"id": "A070000000125", "kind": "answer", "status": "active", "subject_code": "070"},
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    _write(
        linker / "knowledge-number-ledger.json",
        json.dumps(
            {
                "version": 1,
                "next_number": 50,
                "assignments": {"K22222222222222": {"number": 10, "status": "active"}},
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    _write(
        linker / "concept-ownership/K11111111111111.json",
        json.dumps(
            {
                "knowledge_id": "K11111111111111",
                "concepts": [
                    {
                        "id": "C11111111111111",
                        "title": "过两点的直线斜率公式",
                        "path": "Mathmap/概念或公式/过两点的直线斜率公式.md",
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    _write(
        linker / "article-reviews/K11111111111111.json",
        json.dumps(
            {
                "knowledge_id": "K11111111111111",
                "focus": {
                    "id": "H11111111111111",
                    "title": "直线的斜率",
                    "path": "Mathmap/概念或公式/重点/重点-直线的斜率.md",
                },
                "concepts": [
                    {
                        "id": "C22222222222222",
                        "title": "直线的倾斜角",
                        "path": "Mathmap/概念或公式/直线的倾斜角.md",
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )

    # Compute real pre-hashes for import-registry, canvas-registry, knowledge-contributions
    lesson_rel = "Mathmap/知识串联/测试册/第一章/直线的斜率课时.md"
    lesson_text = (root / lesson_rel).read_text(encoding="utf-8")
    base_text = cc.CONTRIB_BLOCK_RE.sub("", lesson_text).rstrip() + "\n"
    _write(
        linker / "knowledge-contributions.json",
        json.dumps(
            {
                "version": 1,
                "pages": {
                    lesson_rel: {
                        "base": base_text,
                        "base_sha256": cc.sha256_text(base_text),
                        "rendered_sha256": cc.sha256_text(lesson_text),
                        "contributions": {
                            "ext-1": {"markdown": "\n## 外部补充\n参考 [斜率](../../../知识点/直线的斜率.md)\n"}
                        },
                    }
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    canvas_vrel = "Mathmap/canvas/四层/未加前缀画布.canvas"
    _write(
        linker / "canvas-registry.json",
        json.dumps(
            {"version": 1, "files": {canvas_vrel: cc.sha256_file(root / canvas_vrel)}},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    _write(
        linker / "source-canvas-registry.json",
        json.dumps(
            {"version": 1, "sources": {"test": {"canvas_map": {"s1": canvas_vrel}}}},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    kp_vrel = "Mathmap/知识点/直线的斜率.md"
    _write(
        linker / "import-registry.json",
        json.dumps(
            {
                "version": 1,
                "files": {
                    kp_vrel: cc.sha256_file(root / kp_vrel),
                    lesson_rel: cc.sha256_file(root / lesson_rel),
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )

    return root


class TestSchemaNormalizer(unittest.TestCase):
    def test_audit_detects_anomalies_and_source_prefixes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = _build_fixture_vault(Path(td), include_collision=True)
            report = sa.audit_vault_schema(vault)

            # Collision detected
            self.assertEqual(report["summary"]["collision_count"], 1)
            self.assertEqual(report["collisions"][0]["destination"], "知识点/知识点-等式的基本性质.md")

            # Duplicate typo answer detected & never in planned renames
            self.assertEqual(len(report["anomalies"]["answers"]), 1)
            self.assertEqual(report["anomalies"]["answers"][0]["rel"], "习题/解析/A07000000125.md")

            # Kind mismatch inside 概念或公式 detected
            self.assertEqual(len(report["anomalies"]["atoms"]), 1)
            self.assertEqual(report["anomalies"]["atoms"][0]["rel"], "概念或公式/错放的知识点.md")

            rmap = {r["old_rel"]: r["new_rel"] for r in report["planned_renames"]}
            # Answers ordered by Q.answer_ids (`A070000000999` is -01, `A070000000125` is -02)
            self.assertEqual(rmap["习题/解析/A070000000999.md"], "习题/解析/A070000001120-01.md")
            self.assertEqual(rmap["习题/解析/A070000000125.md"], "习题/解析/A070000001120-02.md")

            # Source-derived problem prefixes without double-prefixing
            self.assertNotIn("问题袋/思考-已有前缀问题.md", rmap)
            self.assertEqual(rmap["问题袋/思考·交流：数位交换规律.md"], "问题袋/思考·交流-数位交换规律.md")
            self.assertEqual(rmap["问题袋/两位数求和规律.md"], "问题袋/尝试·思考-两位数求和规律.md")
            self.assertEqual(rmap["问题袋/倾斜角与斜率关系.md"], "问题袋/探究-倾斜角与斜率关系.md")

            # Tree-named containers & root mathmap.canvas are NEVER renamed
            self.assertNotIn("mathmap.canvas", rmap)
            self.assertNotIn("题型/按章节分类/测试册/第一章/习题2.1.md", rmap)
            self.assertNotIn("知识串联/测试册/第一章/直线的斜率课时.md", rmap)
            self.assertEqual(rmap["canvas/四层/未加前缀画布.canvas"], "canvas/四层/canvas-未加前缀画布.canvas")

    def test_collision_blocks_apply_and_zero_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = _build_fixture_vault(Path(td), include_collision=True)
            res = sn.run_normalizer(
                vault,
                apply=True,
                backup_dir=vault / "Mathmap/.mathmap-linker/repairs/t1/backup",
                sync_registry=True,
            )
            self.assertEqual(res["status"], "blocked_by_collisions")
            # Target untouched
            self.assertTrue((vault / "Mathmap/知识点/等式的基本性质.md").is_file())
            self.assertIn("冲突文件 B", (vault / "Mathmap/知识点/知识点-等式的基本性质.md").read_text(encoding="utf-8"))

    def test_only_properties_strictly_isolates_module3_backlinks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = _build_fixture_vault(Path(td), include_collision=False)
            kp_path = vault / "Mathmap/知识点/直线的斜率.md"
            orig_lines = kp_path.read_text(encoding="utf-8").splitlines()
            orig_backlinks = [ln for ln in orig_lines if ln.startswith(("被引用:", "被画布引用:"))]

            # Dry-run must NOT consume knowledge-number-ledger.json
            dry = sn.run_normalizer(vault, do_answers=False, do_atoms=False, do_properties=True, apply=False)
            self.assertEqual(dry["status"], "dry_run_ok")
            kn_before = json.loads((vault / "Mathmap/.mathmap-linker/knowledge-number-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(kn_before["next_number"], 50)

            # Apply --only-properties
            res = sn.run_normalizer(
                vault,
                do_answers=False,
                do_atoms=False,
                do_properties=True,
                apply=True,
                backup_dir=vault / "Mathmap/.mathmap-linker/repairs/prop-only/backup",
                sync_registry=True,
            )
            self.assertEqual(res["status"], "applied")

            new_text = kp_path.read_text(encoding="utf-8")
            ym = cc.get_yaml_map(new_text)
            # Backfilled knowledge_number = 50 and removed legacy v1 keys
            self.assertEqual(ym["knowledge_number"], 50)
            self.assertEqual(ym["verified_corrections"], ["keep-me"])
            for fk in ("source_id", "source", "source_files", "source_node_keys", "所属组织", "来源"):
                self.assertNotIn(fk, ym)

            # Module 3 managed backlink lines MUST be byte-for-byte identical at bottom of frontmatter
            fm, _ = cc.split_frontmatter(new_text)
            assert fm is not None
            blocks = cc.parse_yaml_blocks(fm)
            keys = [k for k, _ in blocks if k]
            self.assertEqual(keys[-2:], ["被引用", "被画布引用"])
            new_backlinks = [raw for k, raw in blocks if k in ("被引用", "被画布引用")]
            self.assertEqual(new_backlinks, orig_backlinks)

            # Curated `相关知识点` in 问题袋 preserved; missing `引出知识点` backfilled
            p1 = cc.get_yaml_map((vault / "Mathmap/问题袋/思考-已有前缀问题.md").read_text(encoding="utf-8"))
            self.assertIn("相关知识点", p1)
            p2 = cc.get_yaml_map((vault / "Mathmap/问题袋/思考·交流：数位交换规律.md").read_text(encoding="utf-8"))
            self.assertEqual(p2["引出知识点"], [])
            for fk in ("source_id", "source", "source_files", "source_node_keys", "所属组织", "相关知识组织", "canvas"):
                self.assertNotIn(fk, p2)

            # Lesson knowledge_ids backfilled cleanly
            lesson_ym = cc.get_yaml_map(
                (vault / "Mathmap/知识串联/测试册/第一章/直线的斜率课时.md").read_text(encoding="utf-8")
            )
            self.assertEqual(lesson_ym["knowledge_ids"], ["K11111111111111", "K22222222222222"])

            # Ledger updated append-only
            kn_after = json.loads((vault / "Mathmap/.mathmap-linker/knowledge-number-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(kn_after["next_number"], 51)
            self.assertEqual(kn_after["assignments"]["K11111111111111"]["number"], 50)

            # Repeat dry-run must be strictly zero-change idempotent
            repeat = sn.run_normalizer(vault, do_answers=False, do_atoms=False, do_properties=True, apply=False)
            self.assertEqual(repeat["summary"]["total_md_writes"], 0)

    def test_full_apply_renames_links_canvases_registries_and_idempotence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = _build_fixture_vault(Path(td), include_collision=False)
            overrides = {
                "问题袋/无栏目背景故事.md": "情境引入-",
                "概念或公式/错放的知识点.md": "概念-",
            }
            backup = vault / "Mathmap/.mathmap-linker/repairs/full-norm/backup"
            res = sn.run_normalizer(
                vault,
                prefix_overrides=overrides,
                apply=True,
                backup_dir=backup,
                sync_registry=True,
            )
            self.assertEqual(res["status"], "applied")

            mm = vault / "Mathmap"
            # Verify answer renames & Q sync
            self.assertTrue((mm / "习题/解析/A070000001120-01.md").is_file())
            self.assertTrue((mm / "习题/解析/A070000001120-02.md").is_file())
            self.assertFalse((mm / "习题/解析/A070000000999.md").is_file())
            self.assertFalse((mm / "习题/解析/A070000000125.md").is_file())
            # Duplicate typo file untouched (never silently deleted)
            self.assertTrue((mm / "习题/解析/A07000000125.md").is_file())

            a1_ym = cc.get_yaml_map((mm / "习题/解析/A070000001120-01.md").read_text(encoding="utf-8"))
            self.assertEqual(a1_ym["id"], "A070000001120-01")

            q_text = (mm / "习题/Q070000001120.md").read_text(encoding="utf-8")
            q_ym = cc.get_yaml_map(q_text)
            self.assertEqual(q_ym["answer_ids"], ["A070000001120-01", "A070000001120-02"])
            self.assertEqual(q_ym["相关知识点"], ["[[Mathmap/知识点/知识点-直线的斜率.md]]"])
            # Both encoded and raw embed styles preserved!
            self.assertIn("![](%E8%A7%A3%E6%9E%90/A070000001120-01.md)", q_text)
            self.assertIn("![](解析/A070000001120-02.md)", q_text)

            # Verify atom prefixes + override
            self.assertTrue((mm / "知识点/知识点-直线的斜率.md").is_file())
            self.assertTrue((mm / "小提示/小提示-坡度类比.md").is_file())
            self.assertTrue((mm / "约定与规定/约定-默认两条直线不重合.md").is_file())
            self.assertTrue((mm / "概念或公式/公式-过两点的直线斜率公式.md").is_file())
            self.assertTrue((mm / "概念或公式/概念-直线的倾斜角.md").is_file())
            self.assertTrue((mm / "问题袋/思考·交流-数位交换规律.md").is_file())
            self.assertTrue((mm / "问题袋/尝试·思考-两位数求和规律.md").is_file())
            self.assertTrue((mm / "问题袋/探究-倾斜角与斜率关系.md").is_file())
            self.assertTrue((mm / "问题袋/情境引入-无栏目背景故事.md").is_file())
            self.assertTrue((mm / "canvas/四层/canvas-未加前缀画布.canvas").is_file())
            self.assertTrue((mm / "mathmap.canvas").is_file())

            # Verify lesson links, wikilinks (shortest-path + alias + anchor), and contribution block preserved
            lesson_text = (mm / "知识串联/测试册/第一章/直线的斜率课时.md").read_text(encoding="utf-8")
            self.assertIn("![](../../../问题袋/思考·交流-数位交换规律.md)", lesson_text)
            self.assertIn("![](../../../知识点/知识点-直线的斜率.md)", lesson_text)
            self.assertIn("[[概念-直线的倾斜角|倾斜角概念]]", lesson_text)
            self.assertIn("[[Mathmap/概念或公式/公式-过两点的直线斜率公式#推导]]", lesson_text)
            self.assertIn("<!-- BEGIN mathmap-knowledge-contribution:ext-1 -->", lesson_text)
            self.assertIn("[斜率](../../../知识点/知识点-直线的斜率.md)", lesson_text)

            # Verify Canvas rewrites (file, mathmap_file, text, and master canvas link)
            master = json.loads((mm / "mathmap.canvas").read_text(encoding="utf-8"))
            self.assertEqual(master["nodes"][0]["file"], "Mathmap/canvas/四层/canvas-未加前缀画布.canvas")
            l4 = json.loads((mm / "canvas/四层/canvas-未加前缀画布.canvas").read_text(encoding="utf-8"))
            self.assertEqual(l4["nodes"][0]["file"], "Mathmap/知识点/知识点-直线的斜率.md")
            self.assertEqual(l4["nodes"][0]["mathmap_file"], "Mathmap/知识点/知识点-直线的斜率.md")
            self.assertEqual(l4["nodes"][1]["file"], "Mathmap/概念或公式/公式-过两点的直线斜率公式.md")
            self.assertIn("[[Mathmap/小提示/小提示-坡度类比.md]]", l4["nodes"][2]["text"])

            # Verify ALL .mathmap-linker/ metadata synced
            ex_ledger = json.loads((mm / ".mathmap-linker/exercise-number-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(ex_ledger["subjects"]["070"]["next_answer"], 1000)
            self.assertEqual(ex_ledger["id_redirects"]["A070000000999"], "A070000001120-01")
            self.assertEqual(ex_ledger["assignments"]["answer:test:1"]["id"], "A070000001120-01")
            self.assertEqual(ex_ledger["assignments"]["answer:test:1"]["legacy_id"], "A070000000999")

            co = json.loads((mm / ".mathmap-linker/concept-ownership/K11111111111111.json").read_text(encoding="utf-8"))
            self.assertEqual(co["concepts"][0]["path"], "Mathmap/概念或公式/公式-过两点的直线斜率公式.md")

            ar = json.loads((mm / ".mathmap-linker/article-reviews/K11111111111111.json").read_text(encoding="utf-8"))
            self.assertEqual(ar["concepts"][0]["path"], "Mathmap/概念或公式/概念-直线的倾斜角.md")

            ireg = json.loads((mm / ".mathmap-linker/import-registry.json").read_text(encoding="utf-8"))
            self.assertNotIn("Mathmap/知识点/直线的斜率.md", ireg["files"])
            new_kp_vrel = "Mathmap/知识点/知识点-直线的斜率.md"
            self.assertEqual(ireg["files"][new_kp_vrel], cc.sha256_file(vault / new_kp_vrel))

            creg = json.loads((mm / ".mathmap-linker/canvas-registry.json").read_text(encoding="utf-8"))
            new_cv_vrel = "Mathmap/canvas/四层/canvas-未加前缀画布.canvas"
            self.assertEqual(creg["files"][new_cv_vrel], cc.sha256_file(vault / new_cv_vrel))

            scr = json.loads((mm / ".mathmap-linker/source-canvas-registry.json").read_text(encoding="utf-8"))
            self.assertEqual(scr["sources"]["test"]["canvas_map"]["s1"], new_cv_vrel)

            # Verify rename-map.json persisted
            self.assertTrue((backup.parent / "rename-map.json").is_file())

            # Verify ZERO broken links across the entire vault (ignoring the heading anchor test `#推导`)
            link_report = la.run_link_audit(vault)
            self.assertEqual(link_report["broken_link_count"], 0)

            # Verify strict idempotence on repeat dry-run
            repeat = sn.run_normalizer(vault, apply=False)
            self.assertEqual(repeat["summary"]["renames_executed"], 0)
            self.assertEqual(repeat["summary"]["property_files_updated"], 0)
            self.assertEqual(repeat["summary"]["total_md_writes"], 0)
            self.assertEqual(repeat["summary"]["total_canvas_writes"], 0)

    def test_rollback_restores_all_files_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = _build_fixture_vault(Path(td), include_collision=False)
            orig_kp = vault / "Mathmap/知识点/直线的斜率.md"
            orig_bytes = orig_kp.read_bytes()

            with mock.patch.object(sn, "_sync_all_metadata", side_effect=RuntimeError("boom")):
                with self.assertRaises(RuntimeError):
                    sn.run_normalizer(
                        vault,
                        apply=True,
                        backup_dir=vault / "Mathmap/.mathmap-linker/repairs/fail/backup",
                        sync_registry=True,
                    )

            # Old file restored byte-for-byte; new file removed
            self.assertTrue(orig_kp.is_file())
            self.assertEqual(orig_kp.read_bytes(), orig_bytes)
            self.assertFalse((vault / "Mathmap/知识点/知识点-直线的斜率.md").exists())
            self.assertTrue((vault / "Mathmap/习题/解析/A070000000999.md").is_file())
            self.assertFalse((vault / "Mathmap/习题/解析/A070000001120-01.md").exists())

    def test_global_miaomathmap_canvas_is_whitelisted_without_canvas_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault = _build_fixture_vault(Path(td), include_collision=False)
            master = vault / "Mathmap/canvas/miaomathmap.canvas"
            master.parent.mkdir(parents=True, exist_ok=True)
            master.write_text('{"nodes":[],"edges":[]}\n', encoding="utf-8")
            report = sa.audit_vault_schema(vault)
            rmap = {r["old_rel"]: r["new_rel"] for r in report["planned_renames"]}
            self.assertNotIn("canvas/miaomathmap.canvas", rmap)

    def test_native_source_activity_prefixes_remain_compliant(self) -> None:
        for prefix in ["阅读与思考", "文献阅读与数学写作"]:
            self.assertEqual(sa.classify_problem_prefix(prefix + "-原生活动", "活动正文。")[2], "already_compliant")

    def _schema_binding_fixture(self, root: Path):
        _build_fixture_vault(root, include_collision=False)
        mm = root / "Mathmap"
        old = mm / "知识点/直线的斜率.md"
        review = mm / ".mathmap-linker/article-reviews/K11111111111111.json"
        data = json.loads(review.read_text(encoding="utf-8"))
        data["kp_file"] = "Mathmap/知识点/直线的斜率.md"
        data["article_sha256"] = cc.sha256_text(cc.split_frontmatter(old.read_text(encoding="utf-8"))[1].strip())
        review.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        co = mm / ".mathmap-linker/concept-ownership/K11111111111111.json"
        data = json.loads(co.read_text(encoding="utf-8"))
        data["knowledge_path"] = "Mathmap/知识点/直线的斜率.md"
        co.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return root, old, review, co

    def test_schema_renames_refresh_only_mechanically_bound_review_hashes_and_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, old, review, co = self._schema_binding_fixture(Path(td))
            before_hash = json.loads(review.read_text(encoding="utf-8"))["article_sha256"]
            result = sn.run_normalizer(
                root,
                do_answers=False,
                do_properties=False,
                do_atoms=True,
                apply=True,
                backup_dir=root / "backup",
                sync_registry=True,
            )
            self.assertEqual(result["status"], "applied")
            new = root / "Mathmap/知识点/知识点-直线的斜率.md"
            article = json.loads(review.read_text(encoding="utf-8"))
            self.assertEqual(article["kp_file"], "Mathmap/知识点/知识点-直线的斜率.md")
            self.assertEqual(article["article_sha256"], cc.sha256_text(cc.split_frontmatter(new.read_text(encoding="utf-8"))[1].strip()))
            self.assertNotEqual(article["article_sha256"], before_hash)
            self.assertEqual(json.loads(co.read_text(encoding="utf-8"))["knowledge_path"], article["kp_file"])

    def test_schema_review_hash_or_registered_body_drift_refuses_refresh_and_rolls_back(self) -> None:
        for drift in ["article", "body"]:
            with self.subTest(drift=drift):
                with tempfile.TemporaryDirectory() as td:
                    root, old, review, _ = self._schema_binding_fixture(Path(td))
                    if drift == "article":
                        data = json.loads(review.read_text(encoding="utf-8"))
                        data["article_sha256"] = "unreviewed"
                        review.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                    else:
                        old.write_text(old.read_text(encoding="utf-8") + "\n未登记教师批注。\n", encoding="utf-8")
                    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "Mathmap").rglob("*") if p.is_file()}
                    with self.assertRaises(ValueError):
                        sn.run_normalizer(root, apply=True, backup_dir=root / "backup", sync_registry=True)
                    after = {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "Mathmap").rglob("*") if p.is_file()}
                    self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
