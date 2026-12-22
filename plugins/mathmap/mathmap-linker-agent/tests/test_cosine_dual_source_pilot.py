#!/usr/bin/env python3
"""Dual-source cosine-theorem pilot, reverse-order equivalence, two-solution isolation,
arithmetic-mean counterexample, and legacy K migration preview tests."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

LINKER_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PLUGINS = Path(__file__).resolve().parents[2]
CURATOR_SCRIPTS = PLUGINS / "mathmap-curator-agent/scripts"
WIKI_SCRIPTS = Path(__file__).resolve().parents[1] / "skills/mathmap-wiki/scripts"
for p in (LINKER_SCRIPTS, PLUGINS, CURATOR_SCRIPTS, WIKI_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from explanation_projection import CATALOG, digest, encoded, get_yaml_map
from knowledge_number_ledger import LEDGER
from link_audit import run_link_audit
from mathmap_wiki import compile_graph, warehouse
from source_explanation_inventory import build_inventory
from source_explanations import ExplanationPlan, audit


RENJIAO_COSINE_SRC = """---
local_id: "LK_ch6c_cosine_theorem"
kind: "knowledge"
title: "余弦定理"
learning_objective: "理解余弦定理的文字表述与公式形式，能根据已知两边及其夹角直接求第三边。"
---

于是，我们得到了三角形中边角关系的一个重要定理：

三角形中任何一边的平方，等于其他两边平方的和减去这两边与它们夹角的余弦的积的两倍. 即

$$
a^2 = b^2 + c^2 - 2bc\\cos A,
$$

利用余弦定理，我们可以从三角形已知的两边及其夹角直接求出第三边.
"""

JIAOCAIBANG_COSINE_SRC = """---
local_id: "LK0e0f8ab01dbd8c"
kind: "knowledge"
title: "余弦定理"
section: "6.4.3 余弦定理、正弦定理"
---

<table><tr><td>文字表述</td><td>三角形中任何一边的平方,等于其他两边平方的和减去这两边与它们夹角的余弦的积的两倍.</td></tr><tr><td>推论</td><td>$\\cos A = \\frac{b^2+c^2-a^2}{2bc}$</td></tr></table>

## 对余弦定理的理解

1. 余弦定理对任意的三角形都成立.

3. 余弦定理的推论是余弦定理的第二种形式,适用于已知三角形三边求其内角的问题. 根据角的余弦值符号还可以判断所求角是锐角还是钝角.

4. 余弦定理的常见变式: $a^2 + b^2 - c^2 = 2ab\\cos C$.
"""

JIAOCAIBANG_MEAN_SRC = """---
local_id: "LK687671bdf8780a"
kind: "knowledge"
title: "平均数和方差的计算方法"
section: "9.2.2 总体百分位数的估计"
---

## 1 平均数的计算方法

(1) 定义法: 当所给数据 $x_1, x_2, \\cdots, x_n$ 比较小, 且比较分散时, 一般选用公式 $\\bar{x} = \\frac{1}{n} \\sum_{i=1}^{n} x_i$ 来计算.
"""

XUANBI2_ARITH_MEAN_SRC = """---
local_id: "LK2_arith_mean"
kind: "knowledge"
title: "等差中项"
learning_objective: "由两个端点计算它们的等差中项。"
---

由三个数 $a, A, b$ 组成的等差数列可以看成是最简单的等差数列。这时，$A$ 叫做 $a$ 与 $b$ 的等差中项（arithmetic mean）。根据等差数列的定义可以知道，$2A = a + b$ 。
"""

ANSWER_1_TEXT = """---
id: "A070000005771-01"
kind: "answer"
---

> [!faq]- 教材帮典例解析
> 解析▶由余弦定理的推论知 $\\cos B = \\frac{a^2 + c^2 - b^2}{2ac} = \\frac{\\sqrt{3}}{2}$，故 $B = \\frac{\\pi}{6}$ 。
"""

ANSWER_2_TEXT = """---
id: "A070000005771-02"
kind: "answer"
---

> [!faq]- 向量法另解
> 另解▶用向量数量积展开 $\\vec{b} = \\vec{a} - \\vec{c}$ 两边平方直接推导。
"""

RENJIAO_VECTOR_DERIV_SRC = """---
local_id: "LK_ch6c_vector_deriv"
kind: "knowledge"
title: "余弦定理的向量推导"
---

用向量数量积将 $\\vec{c} = \\vec{a} - \\vec{b}$ 两边平方，可推导出余弦定理。
"""


class CosineDualSourcePilotTests(unittest.TestCase):
    def _build_shadow_vault(self, root: Path):
        vault = root / "vault"
        mathmap = vault / "Mathmap"
        rj_src = root / "src_renjiao"
        jcb_src = root / "src_jiaocaibang"
        xb2_src = root / "src_xuanbi2"
        for d in (
            mathmap / "知识点",
            mathmap / "知识串联/人教A-必修第二册/第六章 平面向量及其应用/6.4 平面向量的应用",
            mathmap / "组织层/教材帮-必修第二册",
            mathmap / "习题/解析",
            mathmap / "canvas",
            mathmap / ".mathmap-linker",
            rj_src / "知识点",
            jcb_src / "knowledge_atoms/知识点",
            xb2_src / "知识点",
        ):
            d.mkdir(parents=True, exist_ok=True)

        # Formal existing Ks (matching production IDs & numbers) + manual annotation
        k_cosine = "知识点/知识点-余弦定理.md"
        k_cor = "知识点/知识点-余弦定理的推论.md"
        k_vec = "知识点/知识点-余弦定理的向量推导.md"
        (mathmap / k_cosine).write_text(
            '---\nid: "Kefadcd30f7f02f"\nkind: "knowledge"\ntitle: "余弦定理"\nknowledge_number: 194\n'
            'learning_objective: "理解余弦定理的文字表述与公式形式，能根据已知两边及其夹角直接求第三边。"\n---\n\n'
            "手写批注：保留原有总图节点与人工心得。\n",
            encoding="utf-8",
        )
        (mathmap / k_cor).write_text(
            '---\nid: "K6cca704effc7c9"\nkind: "knowledge"\ntitle: "余弦定理的推论"\nknowledge_number: 195\n'
            'learning_objective: "掌握余弦定理推论公式，能由三角形三边直接计算三个内角的余弦值。"\n---\n\n'
            "由余弦定理可变形得到由三边求角的推论。\n",
            encoding="utf-8",
        )
        (mathmap / k_vec).write_text(
            '---\nid: "K700247059a2da2"\nkind: "knowledge"\ntitle: "余弦定理的向量推导"\nknowledge_number: 193\n'
            'learning_objective: "运用向量数量积推导余弦定理。"\n---\n\n'
            "通过向量减法与数量积推导余弦定理。\n",
            encoding="utf-8",
        )

        # Knowledge number ledger pre-populated with 193, 194, 195
        ledger = {
            "version": 1,
            "next_number": 196,
            "assignments": {
                "K700247059a2da2": {"number": 193, "status": "active"},
                "Kefadcd30f7f02f": {"number": 194, "status": "active"},
                "K6cca704effc7c9": {"number": 195, "status": "active"},
            },
        }
        (mathmap / LEDGER).write_bytes(encoded(ledger))

        # Master canvas with a single K node 194 at preserved coordinates
        master_canvas = {
            "nodes": [
                {"id": "node-194", "type": "file", "file": "Mathmap/知识点/知识点-余弦定理.md", "x": 120, "y": 240, "width": 320, "height": 180}
            ],
            "edges": [],
        }
        (mathmap / "canvas/miaomathmap.canvas").write_bytes(encoded(master_canvas))

        # Lessons for both sources + two solutions for the same worked example
        rj_lesson = "知识串联/人教A-必修第二册/第六章 平面向量及其应用/6.4 平面向量的应用/6.4.3.1 余弦定理.md"
        jcb_lesson = "组织层/教材帮-必修第二册/6_4_3_余弦定理与正弦定理.md"
        ans1 = "习题/解析/A070000005771-01.md"
        ans2 = "习题/解析/A070000005771-02.md"
        rj_occ = "![](../../../../%E7%9F%A5%E8%AF%86%E7%82%B9/%E7%9F%A5%E8%AF%86%E7%82%B9-%E4%BD%99%E5%BC%A6%E5%AE%9A%E7%90%86.md)"
        jcb_occ = "![[Mathmap/知识点/知识点-余弦定理.md]]"
        (mathmap / rj_lesson).write_text(f"# 6.4.3.1 余弦定理\n\n### 余弦定理\n\n{rj_occ}\n", encoding="utf-8")
        (mathmap / jcb_lesson).write_text(f"# 6.4.3 余弦定理、正弦定理\n\n## 必备知识讲解\n{jcb_occ}\n", encoding="utf-8")
        (mathmap / ans1).write_text(ANSWER_1_TEXT, encoding="utf-8")
        (mathmap / ans2).write_text(ANSWER_2_TEXT, encoding="utf-8")

        # Write upstream source notes
        rj_cos_file = rj_src / "知识点/知识点-余弦定理.md"
        rj_vec_file = rj_src / "知识点/知识点-余弦定理的向量推导.md"
        jcb_cos_file = jcb_src / "knowledge_atoms/知识点/知识点-余弦定理.md"
        jcb_mean_file = jcb_src / "knowledge_atoms/知识点/知识点-平均数和方差的计算方法.md"
        xb2_mean_file = xb2_src / "知识点/知识点-等差中项.md"
        rj_cos_file.write_text(RENJIAO_COSINE_SRC, encoding="utf-8")
        rj_vec_file.write_text(RENJIAO_VECTOR_DERIV_SRC, encoding="utf-8")
        jcb_cos_file.write_text(JIAOCAIBANG_COSINE_SRC, encoding="utf-8")
        jcb_mean_file.write_text(JIAOCAIBANG_MEAN_SRC, encoding="utf-8")
        xb2_mean_file.write_text(XUANBI2_ARITH_MEAN_SRC, encoding="utf-8")

        rj_review = {
            "schema_version": "source-explanation-review/v1",
            "status": "passed",
            "subject": "math",
            "source_id": "rja-required-2",
            "source_label": "人教A版必修第二册",
            "source_root": str(rj_src),
            "entries": [
                {
                    "local_id": "LK_ch6c_cosine_theorem",
                    "file": "知识点/知识点-余弦定理.md",
                    "sha256": digest(rj_cos_file.read_bytes()),
                    "title": "余弦定理",
                    "chapter": "第六章 平面向量及其应用",
                    "focus": "定理表述与已知两边夹角求边",
                    "relations": [
                        {
                            "kind": "explains",
                            "target": k_cosine,
                            "target_id": "Kefadcd30f7f02f",
                            "reason": "学习目标、对象、条件与结论一致，直接表述余弦定理及求边用途",
                        }
                    ],
                    "lessons": [{"path": rj_lesson, "occurrence": rj_occ, "sha256": digest(rj_occ)}],
                    "answers": [],
                },
                {
                    "local_id": "LK_ch6c_vector_deriv",
                    "file": "知识点/知识点-余弦定理的向量推导.md",
                    "sha256": digest(rj_vec_file.read_bytes()),
                    "title": "余弦定理的向量推导",
                    "chapter": "第六章 平面向量及其应用",
                    "focus": "向量数量积推导路径",
                    "relations": [
                        {
                            "kind": "explains",
                            "target": k_vec,
                            "target_id": "K700247059a2da2",
                            "anchor": "vector-square",
                            "quote": "用向量数量积将 $\\vec{c} = \\vec{a} - \\vec{b}$ 两边平方，可推导出余弦定理。",
                            "reason": "向量推导保持独立 K 身份",
                        }
                    ],
                    "knowledge_relations": [
                        {
                            "kind": "derives",
                            "from": k_vec,
                            "from_id": "K700247059a2da2",
                            "to": k_cosine,
                            "to_id": "Kefadcd30f7f02f",
                            "quote": "用向量数量积将 $\\vec{c} = \\vec{a} - \\vec{b}$ 两边平方，可推导出余弦定理。",
                            "reason": "由向量数量积推导出余弦定理",
                        }
                    ],
                    "lessons": [],
                    "answers": [
                        {
                            "path": ans2,
                            "target": k_vec,
                            "quote": "另解▶用向量数量积展开",
                            "sha256": digest("另解▶用向量数量积展开"),
                            "anchor": "vector-square",
                            "reason": "解法二专有依赖向量数量积推导，不进入 K 公共先修或解法一",
                        }
                    ],
                },
            ],
        }

        jcb_review = {
            "schema_version": "source-explanation-review/v1",
            "status": "passed",
            "subject": "math",
            "source_id": "jiaocaibang-2026-b2",
            "source_label": "教材帮必修第二册",
            "source_root": str(jcb_src),
            "new_knowledge": [
                {
                    "target": "知识点/知识点-平均数和方差的计算方法.md",
                    "target_id": "Kstat_mean_var_001",
                    "title": "平均数和方差的计算方法",
                    "learning_objective": "掌握统计中样本平均数与方差的多种计算方法。",
                    "body": "统计中通过定义法、新数据法、频数法与频率法计算一组数据的平均数与方差。\n",
                    "reason": "统计计算学习目标独立于数列等差中项",
                }
            ],
            "entries": [
                {
                    "local_id": "LK0e0f8ab01dbd8c",
                    "file": "knowledge_atoms/知识点/知识点-余弦定理.md",
                    "sha256": digest(jcb_cos_file.read_bytes()),
                    "title": "余弦定理",
                    "chapter": "第六章 平面向量及其应用",
                    "focus": "公式选用、判角与常见变形",
                    "relations": [
                        {
                            "kind": "explains",
                            "target": k_cosine,
                            "target_id": "Kefadcd30f7f02f",
                            "reason": "全页主要讲解余弦定理并扩展判角与常见变形",
                        },
                        {
                            "kind": "applies",
                            "target": k_cor,
                            "target_id": "K6cca704effc7c9",
                            "anchor": "corollary-angles",
                            "quote": "3. 余弦定理的推论是余弦定理的第二种形式,适用于已知三角形三边求其内角的问题.",
                            "reason": "第3条明确讲解三边求角与判锐钝角，关联已有推论 K",
                        },
                    ],
                    "lessons": [{"path": jcb_lesson, "occurrence": jcb_occ, "sha256": digest(jcb_occ)}],
                    "answers": [
                        {
                            "path": ans1,
                            "target": k_cor,
                            "quote": "由余弦定理的推论知",
                            "sha256": digest("由余弦定理的推论知"),
                            "anchor": "corollary-angles",
                            "reason": "教材帮例1-2解答明确使用余弦定理推论求角B（原文答案标号差异已留痕保护）",
                        }
                    ],
                },
                {
                    "local_id": "LK687671bdf8780a",
                    "file": "knowledge_atoms/知识点/知识点-平均数和方差的计算方法.md",
                    "sha256": digest(jcb_mean_file.read_bytes()),
                    "title": "平均数和方差的计算方法",
                    "chapter": "第九章 统计",
                    "focus": "定义法与加权平均数计算",
                    "relations": [
                        {
                            "kind": "explains",
                            "target": "知识点/知识点-平均数和方差的计算方法.md",
                            "target_id": "Kstat_mean_var_001",
                            "reason": "统计计算目标与数列等差中项不同，独立入库",
                        }
                    ],
                    "lessons": [],
                    "answers": [],
                },
            ],
        }

        xb2_review = {
            "schema_version": "source-explanation-review/v1",
            "status": "passed",
            "subject": "math",
            "source_id": "rja-elective-2",
            "source_label": "人教A版选择性必修第二册",
            "source_root": str(xb2_src),
            "new_knowledge": [
                {
                    "target": "知识点/知识点-等差中项.md",
                    "target_id": "Kseq_arith_mean_001",
                    "title": "等差中项",
                    "learning_objective": "理解等差数列中三个相邻项的等差中项结构关系 2A = a + b。",
                    "body": "在等差数列结构中，三个数 $a, A, b$ 满足 $2A = a + b$ ，称 $A$ 为 $a$ 与 $b$ 的等差中项。\n",
                    "reason": "反例验证：两数时虽与算术平均数公式相通，但学习目标属于数列结构而非统计计算，保留独立 K",
                }
            ],
            "entries": [
                {
                    "local_id": "LK2_arith_mean",
                    "file": "知识点/知识点-等差中项.md",
                    "sha256": digest(xb2_mean_file.read_bytes()),
                    "title": "等差中项",
                    "chapter": "第四章 数列",
                    "focus": "等差数列三项结构定义",
                    "relations": [
                        {
                            "kind": "explains",
                            "target": "知识点/知识点-等差中项.md",
                            "target_id": "Kseq_arith_mean_001",
                            "reason": "独立数列知识点，不与统计平均数误并",
                        }
                    ],
                    "lessons": [],
                    "answers": [],
                }
            ],
        }

        return {
            "vault": vault,
            "mathmap": mathmap,
            "rj_review": rj_review,
            "jcb_review": jcb_review,
            "xb2_review": xb2_review,
            "k_cosine": k_cosine,
            "k_cor": k_cor,
            "k_vec": k_vec,
            "rj_lesson": rj_lesson,
            "jcb_lesson": jcb_lesson,
            "ans1": ans1,
            "ans2": ans2,
        }

    def _run_sequence(self, order: tuple[str, ...]):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            env = self._build_shadow_vault(root)
            vault = env["vault"]
            mathmap = env["mathmap"]

            # Legacy K migration preview MUST be read-only before apply
            first_review_path = root / "first_review.json"
            first_review_path.write_bytes(encoded(env[order[0]]))
            preview = ExplanationPlan(vault, first_review_path).report()
            self.assertEqual(preview["status"], "passed")
            self.assertFalse(preview["applied"])
            self.assertFalse((mathmap / CATALOG).exists(), "Dry-run preview must not write catalog")
            self.assertTrue(any(c["path"] == env["k_cosine"] for c in preview["changes"]))

            # Execute imports in requested order
            review_files = []
            for idx, key in enumerate(order):
                rp = root / f"review_{idx}_{key}.json"
                rp.write_bytes(encoded(env[key]))
                review_files.append(rp)
                res = ExplanationPlan(vault, rp).apply()
                self.assertTrue(res["applied"])

            # Repeat import of EVERY source must yield zero changes (idempotence)
            for rp in review_files:
                self.assertEqual(ExplanationPlan(vault, rp).report()["changes"], [])

            # Check K 194 integrity: single K, preserved ID/number/manual note, both explanations linked
            k_text = (mathmap / env["k_cosine"]).read_text(encoding="utf-8")
            k_props = get_yaml_map(k_text)
            self.assertEqual(k_props["id"], "Kefadcd30f7f02f")
            self.assertEqual(k_props["knowledge_number"], 194)
            self.assertIn("手写批注：保留原有总图节点与人工心得。", k_text)
            self.assertEqual(len(k_props["来源讲解"]), 2)
            self.assertTrue(any("人教A版必修第二册｜定理表述与已知两边夹角求边" in s for s in k_props["来源讲解"]))
            self.assertTrue(any("教材帮必修第二册｜公式选用、判角与常见变形" in s for s in k_props["来源讲解"]))
            # Public K must NOT inherit solution-specific prerequisites
            self.assertNotIn("先修知识", k_props)
            self.assertIn("[[Mathmap/知识点/知识点-余弦定理的向量推导.md]]", k_props.get("推导依据", []))

            # Master canvas retains single node-194 at original coordinates
            canvas = json.loads((mathmap / "canvas/miaomathmap.canvas").read_text(encoding="utf-8"))
            self.assertEqual(len(canvas["nodes"]), 1)
            self.assertEqual((canvas["nodes"][0]["x"], canvas["nodes"][0]["y"]), (120, 240))

            # Each book's lesson opens its OWN explanation page
            rj_lesson_text = (mathmap / env["rj_lesson"]).read_text(encoding="utf-8")
            jcb_lesson_text = (mathmap / env["jcb_lesson"]).read_text(encoding="utf-8")
            self.assertIn("![[Mathmap/知识讲解/人教A版必修第二册/第六章 平面向量及其应用/余弦定理.md]]", rj_lesson_text)
            self.assertIn("![[Mathmap/知识讲解/教材帮必修第二册/第六章 平面向量及其应用/余弦定理.md]]", jcb_lesson_text)

            # Single stored 教材帮 explanation covers BOTH 余弦定理 and 余弦定理的推论 (anchored)
            cor_props = get_yaml_map((mathmap / env["k_cor"]).read_text(encoding="utf-8"))
            self.assertTrue(
                any("#^corollary-angles|教材帮必修第二册｜公式选用、判角与常见变形" in s for s in cor_props.get("相关讲解（应用知识）", []))
            )

            # Two-solution isolation: Answer 1 -> 余弦定理的推论 + #^corollary-angles; Answer 2 -> 向量推导 + #^vector-square
            ans1_props = get_yaml_map((mathmap / env["ans1"]).read_text(encoding="utf-8"))
            ans2_props = get_yaml_map((mathmap / env["ans2"]).read_text(encoding="utf-8"))
            self.assertEqual(ans1_props["本解使用知识"], ["[[Mathmap/知识点/知识点-余弦定理的推论.md]]"])
            self.assertTrue(any("#^corollary-angles|" in s for s in ans1_props["本解讲解"]))
            self.assertEqual(ans2_props["本解使用知识"], ["[[Mathmap/知识点/知识点-余弦定理的向量推导.md]]"])
            self.assertTrue(any("#^vector-square|" in s for s in ans2_props["本解讲解"]))
            self.assertNotIn("[[Mathmap/知识点/知识点-余弦定理的推论.md]]", ans2_props["本解使用知识"])

            # Counterexample: 平均数和方差的计算方法 vs 等差中项 stay two distinct Ks with distinct numbers
            stat_props = get_yaml_map((mathmap / "知识点/知识点-平均数和方差的计算方法.md").read_text(encoding="utf-8"))
            seq_props = get_yaml_map((mathmap / "知识点/知识点-等差中项.md").read_text(encoding="utf-8"))
            self.assertNotEqual(stat_props["id"], seq_props["id"])
            self.assertNotEqual(stat_props["knowledge_number"], seq_props["knowledge_number"])

            # Full audit, Curator link/anchor audit, and Wiki compile all pass
            self.assertEqual(audit(vault)["errors"], [])
            link_report = run_link_audit(vault)
            self.assertEqual(link_report["broken_link_count"], 0, link_report)
            self.assertEqual(link_report["broken_anchor_count"], 0, link_report)
            _, pages, wiki_res = compile_graph(warehouse(mathmap))
            self.assertTrue(wiki_res["passed"], wiki_res)
            self.assertEqual(
                sorted(item["label"] for item in pages["Kefadcd30f7f02f"]["source_explanations"]),
                ["人教A版必修第二册｜定理表述与已知两边夹角求边", "教材帮必修第二册｜公式选用、判角与常见变形"],
            )
            return {
                "cosine_explanations": sorted(k_props["来源讲解"]),
                "corollary_links": sorted(cor_props["相关讲解（应用知识）"]),
                "ans1_knowledge": ans1_props["本解使用知识"],
                "ans2_knowledge": ans2_props["本解使用知识"],
            }

    def test_forward_and_reverse_import_orders_produce_equivalent_graph(self):
        forward = self._run_sequence(("rj_review", "jcb_review", "xb2_review"))
        reverse = self._run_sequence(("jcb_review", "rj_review", "xb2_review"))
        self.assertEqual(forward, reverse)

    def test_inventory_rebuilds_from_workbook_and_flags_stale_legacy_review(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            wb = root / "workbook"
            (wb / "knowledge_atoms/知识点").mkdir(parents=True)
            (wb / "knowledge_atoms/知识点/知识点-余弦定理.md").write_text(JIAOCAIBANG_COSINE_SRC, encoding="utf-8")
            (wb / "knowledge-expansion-review.json").write_text(
                json.dumps(
                    {
                        "knowledge_staging": str(wb / "knowledge_atoms"),
                        "items": [
                            {"staged_file": str(wb / "knowledge_atoms/知识点/知识点-余弦定理.md")},
                            {"staged_file": str(wb / "knowledge_atoms/知识点/已失效路径.md")},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            inv = build_inventory(wb, source_id="wb-test")
            self.assertEqual(len(inv["items"]), 1)
            self.assertEqual(inv["legacy_review"]["record_count"], 2)
            self.assertEqual(inv["legacy_review"]["missing_count"], 1)


if __name__ == "__main__":
    unittest.main()
