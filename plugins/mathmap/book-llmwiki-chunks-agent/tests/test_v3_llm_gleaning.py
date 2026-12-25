#!/usr/bin/env python3
"""Tests for book-llmwiki-chunks-agent v3 (LLM-native LumberChunker + GraphRAG Gleaning + PageIndex layouts)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LINKER_SCRIPTS = Path(__file__).resolve().parents[2] / "mathmap-linker-agent/scripts"
ORCH_SCRIPTS = Path(__file__).resolve().parents[2] / "mathmap-pipeline-orchestrator/scripts"
for p in (SCRIPTS, LINKER_SCRIPTS, ORCH_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from chunks_core import atomic_write_json, load_json, normalize_source_lines, sha256_file
from llm_driver import LLMConfig, build_http_request, extract_json_object, invoke_llm_json
from recall_scanner import audit_kp_granularity, audit_semantics_gleaning, scan_knowledge_body_signals, scan_lines_for_signals
from run_chunks_pipeline import run_pipeline

# Real textbook excerpts mirroring the exact 3 defects reported by the user in Compulsory 1 (1.1 & 1.2)
MINI_CH1_EXCERPT = """## 第一章 集合与常用逻辑用语
## 1.1 集合的概念
在小学和初中，我们已经接触过一些集合。下面先从集合的含义开始。

一般地，我们把研究对象统称为元素（element），把一些元素组成的总体叫做集合（set）（简称为集）。
如果 $a$ 是集合 $A$ 的元素，就说 $a$ 属于集合 $A$，记作 $a \\in A$；如果 $a$ 不是集合 $A$ 的元素，就说 $a$ 不属于集合 $A$，记作 $a \\notin A$。

$$
\\mathrm{数学中一些常用的数集及其记法}
$$
全体非负整数组成的集合称为非负整数集（或自然数集），记作 $\\mathbf{N}$；
$$
\\mathrm{全体正整数组成的集合称为正整数集，记作} \\mathbf{N}^* \\mathrm{或} \\mathbf{N}_+;
$$
$$
\\mathrm{全体整数组成的集合称为整数集，记作} \\mathbf{Z};
$$
$$
\\mathrm{全体有理数组成的集合称为有理数集，记作} \\mathbf{Q};
$$
$$
\\mathrm{全体实数组成的集合称为实数集，记作} \\mathbf{R}.
$$

从上面的例子看到，我们可以用自然语言描述一个集合。除此之外，还可以用什么方式表示集合呢？

## 列举法
把集合的所有元素一一列举出来，并用花括号“{ }”括起来表示集合的方法叫做列举法。

## 描述法
一般地，设 $A$ 是一个集合，我们把集合 $A$ 中所有具有共同特征 $P(x)$ 的元素 $x$ 所组成的集合表示为
$$
\\{x \\in A \\mid P(x)\\},
$$
这种表示集合的方法称为描述法。

## 1.2 集合间的基本关系
两个实数之间有相等关系、大小关系，两个集合之间是否也有类似的关系呢？

一般地，对于两个集合 $A, B$，如果集合 $A$ 中任意一个元素都是集合 $B$ 中的元素，就称集合 $A$ 为集合 $B$ 的子集，记作 $A \\subseteq B$。
一般地，如果集合 $A$ 的任何一个元素都是集合 $B$ 的元素，同时集合 $B$ 的任何一个元素都是集合 $A$ 的元素，那么集合 $A$ 与集合 $B$ 相等，记作 $A = B$。
也就是说，若 $A \\subseteq B$，且 $B \\subseteq A$，则 $A = B$。
"""


class TestV3LLMGleaning(unittest.TestCase):
    def test_recall_scanner_catches_all_three_user_reported_defects(self) -> None:
        lines = normalize_source_lines(MINI_CH1_EXCERPT)
        sigs = scan_lines_for_signals(lines)

        # Defect 1: 常用数集及其记法 MUST surface in formula_notation_signals
        f_snips = " ".join(s["snippet"] for s in sigs["formula_notation_signals"])
        self.assertIn("非负整数集", f_snips)
        self.assertIn("\\mathbf{Z}", f_snips)
        self.assertIn("\\mathbf{R}", f_snips)

        # Defect 2: "除此之外，还可以用什么方式表示集合呢？" MUST surface in pedagogical_transition_signals
        q_snips = " ".join(s["snippet"] for s in sigs["pedagogical_transition_signals"])
        self.assertIn("还可以用什么方式表示集合呢", q_snips)

        # Defect 3: "集合 A 与集合 B 相等，记作 A = B" MUST surface in concept_definition_signals AND formula_notation_signals
        c_snips = " ".join(s["snippet"] for s in sigs["concept_definition_signals"])
        self.assertIn("集合 $A$ 与集合 $B$ 相等", c_snips)
        self.assertIn("集合 $A$ 为集合 $B$ 的子集", c_snips)

    def test_gleaning_gate_blocks_missed_formula_and_concept_then_passes_after_gleaning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_md = root / "mini_ch1.md"
            src_md.write_text(MINI_CH1_EXCERPT, encoding="utf-8")
            staging = root / "staging"
            out = root / "【人教版】测试册"

            code, res = run_pipeline(
                staging,
                out,
                source=src_md,
                source_id="rja-v3-test",
                source_label="人教A版高中数学·必修第一册",
                system_name="人教A-必修第一册",
                subject_code="070",
                book_title="普通高中教科书 数学 必修 第一册",
                strict_gleaning=True,
                require_lint=True,
            )
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "structure")
            self.assertTrue(Path(res["prompt_file"]).is_file())

            # Locate exact line numbers dynamically for clean test readability
            lines = normalize_source_lines(src_md.read_text(encoding="utf-8"))
            ln_of = lambda sub: next(i for i, t in enumerate(lines, 1) if sub in t)

            profile_sha = sha256_file(staging / "chunks-profile.json")
            raw_sha = sha256_file(staging / "book.raw.md")
            l_ch = ln_of("## 第一章")
            l_s11 = ln_of("## 1.1")
            l_intro11 = ln_of("在小学和初中")
            l_k1_start = ln_of("一般地，我们把研究对象")
            l_trans = ln_of("从上面的例子看到")
            l_h_roster = ln_of("## 列举法")
            l_h_desc = ln_of("## 描述法")
            l_desc_end = ln_of("这种表示集合的方法称为描述法")
            l_s12 = ln_of("## 1.2")
            l_intro12 = ln_of("两个实数之间有相等关系")
            l_sub = ln_of("一般地，对于两个集合")
            l_eq_start = ln_of("一般地，如果集合 $A$ 的任何一个元素")
            l_eq_end = ln_of("也就是说，若")

            atomic_write_json(
                staging / "structure-review.json",
                {
                    "schema_version": "chunks-structure-review/v1",
                    "profile_sha256": profile_sha,
                    "raw_markdown_sha256": raw_sha,
                    "review_method": "llm",
                    "excluded_ranges": [],
                    "chapters": [
                        {
                            "key": "ch-1",
                            "title": "第一章 集合与常用逻辑用语",
                            "heading_lines": [l_ch],
                            "sections": [
                                {
                                    "key": "sec-1.1",
                                    "title": "1.1 集合的概念",
                                    "heading_lines": [l_s11],
                                    "section_intro_range": [l_intro11, l_intro11],
                                    "lessons": [
                                        {
                                            "key": "lesson-1.1.1",
                                            "title": "集合的概念与表示方法",
                                            "learning_objective": "理解集合含义、常用数集记法及集合的列举法与描述法。",
                                            "heading_lines": [],
                                            "content_range": [l_k1_start, l_desc_end],
                                        }
                                    ],
                                    "section_exercise_sets": [],
                                },
                                {
                                    "key": "sec-1.2",
                                    "title": "1.2 集合间的基本关系",
                                    "heading_lines": [l_s12],
                                    "section_intro_range": [l_intro12, l_intro12],
                                    "lessons": [
                                        {
                                            "key": "lesson-1.2.1",
                                            "title": "集合间的基本关系",
                                            "learning_objective": "理解子集与集合相等。",
                                            "heading_lines": [],
                                            "content_range": [l_sub, l_eq_end],
                                        }
                                    ],
                                    "section_exercise_sets": [],
                                },
                            ],
                            "extension_units": [],
                            "chapter_exercise_sets": [],
                        }
                    ],
                    "formula_summaries": [],
                    "problem_taxonomies": [],
                },
            )

            # Pass 2: Chunking checkpoint with LumberChunker windows & recall_signals
            code, res = run_pipeline(staging, out, strict_gleaning=True, require_lint=True)
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "chunking")
            cjobs = load_json(staging / "chunk-jobs.json")
            self.assertEqual(cjobs["schema_version"], "chunks-jobs/v2")
            self.assertTrue(all("windows" in j and "recall_signals" in j for j in cjobs["jobs"]))

            sf_sha = sha256_file(staging / "structure-final.json")
            atomic_write_json(
                staging / "chunk-decisions.json",
                {
                    "schema_version": "chunks-decisions/v2",
                    "structure_final_sha256": sf_sha,
                    "raw_markdown_sha256": raw_sha,
                    "review_method": "llm",
                    "inline_heading_lines": [l_h_roster, l_h_desc],
                    "atoms": [
                        {
                            "local_id": "LP_intro11",
                            "kind": "problem",
                            "activity_prefix": "情境引入",
                            "title": "从小学初中实例认识集合",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "section-intro",
                            "source_range": [l_intro11, l_intro11],
                            "role_spans": [{"role": "context", "source_range": [l_intro11, l_intro11]}],
                            "reason": "1.1节引导语",
                        },
                        {
                            "local_id": "LK_meaning_sets",
                            "kind": "knowledge",
                            "title": "集合的含义与常用数集",
                            "learning_objective": "理解元素、集合、属于关系及常用数集记法。",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "teaching",
                            "source_range": [l_k1_start, l_trans - 1],
                            "role_spans": [{"role": "exposition", "source_range": [l_k1_start, l_trans - 1]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True},
                            "reason": "集合含义与常用数集",
                        },
                        {
                            "local_id": "LP_how_rep",
                            "kind": "problem",
                            "activity_prefix": "情境引入",
                            "title": "集合除了自然语言还能怎样表示",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "mid-intro",
                            "source_range": [l_trans, l_trans],
                            "role_spans": [{"role": "question", "source_range": [l_trans, l_trans]}],
                            "reason": "同时引出列举法与描述法",
                        },
                        {
                            "local_id": "LK_roster",
                            "kind": "knowledge",
                            "title": "集合的列举法表示",
                            "learning_objective": "理解列举法表示集合。",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "teaching",
                            "source_range": [l_h_roster + 1, l_h_desc - 1],
                            "role_spans": [{"role": "exposition", "source_range": [l_h_roster + 1, l_h_desc - 1]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True},
                            "reason": "列举法",
                        },
                        {
                            "local_id": "LK_builder",
                            "kind": "knowledge",
                            "title": "集合的描述法表示",
                            "learning_objective": "理解描述法及符号表示。",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "teaching",
                            "source_range": [l_h_desc + 1, l_desc_end],
                            "role_spans": [{"role": "exposition", "source_range": [l_h_desc + 1, l_desc_end]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True},
                            "reason": "描述法",
                        },
                        {
                            "local_id": "LP_intro12",
                            "kind": "problem",
                            "activity_prefix": "情境引入",
                            "title": "类比实数关系引入集合间关系",
                            "scope_key": "sec-1.2",
                            "lesson_key": "lesson-1.2.1",
                            "placement": "section-intro",
                            "source_range": [l_intro12, l_intro12],
                            "role_spans": [{"role": "context", "source_range": [l_intro12, l_intro12]}],
                            "reason": "1.2节引导语",
                        },
                        {
                            "local_id": "LK_sub_eq",
                            "kind": "knowledge",
                            "title": "子集与集合相等",
                            "learning_objective": "理解子集与集合相等的概念及双向包含判定式。",
                            "scope_key": "sec-1.2",
                            "lesson_key": "lesson-1.2.1",
                            "placement": "teaching",
                            "source_range": [l_sub, l_eq_end],
                            "role_spans": [{"role": "exposition", "source_range": [l_sub, l_eq_end]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True},
                            "reason": "子集与集合相等",
                        },
                    ],
                    "conventions": [],
                    "tips": [],
                    # LLM-authored nested pedagogical tree (NO hardcoded Python template!)
                    "lesson_layouts": {
                        "lesson-1.1.1": [
                            {"type": "heading", "level": 2, "text": "情境引入与思考"},
                            {"type": "embed", "local_id": "LP_intro11"},
                            {"type": "heading", "level": 2, "text": "知识讲解"},
                            {"type": "heading", "level": 3, "text": "集合的含义与常用数集"},
                            {"type": "embed", "local_id": "LK_meaning_sets"},
                            {"type": "heading", "level": 3, "text": "集合的表示方法"},
                            {"type": "heading", "level": 4, "text": "情境引入与思考"},
                            {"type": "embed", "local_id": "LP_how_rep"},
                            {"type": "heading", "level": 4, "text": "列举法"},
                            {"type": "embed", "local_id": "LK_roster"},
                            {"type": "heading", "level": 4, "text": "描述法"},
                            {"type": "embed", "local_id": "LK_builder"},
                        ]
                    },
                },
            )

            # Pass 3: Semantics checkpoint
            code, res = run_pipeline(staging, out, strict_gleaning=True, require_lint=True)
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "semantics")
            sjobs = load_json(staging / "semantics-jobs.json")
            self.assertGreater(sjobs["total_formula_signals"], 0)
            self.assertGreater(sjobs["total_concept_signals"], 0)

            cf_sha = sha256_file(staging / "chunk-final.json")
            # Intentionally submit an INCOMPLETE Pass 1 review missing 常用数集 formula & 集合相等 concept!
            incomplete_review = {
                "schema_version": "chunks-semantics-review/v2",
                "chunk_final_sha256": cf_sha,
                "review_method": "llm",
                "knowledge_semantics": [
                    {
                        "knowledge_local_id": "LK_meaning_sets",
                        "focus": {"text": "常用数集记作 $\\mathbf{N},\\mathbf{N}^*,\\mathbf{Z},\\mathbf{Q},\\mathbf{R}$", "excerpt": "把研究对象统称为元素"},
                        "concepts": [
                            {
                                "local_id": "LC_elem_set",
                                "subtype": "concept",
                                "title": "元素与集合",
                                "excerpt": "把研究对象统称为元素",
                                "definition": "把研究对象统称为元素，把一些元素组成的总体叫做集合。",
                            }
                        ],
                    },
                    {
                        "knowledge_local_id": "LK_roster",
                        "focus": {"text": "用花括号一一列举集合元素", "excerpt": "叫做列举法"},
                        "concepts": [
                            {
                                "local_id": "LC_roster",
                                "subtype": "concept",
                                "title": "列举法",
                                "excerpt": "叫做列举法",
                                "definition": "把集合的所有元素一一列举出来并用花括号括起来表示集合的方法叫做列举法。",
                            }
                        ],
                    },
                    {
                        "knowledge_local_id": "LK_builder",
                        "focus": {"text": "$\\{x \\in A \\mid P(x)\\}$", "excerpt": "称为描述法"},
                        "concepts": [
                            {
                                "local_id": "LC_builder",
                                "subtype": "concept",
                                "title": "描述法",
                                "excerpt": "称为描述法",
                                "definition": "把集合 $A$ 中所有具有共同特征 $P(x)$ 的元素 $x$ 表示为 $\\{x \\in A \\mid P(x)\\}$ 的方法称为描述法。",
                            }
                        ],
                    },
                    {
                        "knowledge_local_id": "LK_sub_eq",
                        "focus": {"text": "$A \\subseteq B$ 且 $B \\subseteq A \\iff A = B$", "excerpt": "就称集合 $A$ 为集合 $B$ 的子集"},
                        "concepts": [
                            {
                                "local_id": "LC_subset",
                                "subtype": "concept",
                                "title": "子集",
                                "excerpt": "就称集合 $A$ 为集合 $B$ 的子集",
                                "definition": "如果集合 $A$ 中任意一个元素都是集合 $B$ 中的元素，就称集合 $A$ 为集合 $B$ 的子集，记作 $A \\subseteq B$。",
                            }
                        ],
                    },
                ],
                "relations": [],
            }
            atomic_write_json(staging / "semantics-review.json", incomplete_review)

            # Gleaning gate MUST BLOCK and emit gleaning-job.json pointing at missed formulas & concepts!
            code, res = run_pipeline(staging, out, strict_gleaning=True, require_lint=True)
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "gleaning")
            gjob = load_json(staging / "gleaning-job.json")
            self.assertGreater(gjob["unaccounted_formula_count"], 0)
            self.assertGreater(gjob["unaccounted_concept_count"], 0)
            self.assertGreater(gjob["unaccounted_annotation_count"], 0)
            self.assertEqual(Path(res["upstream_review"]).resolve(), (staging / "chunk-decisions.json").resolve())

            # Collect all signal IDs per KP from semantics-jobs so Pass 2 Gleaning accounts for 100% of them
            kp_sigs = {j["knowledge_local_id"]: j["recall_signals"] for j in sjobs["knowledge_jobs"]}
            m_f_ids = [s["signal_id"] for s in kp_sigs["LK_meaning_sets"]["formula_notation_signals"]]
            m_c_ids = [s["signal_id"] for s in kp_sigs["LK_meaning_sets"]["concept_definition_signals"]]
            r_c_ids = [s["signal_id"] for s in kp_sigs["LK_roster"]["concept_definition_signals"]]
            r_f_ids = [s["signal_id"] for s in kp_sigs["LK_roster"]["formula_notation_signals"]]
            b_c_ids = [s["signal_id"] for s in kp_sigs["LK_builder"]["concept_definition_signals"]]
            b_f_ids = [s["signal_id"] for s in kp_sigs["LK_builder"]["formula_notation_signals"]]
            se_f_ids = [s["signal_id"] for s in kp_sigs["LK_sub_eq"]["formula_notation_signals"]]
            se_c_ids = [s["signal_id"] for s in kp_sigs["LK_sub_eq"]["concept_definition_signals"]]

            # Pass 2 Gleaning: extract ALL missed formulas & concepts + inline_anchors + multi-target motivates!
            complete_review = {
                "schema_version": "chunks-semantics-review/v2",
                "chunk_final_sha256": cf_sha,
                "review_method": "llm",
                "knowledge_semantics": [
                    {
                        "knowledge_local_id": "LK_meaning_sets",
                        "focus": {"text": "常用数集记作 $\\mathbf{N},\\mathbf{N}^*,\\mathbf{Z},\\mathbf{Q},\\mathbf{R}$", "excerpt": "把研究对象统称为元素"},
                        "concepts": [
                            {
                                "local_id": "LC_elem_set",
                                "subtype": "concept",
                                "title": "元素与集合",
                                "excerpt": "把研究对象统称为元素",
                                "covered_signal_ids": m_c_ids,
                                "definition": "一般地，把研究对象统称为元素，把一些元素组成的总体叫做集合（简称为集）。",
                            },
                            {
                                "local_id": "LC_common_sets_formula",
                                "subtype": "formula",
                                "title": "常用数集及其记法",
                                "excerpt": "全体非负整数组成的集合称为非负整数集",
                                "covered_signal_ids": m_f_ids,
                                "definition": "非负整数集（自然数集）记作 $\\mathbf{N}$；正整数集记作 $\\mathbf{N}^*$ 或 $\\mathbf{N}_+$；整数集记作 $\\mathbf{Z}$；有理数集记作 $\\mathbf{Q}$；实数集记作 $\\mathbf{R}$。",
                            },
                        ],
                        "inline_anchors": [
                            {"anchor_text": "非负整数集", "target_local_id": "LC_common_sets_formula"},
                        ],
                    },
                    {
                        "knowledge_local_id": "LK_roster",
                        "focus": {"text": "用花括号一一列举集合元素", "excerpt": "叫做列举法"},
                        "concepts": [
                            {
                                "local_id": "LC_roster",
                                "subtype": "concept",
                                "title": "列举法",
                                "excerpt": "叫做列举法",
                                "covered_signal_ids": r_c_ids + r_f_ids,
                                "definition": "把集合的所有元素一一列举出来并用花括号括起来表示集合的方法叫做列举法。",
                            }
                        ],
                    },
                    {
                        "knowledge_local_id": "LK_builder",
                        "focus": {"text": "$\\{x \\in A \\mid P(x)\\}$", "excerpt": "称为描述法"},
                        "concepts": [
                            {
                                "local_id": "LC_builder",
                                "subtype": "concept",
                                "title": "描述法",
                                "excerpt": "称为描述法",
                                "covered_signal_ids": b_c_ids,
                                "definition": "用集合中元素的共同特征表示集合的方法称为描述法。",
                            },
                            {
                                "local_id": "LC_builder_formula",
                                "subtype": "formula",
                                "title": "集合的描述法符号表达式",
                                "excerpt": "\\{x \\in A \\mid P(x)\\}",
                                "covered_signal_ids": b_f_ids,
                                "definition": "设 $A$ 是一个集合，集合 $A$ 中所有具有共同特征 $P(x)$ 的元素 $x$ 所组成的集合表示为 $\\{x \\in A \\mid P(x)\\}$。",
                            },
                        ],
                        "inline_anchors": [
                            {"anchor_text": "描述法", "target_local_id": "LC_builder"},
                        ],
                    },
                    {
                        "knowledge_local_id": "LK_sub_eq",
                        "focus": {"text": "$A \\subseteq B$ 且 $B \\subseteq A \\iff A = B$", "excerpt": "那么集合 $A$ 与集合 $B$ 相等"},
                        "concepts": [
                            {
                                "local_id": "LC_subset",
                                "subtype": "concept",
                                "title": "子集",
                                "excerpt": "就称集合 $A$ 为集合 $B$ 的子集",
                                "definition": "如果集合 $A$ 中任意一个元素都是集合 $B$ 中的元素，就称集合 $A$ 为集合 $B$ 的子集，记作 $A \\subseteq B$。",
                            },
                            {
                                "local_id": "LC_set_equality",
                                "subtype": "concept",
                                "title": "集合相等",
                                "excerpt": "那么集合 $A$ 与集合 $B$ 相等，记作 $A = B$",
                                "covered_signal_ids": se_c_ids,
                                "definition": "一般地，如果集合 $A$ 的任何一个元素都是集合 $B$ 的元素，同时集合 $B$ 的任何一个元素都是集合 $A$ 的元素，那么集合 $A$ 与集合 $B$ 相等，记作 $A = B$。",
                            },
                            {
                                "local_id": "LC_set_equality_formula",
                                "subtype": "formula",
                                "title": "集合相等的双向包含判定式",
                                "excerpt": "若 $A \\subseteq B$，且 $B \\subseteq A$，则 $A = B$",
                                "covered_signal_ids": se_f_ids,
                                "definition": "对于两个集合 $A, B$，若 $A \\subseteq B$ 且 $B \\subseteq A$，则 $A = B$。",
                            },
                        ],
                        "inline_anchors": [
                            {"anchor_text": "子集", "target_local_id": "LC_subset"},
                            {"anchor_text": "相等", "target_local_id": "LC_set_equality"},
                        ],
                    },
                ],
                "relations": [
                    {
                        "type": "motivates",
                        "from_local_id": "LP_how_rep",
                        "to_local_id": "LK_roster",
                        "evidence": {"source_range": [l_trans, l_h_desc - 1], "rationale": "共同引出列举法"},
                    },
                    {
                        "type": "motivates",
                        "from_local_id": "LP_how_rep",
                        "to_local_id": "LK_builder",
                        "evidence": {"source_range": [l_trans, l_desc_end], "rationale": "共同引出描述法"},
                    },
                ],
            }
            # A cue such as "也就是说" is a recall candidate, not an automatic tip.
            # Review this occurrence explicitly as the formula already extracted above.
            complete_review["knowledge_semantics"][-1]["signal_dispositions"] = [
                {"signal_id": signal["signal_id"], "disposition": "formula_restatement",
                 "reason": "该句重述已提取的集合相等判定公式，不是独立小提示。"}
                for signal in kp_sigs["LK_sub_eq"]["tip_analogy_signals"]
            ]
            atomic_write_json(staging / "semantics-review.json", complete_review)

            # Pass 4: Critic Lint checkpoint
            code, res = run_pipeline(staging, out, strict_gleaning=True, require_lint=True)
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "lint")
            atomic_write_json(
                staging / "lint-review.json",
                {
                    "schema_version": "chunks-lint-review/v1",
                    "chunk_final_sha256": cf_sha,
                    "semantics_final_sha256": sha256_file(staging / "semantics-final.json"),
                    "review_method": "llm",
                    "status": "passed",
                    "gleaning_verdict": "100% accounted",
                },
            )

            # Finalize & validate!
            code, res = run_pipeline(staging, out, strict_gleaning=True, require_lint=True)
            self.assertEqual(code, 0, msg=json.dumps(res, ensure_ascii=False))
            self.assertEqual(res["engine_version"], "v3-llm-gleaning")

            # Verify Defect 1 fix: 公式-常用数集及其记法.md exists in 公式/!
            self.assertTrue((out / "概念或公式/公式/公式-常用数集及其记法.md").is_file())
            self.assertTrue((out / "概念或公式/公式/公式-集合的描述法符号表达式.md").is_file())
            self.assertTrue((out / "概念或公式/公式/公式-集合相等的双向包含判定式.md").is_file())

            # Verify Defect 2 fix: LLM-authored nested H3/H4 lesson layout + multi-target motivates!
            lesson_text = (
                out / "知识串联/人教A-必修第一册/第一章 集合与常用逻辑用语/集合的概念与表示方法.md"
            ).read_text(encoding="utf-8")
            self.assertIn("### 集合的表示方法", lesson_text)
            self.assertIn("#### 情境引入与思考", lesson_text)
            self.assertIn("#### 列举法", lesson_text)
            self.assertIn("#### 描述法", lesson_text)
            prob_text = (out / "问题袋/情境引入-集合除了自然语言还能怎样表示.md").read_text(encoding="utf-8")
            self.assertIn("知识点-集合的列举法表示.md", prob_text)
            self.assertIn("知识点-集合的描述法表示.md", prob_text)

            # Verify Defect 3 fix: 概念-集合相等.md exists AND safely inline-linked in KP body!
            self.assertTrue((out / "概念或公式/概念/概念-集合相等.md").is_file())
            kp_sub_text = (out / "知识点/知识点-子集与集合相等.md").read_text(encoding="utf-8")
            self.assertIn("[子集](../%E6%A6%82%E5%BF%B5%E6%88%96%E5%85%AC%E5%BC%8F/", kp_sub_text)
            self.assertIn("[相等](../%E6%A6%82%E5%BF%B5%E6%88%96%E5%85%AC%E5%BC%8F/", kp_sub_text)

            # Verify full downstream Linker + Gate 1 + Gate 2 compatibility!
            from import_book_chunks import BookChunksImport
            from quality_gate import evaluate_gate1_chunks, evaluate_gate2_linker

            g1 = evaluate_gate1_chunks(out)
            self.assertTrue(g1["passed"], msg=json.dumps(g1, ensure_ascii=False))
            self.assertEqual(g1["score"], 100)

            vault = root / "vault"
            vault.mkdir()
            linker_res = BookChunksImport(vault, out, output="Mathmap").apply()
            linker_json = root / "linker-apply.json"
            atomic_write_json(linker_json, linker_res)
            g2 = evaluate_gate2_linker(linker_json, vault, "rja-v3-test", chunk_out=out)
            self.assertTrue(g2["passed"], msg=json.dumps(g2, ensure_ascii=False))
            self.assertTrue(g2["idempotent"])

    def test_llm_driver_request_builders_and_mock_transport(self) -> None:
        openai_cfg = LLMConfig(provider="openai", api_key="sk-test", model="gpt-4.1", base_url="https://api.example.com/v1")
        url, hdrs, body = build_http_request(openai_cfg, "sys", "usr")
        self.assertEqual(url, "https://api.example.com/v1/chat/completions")
        self.assertEqual(hdrs["Authorization"], "Bearer sk-test")
        self.assertIn("response_format", json.loads(body))

        gemini_cfg = LLMConfig(provider="gemini", api_key="gk-test", model="gemini-2.5-pro", base_url="https://gen.example.com/v1beta/models")
        gurl, _, gbody = build_http_request(gemini_cfg, "sys", "usr")
        self.assertIn("gemini-2.5-pro:generateContent", gurl)
        self.assertIn("systemInstruction", json.loads(gbody))

        def mock_transport(_url: str, _hdrs: dict[str, str], _body: bytes, _timeout: float) -> dict[str, object]:
            return {"choices": [{"message": {"content": "```json\n{\"status\": \"passed\"}\n```"}}]}

        parsed = invoke_llm_json("lint", {"demo": True}, cfg=openai_cfg, transport=mock_transport)
        self.assertEqual(parsed["status"], "passed")
        self.assertEqual(parsed["review_method"], "llm")
        self.assertEqual(extract_json_object('prefix {"ok": 1} suffix')["ok"], 1)

    def test_half_open_math_interval_does_not_swallow_image_embed(self) -> None:
        from chunks_core import rewrite_images_into_pool

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src"
            img_dir = src_dir / "images"
            img_dir.mkdir(parents=True)
            img_file = img_dir / "fig.jpg"
            img_file.write_bytes(b"fake-jpg-bytes-123")
            out_dir = root / "out"
            out_dir.mkdir()

            body = (
                "当 $y \\in (0,1]$ 时，在 $[0,+\\infty)$ 上单调，\n\n"
                "在区间[0,+∞)上亦有图如下：\n\n"
                "![](images/fig.jpg)\n"
            )
            rewritten, copied = rewrite_images_into_pool(
                body,
                source_md_dir=src_dir,
                chunk_out=out_dir,
                note_rel_path="知识点/知识点-对数.md",
                container_dir="知识点",
            )
            self.assertEqual(len(copied), 1)
            self.assertIn("attachments/", rewritten)
            self.assertNotIn("images/fig.jpg", rewritten)

    def test_prompt_token_compaction_and_delta_gleaning_and_window_safety(self) -> None:
        from llm_driver import (
            build_delta_gleaning_payload,
            compact_job_for_prompt,
            compose_stage_messages,
            measure_prompt_savings,
            merge_gleaning_delta,
        )
        from recall_scanner import build_lumber_windows, scan_double_column_anomalies

        # 1. Verify LumberChunker/PageIndex-style prompt compaction strips duplicated text & line wrappers
        chunk_job = {
            "subject_rules": "RULES " * 40,
            "jobs": [
                {
                    "job_id": "chunk-job-0001",
                    "numbered_lines": [{"line": i, "text": f"正文第 {i} 行内容 $x^{i}$" if i % 2 else ""} for i in range(1, 81)],
                    "windows": [
                        {
                            "window_index": 1,
                            "range": [1, 80],
                            "context_before": [],
                            "numbered_lines": [{"line": i, "text": f"正文第 {i} 行内容 $x^{i}$" if i % 2 else ""} for i in range(1, 81)],
                            "context_after": [],
                        }
                    ],
                }
            ],
        }
        savings = measure_prompt_savings("chunking", chunk_job)
        self.assertGreater(savings["saved_ratio"], 0.45)
        compact_payload = compact_job_for_prompt("chunking", chunk_job)
        self.assertNotIn("subject_rules", compact_payload)
        self.assertNotIn("numbered_lines", compact_payload["jobs"][0])
        self.assertIn("lines_block", compact_payload["jobs"][0]["windows"][0])
        self.assertIn("L1| 正文第 1 行内容", compact_payload["jobs"][0]["windows"][0]["lines_block"])
        sys_p, usr_p = compose_stage_messages("chunking", chunk_job)
        self.assertIn("RULES", sys_p)
        self.assertNotIn("RULES", usr_p)

        # 2. Verify delta-only gleaning payload & merge preserve existing complete KPs
        prev_rev = {
            "concepts": [
                {"local_id": "LC_done", "subtype": "concept", "title": "已完成", "source_knowledge_ids": ["LK_ok"], "covered_signal_ids": ["SIG-1"]},
                {"local_id": "LC_part", "subtype": "concept", "title": "部分完成", "source_knowledge_ids": ["LK_gap"], "covered_signal_ids": ["SIG-2"]},
            ],
            "signal_dispositions": [{"signal_id": "SIG-1", "disposition": "covered", "reason": "ok"}],
            "relations": [{"type": "prerequisite", "from_local_id": "LC_done", "to_local_id": "LC_part", "evidence": {"rationale": "r"}}],
        }
        gleaning_job = {"items_needing_gleaning": [{"knowledge_local_id": "LK_gap", "unaccounted_formula_signals": [{"signal_id": "SIG-F9"}]}]}
        delta_in = build_delta_gleaning_payload(prev_rev, gleaning_job)
        self.assertEqual(delta_in["target_knowledge_ids"], ["LK_gap"])
        self.assertIn("LK_gap", delta_in["existing_concepts_for_targets"])
        self.assertNotIn("LK_ok", delta_in["existing_concepts_for_targets"])
        merged = merge_gleaning_delta(
            prev_rev,
            {
                "concepts": [{"local_id": "LC_formula9", "subtype": "formula", "title": "补提公式", "source_knowledge_ids": ["LK_gap"], "covered_signal_ids": ["SIG-F9"]}],
                "signal_dispositions": [{"signal_id": "SIG-F9", "disposition": "formula", "reason": "added"}],
            },
        )
        self.assertEqual(len(merged["concepts"]), 3)
        self.assertEqual(len(merged["signal_dispositions"]), 2)
        self.assertEqual(len(merged["relations"]), 1)

        # 3. Verify structure-aware build_lumber_windows never cuts inside $$ math or <table> blocks & snaps before headings
        sample_lines = (
            [f"正文 {i}" for i in range(1, 51)]
            + ["$$", "a+b=c", "$$", "## 新节标题"]
            + [f"新节行 {i}" for i in range(1, 41)]
        )
        wins = build_lumber_windows(sample_lines, {"range": [1, len(sample_lines)]}, max_window_lines=60, overlap_lines=4)
        self.assertEqual(wins[0]["range"][1], 53)  # snaps right before `## 新节标题` (L54), after closing `$$` (L53)
        self.assertEqual(wins[1]["range"][0], 54)

        # 4. Verify zero-token dual-column OCR anomaly scanner
        bad_lines = [
            "## 1 集合",
            "例 1 已知...",
            "## 知识归纳",
            "解析 解得 答案 A",
            "答案 B",
            "## 3 高号项",
            "## 2 乱序回退子项",
        ]
        anomalies = scan_double_column_anomalies(bad_lines)
        kinds = {a["kind"] for a in anomalies}
        self.assertIn("heading_inside_example_stem", kinds)
        self.assertIn("multiple_answers_in_example", kinds)
        self.assertIn("duplicate_section_numbering_reset", kinds)


if __name__ == "__main__":
    unittest.main()
