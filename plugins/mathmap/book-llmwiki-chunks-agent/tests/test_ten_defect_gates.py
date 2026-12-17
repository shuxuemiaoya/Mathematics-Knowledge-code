#!/usr/bin/env python3
"""Unit tests verifying each of the 10 defect gates and zero-Canvas prohibition."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from chunks_core import (
    atomic_write_json,
    prefixed_atom_filename,
    sha256_file,
    slice_source_ranges,
    validate_katex,
    validate_v2_body,
)
from init_chunks import init_chunks_profile
from plan_structure import finalize_structure
from chunk_book import finalize_chunks
from extract_semantics import finalize_semantics, prepare_semantics_jobs
from materialize_chunks import materialize_chunks
from generate_report import generate_chunking_report
from validate_chunks import validate_chunk_corpus


class TestTenDefectGates(unittest.TestCase):
    def test_d1_answer_swallow_blocked(self) -> None:
        bad_answer = "> [!faq]- 人教A\n> 解：由题意得 $k=1$。\n> 下面我们研究直线的一般式方程。"
        issues = validate_v2_body("answer", bad_answer, "人教A")
        self.assertIn("answer_swallow_suspect", issues)

    def test_d7_problem_solution_leak_blocked(self) -> None:
        bad_prob = "求直线的斜率。\n解：由斜率公式可得 $k=2$。"
        issues = validate_v2_body("problem", bad_prob)
        self.assertIn("problem_contains_solution_or_derivation", issues)

    def test_d8_v2_hygiene_and_katex(self) -> None:
        self.assertIn("body_has_h1_heading", validate_v2_body("knowledge", "# 标题\n正文"))
        self.assertIn("single_source_redundant_h2", validate_v2_body("knowledge", "## 书名\n正文", "书名"))
        self.assertIn("bare_activity_tag_line", validate_v2_body("knowledge", "思考\n正文内容"))
        self.assertIn("inline_math_tag", validate_katex(r"斜率 $k=\tan\alpha \tag{1}$"))
        self.assertIn("unbalanced_inline_math", validate_katex("公式 $x+1"))

    def test_d9_dangling_ref_blocked(self) -> None:
        self.assertIn("dangling_reference", validate_v2_body("concept_formula", "由方程(2)可知斜率为 $k$。"))
        self.assertIn("dangling_reference", validate_v2_body("focus", "上式成立"))

    def test_unified_prefix_prevents_double_prefix(self) -> None:
        self.assertEqual(prefixed_atom_filename("knowledge", "直线的斜率"), "知识点/知识点-直线的斜率.md")
        self.assertEqual(prefixed_atom_filename("knowledge", "知识点-直线的斜率"), "知识点/知识点-直线的斜率.md")
        self.assertEqual(
            prefixed_atom_filename("problem", "思考·交流：三角形内角和", activity_prefix="问题"),
            "问题袋/思考·交流-三角形内角和.md",
        )
        self.assertEqual(
            prefixed_atom_filename("problem", "思考-斜率定义", activity_prefix="问题"),
            "问题袋/思考-斜率定义.md",
        )

    def test_zero_canvas_hard_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "canvas-illegal.canvas").write_text("{}", encoding="utf-8")
            res = validate_chunk_corpus(out, refresh_report=False)
            self.assertEqual(res["status"], "failed")
            self.assertEqual(res["canvas_files_found"], 1)

    def test_in_slice_exclusion_multi_segment_ranges_and_strip_heading_prefix(self) -> None:
        """Tier 2 regression: MinerU mid-sentence headers/icons, out-of-order figure, mis-tagged heading."""
        raw_md = "\n".join(
            [
                "# 第一章 测试章",                         # 1
                "## 1.1 测试节",                           # 2
                "一般地，我们把研究对象统称为元素。",         # 3
                "## ● ●",                                  # 4 (interleaved OCR noise inside KP)
                "把一些元素组成的总体叫做集合。",             # 5
                "## 探究",                                 # 6
                "## 你能给出四边形是平行四边形的充要条件吗？", # 7 (OCR mis-tagged prose heading)
                "例1 求集合 $A$ 的元素。",                  # 8
                "解：首先列出满足条件的整数：",               # 9
                "## 第一章 测试章",                         # 10 (running header inside answer!)
                "所以 $A=\\{1,2\\}$。",                     # 11
                "## 练习",                                 # 12
                "1. 判断命题真假。",                        # 13
                "![](images/trapezoid.png)",               # 14 (out-of-order figure for Problem 3!)
                "2. 写出两个充要条件。",                    # 15
                "3. 如图，证明 $AC=BD$ 是等腰梯形的充要条件。", # 16
            ]
        ) + "\n"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src"
            (src_dir / "images").mkdir(parents=True)
            (src_dir / "images" / "trapezoid.png").write_bytes(b"\x89PNG\r\n\x1a\nfakepng")
            src_md = src_dir / "book.md"
            src_md.write_text(raw_md, encoding="utf-8")

            staging = root / "staging"
            out = root / "chunks"
            profile = init_chunks_profile(
                src_md,
                staging,
                out,
                source_id="tier2-test",
                source_label="人教A版测试",
                system_name="人教A-测试",
            )
            structure_review = {
                "schema_version": "chunks-structure-review/v1",
                "profile_sha256": sha256_file(staging / "chunks-profile.json"),
                "raw_markdown_sha256": profile["raw_markdown_sha256"],
                "review_method": "llm",
                "excluded_ranges": [
                    {"start": 4, "end": 4, "reason": "OCR装饰符号"},
                    {"start": 10, "end": 10, "reason": "OCR页眉"},
                ],
                "chapters": [
                    {
                        "key": "ch-1",
                        "title": "第一章 测试章",
                        "heading_lines": [1],
                        "sections": [
                            {
                                "key": "sec-1.1",
                                "title": "1.1 测试节",
                                "heading_lines": [2],
                                "lessons": [
                                    {
                                        "key": "lesson-1.1",
                                        "title": "集合的概念",
                                        "learning_objective": "理解集合与元素。",
                                        "heading_lines": [6, 12],
                                        "content_range": [3, 16],
                                    }
                                ],
                                "section_exercise_sets": [],
                            }
                        ],
                        "extension_units": [],
                        "chapter_exercise_sets": [],
                    }
                ],
            }
            atomic_write_json(staging / "structure-review.json", structure_review)
            finalize_structure(staging / "chunks-profile.json", staging / "structure-review.json", staging)

            decisions = {
                "schema_version": "chunks-decisions/v1",
                "structure_final_sha256": sha256_file(staging / "structure-final.json"),
                "raw_markdown_sha256": profile["raw_markdown_sha256"],
                "review_method": "llm",
                "strip_heading_prefix_lines": [7],
                "atoms": [
                    {
                        "local_id": "LK_set",
                        "kind": "knowledge",
                        "title": "集合与元素的概念",
                        "learning_objective": "理解集合与元素概念。",
                        "scope_key": "sec-1.1",
                        "lesson_key": "lesson-1.1",
                        "placement": "teaching",
                        "source_range": [3, 5],
                        "role_spans": [{"role": "exposition", "source_range": [3, 5]}],
                        "independence_review": {"subject": "closed", "can_study_independently": True},
                    },
                    {
                        "local_id": "LP_inq",
                        "kind": "problem",
                        "activity_prefix": "探究",
                        "title": "平行四边形的充要条件",
                        "scope_key": "sec-1.1",
                        "lesson_key": "lesson-1.1",
                        "placement": "post-problem",
                        "source_range": [7, 7],
                        "role_spans": [{"role": "question", "source_range": [7, 7]}],
                    },
                    {
                        "local_id": "LQ_ex1",
                        "kind": "question",
                        "question_role": "worked-example",
                        "title": "例1",
                        "scope_key": "sec-1.1",
                        "lesson_key": "lesson-1.1",
                        "placement": "teaching-example",
                        "source_range": [8, 8],
                        "role_spans": [{"role": "question", "source_range": [8, 8]}],
                        "knowledge_local_ids": ["LK_set"],
                    },
                    {
                        "local_id": "LA_ex1",
                        "kind": "answer",
                        "question_local_id": "LQ_ex1",
                        "scope_key": "sec-1.1",
                        "source_range": [9, 11],
                        "role_spans": [{"role": "exposition", "source_range": [9, 11]}],
                        "tail_boundary_check": "第11行完成集合列举，第12行进入练习。",
                    },
                    {
                        "local_id": "LQ_p1",
                        "kind": "question",
                        "question_role": "lesson-practice",
                        "title": "练习1",
                        "scope_key": "sec-1.1",
                        "lesson_key": "lesson-1.1",
                        "source_range": [13, 13],
                        "role_spans": [{"role": "question", "source_range": [13, 13]}],
                        "knowledge_local_ids": ["LK_set"],
                    },
                    {
                        "local_id": "LQ_p2",
                        "kind": "question",
                        "question_role": "lesson-practice",
                        "title": "练习2",
                        "scope_key": "sec-1.1",
                        "lesson_key": "lesson-1.1",
                        "source_range": [15, 15],
                        "role_spans": [{"role": "question", "source_range": [15, 15]}],
                        "knowledge_local_ids": ["LK_set"],
                    },
                    {
                        "local_id": "LQ_p3",
                        "kind": "question",
                        "question_role": "lesson-practice",
                        "title": "练习3",
                        "scope_key": "sec-1.1",
                        "lesson_key": "lesson-1.1",
                        "source_ranges": [[16, 16], [14, 14]],
                        "role_spans": [
                            {"role": "question", "source_range": [16, 16]},
                            {"role": "question", "source_range": [14, 14]},
                        ],
                        "knowledge_local_ids": ["LK_set"],
                    },
                ],
                "conventions": [],
                "tips": [],
            }
            atomic_write_json(staging / "chunk-decisions.json", decisions)
            cf = finalize_chunks(staging / "structure-final.json", staging / "chunk-decisions.json", staging)
            self.assertEqual(cf["status"], "passed")

            # Verify ordering preserved: ex1 (8) < p1 (13) < p2 (15) < p3 (16, even though figure is on 14!)
            q_order = [a["local_id"] for a in cf["atoms"] if a["kind"] == "question"]
            self.assertEqual(q_order, ["LQ_ex1", "LQ_p1", "LQ_p2", "LQ_p3"])

            sem_review = {
                "schema_version": "chunks-semantics-review/v1",
                "chunk_final_sha256": sha256_file(staging / "chunk-final.json"),
                "review_method": "llm",
                "knowledge_semantics": [
                    {
                        "knowledge_local_id": "LK_set",
                        "focus": {"text": "研究对象称为元素，总体称为集合。", "excerpt": "把一些元素组成的总体叫做集合"},
                        "concepts": [
                            {
                                "local_id": "LC_set",
                                "subtype": "concept",
                                "title": "集合与元素",
                                "excerpt": "把一些元素组成的总体叫做集合",
                                "definition": "一般地，我们把研究对象统称为元素，把一些元素组成的总体叫做集合。",
                            }
                        ],
                    }
                ],
                "relations": [],
            }
            atomic_write_json(staging / "semantics-review.json", sem_review)
            finalize_semantics(staging / "chunk-final.json", staging / "semantics-review.json", staging)
            materialize_chunks(
                staging / "structure-final.json",
                staging / "chunk-final.json",
                staging / "semantics-final.json",
                out,
                staging,
            )
            generate_chunking_report(out, staging)
            audit = validate_chunk_corpus(out, staging)
            self.assertEqual(audit["status"], "passed", audit)

            # Verify in-slice noise omitted, heading prefix stripped, and figure attached to Problem 3!
            kp_text = (out / "知识点/知识点-集合与元素的概念.md").read_text(encoding="utf-8")
            self.assertNotIn("● ●", kp_text)
            ans_text = (out / "习题/解析/LA070000000001-01.md").read_text(encoding="utf-8")
            self.assertNotIn("## 第一章 测试章", ans_text)
            prob_text = (out / "问题袋/探究-平行四边形的充要条件.md").read_text(encoding="utf-8")
            self.assertNotIn("## 你能给出", prob_text)
            self.assertIn("你能给出四边形是平行四边形的充要条件吗？", prob_text)
            q3_text = (out / "习题/LQ070000000004.md").read_text(encoding="utf-8")
            self.assertIn("如图，证明 $AC=BD$", q3_text)
            self.assertIn("attachments/", q3_text)

    def test_d5_blocks_cross_example_thinking_swallowed_into_knowledge(self) -> None:
        """Regression for 1.3 交集: Pass 2 cannot jump across 例题 to swallow ## 思考, and Pass 3 supports LP excerpts."""
        raw_md = "\n".join(
            [
                "# 第一章 集合与常用逻辑用语",                              # 1
                "## 1.3 集合的基本运算",                                   # 2
                "### 交集",                                                # 3
                "一般地，由所有属于集合 $A$ 且属于集合 $B$ 的元素组成的集合，称为集合 $A$ 与 $B$ 的交集，记作 $A\\cap B$。",  # 4
                "例 3 设 $A=\\{1,2\\}, B=\\{2,3\\}$，求 $A\\cap B$。",       # 5
                "解：$A\\cap B = \\{2\\}$。",                              # 6
                "## 思考",                                                 # 7
                "下列关系式成立吗？",                                       # 8
                "(1) $A\\cap A = A$；(2) $A\\cap\\varnothing = \\varnothing$。",  # 9
                "## 练习",                                                 # 10
                "1. 求 $A\\cap B$。",                                      # 11
            ]
        ) + "\n"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_md = root / "book.md"
            src_md.write_text(raw_md, encoding="utf-8")
            staging = root / "staging"
            out = root / "chunks"
            profile = init_chunks_profile(
                src_md,
                staging,
                out,
                source_id="ch1-inter-reg",
                source_label="人教A版必修第一册",
                system_name="人教A-必修第一册",
                subject_code="070",
            )
            raw_sha = profile["raw_markdown_sha256"]
            atomic_write_json(
                staging / "structure-review.json",
                {
                    "schema_version": "chunks-structure-review/v1",
                    "profile_sha256": sha256_file(staging / "chunks-profile.json"),
                    "raw_markdown_sha256": raw_sha,
                    "review_method": "llm",
                    "excluded_ranges": [],
                    "chapters": [
                        {
                            "key": "ch-1",
                            "title": "第一章 集合与常用逻辑用语",
                            "heading_lines": [1],
                            "sections": [
                                {
                                    "key": "sec-1.3",
                                    "title": "1.3 集合的基本运算",
                                    "heading_lines": [2],
                                    "lessons": [
                                        {
                                            "key": "lesson-1.3.1",
                                            "title": "交集",
                                            "learning_objective": "理解交集的概念及运算性质。",
                                            "heading_lines": [3],
                                            "content_range": [4, 9],
                                        }
                                    ],
                                    "section_exercise_sets": [
                                        {
                                            "key": "ex-1.3",
                                            "title": "练习",
                                            "heading_lines": [10],
                                            "content_range": [11, 11],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                },
            )
            finalize_structure(staging / "chunks-profile.json", staging / "structure-review.json", staging)
            sf_sha = sha256_file(staging / "structure-final.json")

            # (a) Swallowing ## 思考 (lines 8-9) across 例 3 into LK_inter MUST be blocked even if dismissed!
            bad_decisions = {
                "schema_version": "chunks-decisions/v2",
                "structure_final_sha256": sf_sha,
                "raw_markdown_sha256": raw_sha,
                "review_method": "llm",
                "inline_heading_lines": [7],
                "atoms": [
                    {
                        "local_id": "LK_inter",
                        "kind": "knowledge",
                        "title": "交集的概念与基本运算性质",
                        "learning_objective": "理解交集定义与性质。",
                        "scope_key": "sec-1.3",
                        "lesson_key": "lesson-1.3.1",
                        "placement": "teaching",
                        "source_ranges": [[4, 4], [8, 9]],
                        "role_spans": [
                            {"role": "exposition", "source_range": [4, 4]},
                            {"role": "question", "source_range": [8, 9]},
                        ],
                        "independence_review": {"subject": "closed", "can_study_independently": True},
                    },
                    {
                        "local_id": "LQ_ex3",
                        "kind": "question",
                        "question_role": "worked-example",
                        "title": "例3",
                        "scope_key": "sec-1.3",
                        "lesson_key": "lesson-1.3.1",
                        "source_range": [5, 5],
                        "role_spans": [{"role": "question", "source_range": [5, 5]}],
                        "knowledge_local_ids": ["LK_inter"],
                    },
                    {
                        "local_id": "LA_ex3",
                        "kind": "answer",
                        "question_local_id": "LQ_ex3",
                        "scope_key": "sec-1.3",
                        "source_range": [6, 6],
                        "role_spans": [{"role": "exposition", "source_range": [6, 6]}],
                        "tail_boundary_check": "第6行完成求解。",
                    },
                    {
                        "local_id": "LQ_p1",
                        "kind": "question",
                        "question_role": "lesson-practice",
                        "title": "练习1",
                        "scope_key": "sec-1.3",
                        "lesson_key": "lesson-1.3.1",
                        "source_range": [11, 11],
                        "role_spans": [{"role": "question", "source_range": [11, 11]}],
                        "knowledge_local_ids": ["LK_inter"],
                    },
                ],
                "transition_dispositions": [
                    {"signal_id": "SIG-Q-8", "reason": "错误理由：为了给公式提供excerpt"}
                ],
                "conventions": [],
                "tips": [],
            }
            atomic_write_json(staging / "chunk-decisions.json", bad_decisions)
            with self.assertRaises(ValueError) as ctx:
                finalize_chunks(staging / "structure-final.json", staging / "chunk-decisions.json", staging)
            msg = str(ctx.exception)
            self.assertIn("D5_knowledge_swallowed_activity_heading", msg)
            self.assertIn("D5_knowledge_cross_example_discontinuity", msg)
            self.assertIn("D5_activity_transition_dismissed_in_knowledge", msg)

            # (b) Clean separation: ## 思考 becomes independent post-problem LP_think after 例3,
            #     and Pass 3 extracts 公式-交集的基本运算性质 using source_atom_id="LP_think"!
            good_decisions = {
                "schema_version": "chunks-decisions/v2",
                "structure_final_sha256": sf_sha,
                "raw_markdown_sha256": raw_sha,
                "review_method": "llm",
                "inline_heading_lines": [],
                "atoms": [
                    {
                        "local_id": "LK_inter",
                        "kind": "knowledge",
                        "title": "交集的概念与基本运算性质",
                        "learning_objective": "理解交集定义与运算性质。",
                        "scope_key": "sec-1.3",
                        "lesson_key": "lesson-1.3.1",
                        "placement": "teaching",
                        "source_range": [4, 4],
                        "role_spans": [{"role": "exposition", "source_range": [4, 4]}],
                        "independence_review": {"subject": "closed", "can_study_independently": True},
                    },
                    {
                        "local_id": "LQ_ex3",
                        "kind": "question",
                        "question_role": "worked-example",
                        "title": "例3",
                        "scope_key": "sec-1.3",
                        "lesson_key": "lesson-1.3.1",
                        "source_range": [5, 5],
                        "role_spans": [{"role": "question", "source_range": [5, 5]}],
                        "knowledge_local_ids": ["LK_inter"],
                    },
                    {
                        "local_id": "LA_ex3",
                        "kind": "answer",
                        "question_local_id": "LQ_ex3",
                        "scope_key": "sec-1.3",
                        "source_range": [6, 6],
                        "role_spans": [{"role": "exposition", "source_range": [6, 6]}],
                        "tail_boundary_check": "第6行完成求解。",
                    },
                    {
                        "local_id": "LP_think",
                        "kind": "problem",
                        "activity_prefix": "思考",
                        "title": "判断交集的基本运算性质是否成立",
                        "scope_key": "sec-1.3",
                        "lesson_key": "lesson-1.3.1",
                        "placement": "post-problem",
                        "source_range": [7, 9],
                        "role_spans": [{"role": "question", "source_range": [7, 9]}],
                    },
                    {
                        "local_id": "LQ_p1",
                        "kind": "question",
                        "question_role": "lesson-practice",
                        "title": "练习1",
                        "scope_key": "sec-1.3",
                        "lesson_key": "lesson-1.3.1",
                        "source_range": [11, 11],
                        "role_spans": [{"role": "question", "source_range": [11, 11]}],
                        "knowledge_local_ids": ["LK_inter"],
                    },
                ],
                "conventions": [],
                "tips": [],
                "lesson_layouts": {
                    "lesson-1.3.1": [
                        {"type": "heading", "level": 2, "text": "知识讲解"},
                        {"type": "heading", "level": 3, "text": "交集"},
                        {"type": "embed", "local_id": "LK_inter"},
                        {"type": "heading", "level": 4, "text": "例题"},
                        {"type": "embed", "local_id": "LQ_ex3"},
                        {"type": "heading", "level": 4, "text": "后置问题"},
                        {"type": "embed", "local_id": "LP_think"},
                    ]
                },
            }
            atomic_write_json(staging / "chunk-decisions.json", good_decisions)
            cf = finalize_chunks(staging / "structure-final.json", staging / "chunk-decisions.json", staging)
            self.assertEqual(cf["status"], "passed")

            sem_review = {
                "schema_version": "chunks-semantics-review/v2",
                "chunk_final_sha256": sha256_file(staging / "chunk-final.json"),
                "review_method": "llm",
                "knowledge_semantics": [
                    {
                        "knowledge_local_id": "LK_inter",
                        "focus": {"text": "由所有既属于 $A$ 又属于 $B$ 的元素组成的集合称为 $A$ 与 $B$ 的交集", "excerpt": "称为集合 $A$ 与 $B$ 的交集"},
                        "concepts": [
                            {
                                "local_id": "LC_inter",
                                "subtype": "concept",
                                "title": "交集",
                                "excerpt": "称为集合 $A$ 与 $B$ 的交集，记作 $A\\cap B$。",
                                "definition": "一般地，由所有属于集合 $A$ 且属于集合 $B$ 的元素组成的集合，称为集合 $A$ 与 $B$ 的交集。",
                            }
                        ],
                        "formulas": [
                            {
                                "local_id": "LF_inter_notation",
                                "subtype": "formula",
                                "title": "交集的符号表达式",
                                "excerpt": "称为集合 $A$ 与 $B$ 的交集，记作 $A\\cap B$。",
                                "definition": "集合 $A$ 与集合 $B$ 的交集记作 $A\\cap B$。",
                                "covered_signal_ids": ["LK_inter:SIG-F-1"],
                            },
                            {
                                "local_id": "LF_inter_props",
                                "subtype": "formula",
                                "title": "交集的基本运算性质",
                                "source_atom_id": "LP_think",
                                "excerpt": "(1) $A\\cap A = A$；(2) $A\\cap\\varnothing = \\varnothing$。",
                                "definition": "对任意集合 $A$，有 $A\\cap A = A$，$A\\cap\\varnothing = \\varnothing$。",
                            },
                        ],
                    }
                ],
                "relations": [],
            }
            atomic_write_json(staging / "semantics-review.json", sem_review)
            sf_sem = finalize_semantics(staging / "chunk-final.json", staging / "semantics-review.json", staging)
            self.assertEqual(sf_sem["status"], "passed")
            materialize_chunks(staging / "structure-final.json", staging / "chunk-final.json", staging / "semantics-final.json", out, staging)
            generate_chunking_report(out, staging)
            audit = validate_chunk_corpus(out, staging)
            self.assertEqual(audit["status"], "passed", audit)
            prob_path = out / "问题袋/思考-判断交集的基本运算性质是否成立.md"
            self.assertTrue(prob_path.is_file())
            self.assertIn("下列关系式成立吗？", prob_path.read_text(encoding="utf-8"))
            self.assertNotIn("下列关系式成立吗", (out / "知识点/知识点-交集的概念与基本运算性质.md").read_text(encoding="utf-8"))

            # (c) Guided inquiry unit ending with numbered questions surfaces advisory without false block
            inq_md = "\n".join(
                [
                    "# 第一章",
                    "## 探究与发现",
                    "### 探究关系",
                    "探索以下问题：",
                    "1. 画出指数函数与对数函数图象。",
                    "2. 上述对称结论对一般情形也成立吗？为什么？",
                ]
            ) + "\n"
            r2 = root / "inq"
            (r2 / "book.md").parent.mkdir(parents=True, exist_ok=True)
            (r2 / "book.md").write_text(inq_md, encoding="utf-8")
            p2 = init_chunks_profile(r2 / "book.md", r2 / "st", r2 / "out", source_id="inq-1", source_label="人教A版", system_name="人教A", subject_code="070")
            atomic_write_json(
                r2 / "st/structure-review.json",
                {
                    "schema_version": "chunks-structure-review/v1",
                    "profile_sha256": sha256_file(r2 / "st/chunks-profile.json"),
                    "raw_markdown_sha256": p2["raw_markdown_sha256"],
                    "review_method": "llm",
                    "excluded_ranges": [],
                    "chapters": [
                        {
                            "key": "ch-1",
                            "title": "第一章",
                            "heading_lines": [1],
                            "sections": [
                                {
                                    "key": "sec-1",
                                    "title": "探究与发现",
                                    "heading_lines": [2],
                                    "lessons": [
                                        {
                                            "key": "l-1",
                                            "title": "探究关系",
                                            "learning_objective": "探究对称规律。",
                                            "heading_lines": [3],
                                            "content_range": [4, 6],
                                        }
                                    ],
                                    "section_exercise_sets": [],
                                }
                            ],
                        }
                    ],
                },
            )
            finalize_structure(r2 / "st/chunks-profile.json", r2 / "st/structure-review.json", r2 / "st")
            atomic_write_json(
                r2 / "st/chunk-decisions.json",
                {
                    "schema_version": "chunks-decisions/v2",
                    "structure_final_sha256": sha256_file(r2 / "st/structure-final.json"),
                    "raw_markdown_sha256": p2["raw_markdown_sha256"],
                    "review_method": "llm",
                    "inline_heading_lines": [],
                    "atoms": [
                        {
                            "local_id": "LK_inq",
                            "kind": "knowledge",
                            "title": "互为反函数图象关系",
                            "learning_objective": "掌握对称规律。",
                            "scope_key": "sec-1",
                            "lesson_key": "l-1",
                            "placement": "teaching",
                            "source_range": [4, 6],
                            "role_spans": [{"role": "exposition", "source_range": [4, 6]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True},
                        }
                    ],
                    "conventions": [],
                    "tips": [],
                },
            )
            cf_inq = finalize_chunks(r2 / "st/structure-final.json", r2 / "st/chunk-decisions.json", r2 / "st")
            self.assertEqual(cf_inq["status"], "passed")
            adv_kinds = [a["kind"] for a in cf_inq["granularity_advisories"]]
            self.assertIn("knowledge_trailing_question_advisory", adv_kinds)

    def test_question_answer_footnote_extraction_and_inline_links(self) -> None:
        """Footnotes inside Q/A (e.g. Q57 素数 ①, A57 ②举反例) surface in scanner and inline-link cleanly."""
        from recall_scanner import scan_atom_footnote_signals

        raw_md = "\n".join(
            [
                "# 第一章 集合与常用逻辑用语",                              # 1
                "## 1.5 全称量词与存在量词",                               # 2
                "### 全称量词命题",                                        # 3
                "短语“所有的”在逻辑中叫做全称量词。",                     # 4
                "例 1 判断命题真假：(1) 所有的素数 $^{①}$ 都是奇数。",      # 5
                "① 如果一个大于 1 的整数，除 1 和自身外无其他正因数，则称这个正整数为素数。",  # 6
                "分析：找不到反例则为真，找到一个反例即为假。②",           # 7
                "②这个方法就是“举反例”.",                                   # 8
                "解：2 是素数，但 2 不是奇数，所以假。",                     # 9
            ]
        ) + "\n"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_md = root / "book.md"
            src_md.write_text(raw_md, encoding="utf-8")
            staging = root / "staging"
            out = root / "chunks"
            p = init_chunks_profile(
                src_md,
                staging,
                out,
                source_id="ch1-fn-reg",
                source_label="人教A版必修第一册",
                system_name="人教A-必修第一册",
                subject_code="070",
            )
            atomic_write_json(
                staging / "structure-review.json",
                {
                    "schema_version": "chunks-structure-review/v1",
                    "profile_sha256": sha256_file(staging / "chunks-profile.json"),
                    "raw_markdown_sha256": p["raw_markdown_sha256"],
                    "review_method": "llm",
                    "excluded_ranges": [],
                    "chapters": [
                        {
                            "key": "ch-1",
                            "title": "第一章 集合与常用逻辑用语",
                            "heading_lines": [1],
                            "sections": [
                                {
                                    "key": "sec-1.5",
                                    "title": "1.5 全称量词与存在量词",
                                    "heading_lines": [2],
                                    "lessons": [
                                        {
                                            "key": "lesson-1.5.1",
                                            "title": "全称量词",
                                            "learning_objective": "理解全称量词与真假判定。",
                                            "heading_lines": [3],
                                            "content_range": [4, 9],
                                        }
                                    ],
                                    "section_exercise_sets": [],
                                }
                            ],
                        }
                    ],
                },
            )
            finalize_structure(staging / "chunks-profile.json", staging / "structure-review.json", staging)
            sf_sha = sha256_file(staging / "structure-final.json")
            atomic_write_json(
                staging / "chunk-decisions.json",
                {
                    "schema_version": "chunks-decisions/v2",
                    "structure_final_sha256": sf_sha,
                    "raw_markdown_sha256": p["raw_markdown_sha256"],
                    "review_method": "llm",
                    "inline_heading_lines": [],
                    "atoms": [
                        {
                            "local_id": "LK_uq",
                            "kind": "knowledge",
                            "title": "全称量词",
                            "learning_objective": "理解全称量词。",
                            "scope_key": "sec-1.5",
                            "lesson_key": "lesson-1.5.1",
                            "placement": "teaching",
                            "source_range": [4, 4],
                            "role_spans": [{"role": "exposition", "source_range": [4, 4]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True},
                        },
                        {
                            "local_id": "LQ_ex1",
                            "kind": "question",
                            "title": "例 1",
                            "scope_key": "sec-1.5",
                            "lesson_key": "lesson-1.5.1",
                            "question_role": "teaching-example",
                            "knowledge_local_ids": ["LK_uq"],
                            "source_range": [5, 6],
                            "role_spans": [{"role": "question_stem", "source_range": [5, 6]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True},
                        },
                        {
                            "local_id": "LA_ex1",
                            "kind": "answer",
                            "title": "例 1 解析",
                            "scope_key": "sec-1.5",
                            "lesson_key": "lesson-1.5.1",
                            "question_local_id": "LQ_ex1",
                            "source_range": [7, 9],
                            "role_spans": [{"role": "solution", "source_range": [7, 9]}],
                            "tail_boundary_check": "Ends at conclusion on line 9.",
                        },
                    ],
                    "conventions": [],
                    "tips": [
                        {
                            "local_id": "LT_counterexample",
                            "title": "举反例是判断假命题的重要方法",
                            "category": "方法提示",
                            "tags": ["全称量词", "反例"],
                            "source_knowledge_ids": ["LK_uq"],
                            "insert_after_local_id": "LQ_ex1",
                            "source_range": [8, 8],
                            "body": "举反例是判断一个命题是假命题的重要方法：在集合 $M$ 中找到一个反例即可。",
                        }
                    ],
                },
            )
            finalize_chunks(staging / "structure-final.json", staging / "chunk-decisions.json", staging)
            sjobs = prepare_semantics_jobs(staging / "chunk-final.json", staging)
            qa_ids = {item["local_id"] for item in sjobs["question_answer_footnote_atoms"]}
            self.assertEqual(qa_ids, {"LQ070000000001", "LA070000000001-01"})
            self.assertTrue(scan_atom_footnote_signals("所有的素数 $^{①}$ 都是奇数", "LQ_ex1"))

            atomic_write_json(
                staging / "semantics-review.json",
                {
                    "schema_version": "chunks-semantics-review/v2",
                    "chunk_final_sha256": sha256_file(staging / "chunk-final.json"),
                    "review_method": "llm",
                    "knowledge_semantics": [
                        {
                            "knowledge_local_id": "LK_uq",
                            "focus": {"text": "全称量词表示全部对象。", "excerpt": "短语“所有的”在逻辑中叫做全称量词。"},
                            "concepts": [
                                {
                                    "local_id": "LC_uq",
                                    "subtype": "concept",
                                    "title": "全称量词",
                                    "excerpt": "短语“所有的”在逻辑中叫做全称量词。",
                                    "definition": "短语“所有的”在逻辑中叫做全称量词。",
                                },
                                {
                                    "local_id": "LC_prime",
                                    "subtype": "concept",
                                    "title": "素数",
                                    "source_atom_id": "LQ_ex1",
                                    "excerpt": "如果一个大于 1 的整数，除 1 和自身外无其他正因数，则称这个正整数为素数。",
                                    "definition": "如果一个大于 $1$ 的整数，除 $1$ 和自身外无其他正因数，则称这个正整数为素数。",
                                },
                            ],
                        }
                    ],
                    "atom_inline_anchors": {
                        "LQ_ex1": [
                            {
                                "anchor_text": "素数 $^{①}$",
                                "display_text": "素数",
                                "target_local_id": "LC_prime",
                                "strip_footnote_lines": [
                                    "① 如果一个大于 1 的整数，除 1 和自身外无其他正因数，则称这个正整数为素数。"
                                ],
                            }
                        ],
                        "LA_ex1": [
                            {
                                "anchor_text": "。②",
                                "display_text": "（举反例）。",
                                "target_local_id": "LT_counterexample",
                                "strip_footnote_lines": ["②这个方法就是“举反例”."],
                            }
                        ],
                    },
                    "relations": [],
                },
            )
            finalize_semantics(staging / "chunk-final.json", staging / "semantics-review.json", staging)
            materialize_chunks(staging / "structure-final.json", staging / "chunk-final.json", staging / "semantics-final.json", out, staging)
            generate_chunking_report(out, staging)
            audit = validate_chunk_corpus(out, staging)
            self.assertEqual(audit["status"], "passed", audit)
            q_txt = (out / "习题/LQ070000000001.md").read_text(encoding="utf-8")
            self.assertIn("[素数](../", q_txt)
            self.assertNotIn("① 如果一个大于 1", q_txt)
            a_txt = (out / "习题/解析/LA070000000001-01.md").read_text(encoding="utf-8")
            self.assertIn("举反例", a_txt)
            self.assertNotIn("②这个方法就是", a_txt)
            self.assertTrue((out / "概念或公式/概念/概念-素数.md").is_file())


if __name__ == "__main__":
    unittest.main()
