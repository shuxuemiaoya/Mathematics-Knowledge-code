#!/usr/bin/env python3
"""Unit and end-to-end tests for chemistry review, rendering, and three-subject integration."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

PLUGINS = Path(__file__).resolve().parents[2]
CHUNKS_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LINKER_SCRIPTS = PLUGINS / "mathmap-linker-agent/scripts"
CURATOR_SCRIPTS = PLUGINS / "mathmap-curator-agent/scripts"
WIKI_SCRIPTS = PLUGINS / "mathmap-linker-agent/skills/mathmap-wiki/scripts"
for p in (PLUGINS, CHUNKS_SCRIPTS, LINKER_SCRIPTS, CURATOR_SCRIPTS, WIKI_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from chemistry_review import chemistry_card_body, review_chemistry
from chunks_core import atomic_write_json, sha256_file
from import_book_chunks import BookChunksImport
from link_audit import run_link_audit
from run_chunks_pipeline import run_pipeline as run_chunks_pipeline
from subject_profiles import VAULT_MARKER, subject_profile
from subject_review import prompt_context, render_card, validate_review


CHEMISTRY_TEXTBOOK = """# 第一章 物质及其变化
## 1.1 钠及其化合物
### 钠与氧气的反应
实验观察：切开金属钠后，切面迅速变暗。

常温下，金属钠与空气中的氧气反应生成白色固体氧化钠，化学方程式为 $4\\text{Na} + \\text{O}_2 = 2\\text{Na}_2\\text{O}$ 。

加热条件下，钠剧烈燃烧，发出黄色火焰，生成淡黄色固体过氧化钠，化学方程式为 $2\\text{Na} + \\text{O}_2 \\xlongequal{\\triangle} \\text{Na}_2\\text{O}_2$ 。

物质的量浓度定义为 $c = \\frac{n}{V}$ 。

练习
1. 写出钠在常温下与氧气反应的化学方程式。
解：$4\\text{Na} + \\text{O}_2 = 2\\text{Na}_2\\text{O}$ 。
"""


class ChemistryReviewTests(unittest.TestCase):
    def _sample_review(self):
        return {
            "cards": [
                {
                    "local_id": "LC_na_o2_room",
                    "kind": "reaction",
                    "title": "钠与氧气常温反应",
                    "page": 32,
                    "knowledge_local_id": "LK_na_room",
                    "excerpt": "常温下，金属钠与空气中的氧气反应生成白色固体氧化钠",
                    "body": "钠在常温空气中被缓慢氧化生成氧化钠。",
                    "equation": r"4\text{Na} + \text{O}_2 = 2\text{Na}_2\text{O}",
                    "equation_type": "普通化学方程式",
                    "reactants": "Na、O2",
                    "products": "Na2O（白色固体）",
                    "conditions": "常温、干燥空气",
                    "phenomenon": "新切面银白色金属光泽迅速变暗",
                    "scope": "常温下钠与氧气直接化合",
                },
                {
                    "local_id": "LE_na_cut",
                    "kind": "experiment",
                    "title": "金属钠切面氧化实验",
                    "page": 32,
                    "knowledge_local_id": "LK_na_room",
                    "excerpt": "切开金属钠后，切面迅速变暗。",
                    "body": "在玻璃片上用小刀切去金属钠表层并观察切面变化。",
                    "purpose": "观察金属钠的物理性质及常温下与氧气的反应现象",
                    "reagents_and_apparatus": "金属钠、滤纸、镊子、小刀、玻璃片",
                    "procedure": "用镊子取出钠，滤纸吸干煤油，在玻璃片上切开观察切面",
                    "phenomenon": "切面呈银白色光泽，很快变暗",
                    "conclusion": "钠质软且常温下易被空气中的氧气氧化为氧化钠",
                    "safety_and_conditions": "不可用手直接接触钠，剩余钠放回原试剂瓶",
                    "data_origin": "textbook",
                    "data_reference": "人教版化学必修第一册第32页实验2-1",
                },
            ],
            "formulas": {
                "LC_molarity": {
                    "nature": "定义式",
                    "conditions": "均相溶液体系，体积为溶液总体积而非溶剂体积",
                    "quantities": "c（mol/L）、n（mol）、V（L）",
                }
            },
        }

    def test_chemistry_review_and_renderer_preserve_equation_conditions_and_evidence(self):
        review = self._sample_review()
        bodies = {
            "LK_na_room": "切开金属钠后，切面迅速变暗。\n\n常温下，金属钠与空气中的氧气反应生成白色固体氧化钠"
        }
        concepts = {"LC_molarity": {"subtype": "formula"}}
        book = {"source_scope": {"printed_pages": [30, 40]}}

        validated = validate_review("chemistry", {"subject_review": review}, bodies, concepts, book)
        self.assertEqual(validated, review)

        reaction_md = render_card("chemistry", review["cards"][0])
        self.assertIn(r"4\text{Na} + \text{O}_2 = 2\text{Na}_2\text{O}", reaction_md)
        self.assertIn("**反应条件**　常温、干燥空气", reaction_md)
        self.assertIn("**原文依据**　第 32 页：常温下，金属钠与空气中的氧气反应生成白色固体氧化钠", reaction_md)

        exp_md = render_card("chemistry", review["cards"][1])
        self.assertIn("**试剂与装置**　金属钠、滤纸、镊子、小刀、玻璃片", exp_md)
        self.assertIn("**数据来源**　教材数据。人教版化学必修第一册第32页实验2-1", exp_md)
        self.assertIn("subject_review", prompt_context("chemistry")["subject_rules"])

    def test_chemistry_review_rejects_missing_evidence_conditions_or_invalid_equation_type(self):
        review = self._sample_review()
        bodies = {
            "LK_na_room": "切开金属钠后，切面迅速变暗。\n\n常温下，金属钠与空气中的氧气反应生成白色固体氧化钠"
        }
        concepts = {"LC_molarity": {"subtype": "formula"}}
        book = {"source_scope": {"printed_pages": [30, 40]}}

        bad_type = copy.deepcopy(review)
        bad_type["cards"][0]["equation_type"] = "未知方程式"
        with self.assertRaisesRegex(ValueError, "方程式类型无效"):
            review_chemistry(bad_type, bodies, concepts, book)

        bad_excerpt = copy.deepcopy(review)
        bad_excerpt["cards"][0]["excerpt"] = "原文不存在这句话"
        with self.assertRaisesRegex(ValueError, "原文证据"):
            review_chemistry(bad_excerpt, bodies, concepts, book)

        bad_origin = copy.deepcopy(review)
        bad_origin["cards"][1].pop("data_reference")
        with self.assertRaisesRegex(ValueError, "data_reference"):
            review_chemistry(bad_origin, bodies, concepts, book)

        bad_unbalanced = copy.deepcopy(review)
        bad_unbalanced["cards"][0]["balanced"] = False
        with self.assertRaisesRegex(ValueError, "unbalanced_note"):
            review_chemistry(bad_unbalanced, bodies, concepts, book)

        bad_page = copy.deepcopy(review)
        bad_page["cards"][0]["page"] = 99
        with self.assertRaisesRegex(ValueError, "教材页码"):
            review_chemistry(bad_page, bodies, concepts, book)

    def test_chemistry_end_to_end_pipeline_preserves_distinct_condition_identities(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            src_md = root / "chem_book.md"
            src_md.write_text(CHEMISTRY_TEXTBOOK, encoding="utf-8")
            staging = root / "staging"
            chunks = root / "【人教版】高中化学必修第一册"
            vault = root / "chem_vault"
            (vault / "Mathmap").mkdir(parents=True)
            (vault / VAULT_MARKER).write_text(json.dumps({"subject": "chemistry"}), encoding="utf-8")

            code, _ = run_chunks_pipeline(
                staging,
                chunks,
                source=src_md,
                subject="chemistry",
                source_id="rj-chem-b1-test",
                source_label="人教版化学必修第一册",
                system_name="人教-化学必修第一册",
                source_scope={"printed_pages": [32, 35]},
                layout_contract="hierarchical-v1",
            )
            self.assertEqual(code, 2)

            profile_sha = sha256_file(staging / "chunks-profile.json")
            raw_sha = sha256_file(staging / "book.raw.md")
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
                            "title": "第一章 物质及其变化",
                            "heading_lines": [1],
                            "sections": [
                                {
                                    "key": "sec-1.1",
                                    "title": "1.1 钠及其化合物",
                                    "heading_lines": [2],
                                    "lessons": [
                                        {
                                            "key": "lesson-1.1.1",
                                            "title": "钠与氧气的反应",
                                            "learning_objective": "区分钠与氧气在常温与加热条件下的不同产物及实验现象。",
                                            "heading_lines": [3],
                                            "content_range": [4, 14],
                                        }
                                    ],
                                    "section_exercise_sets": [],
                                }
                            ],
                            "extension_units": [],
                            "chapter_exercise_sets": [],
                        }
                    ],
                },
            )
            code, _ = run_chunks_pipeline(staging, chunks)
            self.assertEqual(code, 2)

            sf_sha = sha256_file(staging / "structure-final.json")
            atomic_write_json(
                staging / "chunk-decisions.json",
                {
                    "schema_version": "chunks-decisions/v1",
                    "structure_final_sha256": sf_sha,
                    "raw_markdown_sha256": raw_sha,
                    "review_method": "llm",
                    "inline_heading_lines": [12],
                    "atoms": [
                        {
                            "local_id": "LP_na_obs",
                            "kind": "problem",
                            "activity_prefix": "实验观察",
                            "problem_role": "phenomenon",
                            "title": "金属钠切面变暗现象",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "leading-problem",
                            "source_range": [4, 4],
                            "role_spans": [{"role": "context", "source_range": [4, 4]}],
                            "reason": "实验现象引入常温氧化反应",
                        },
                        {
                            "local_id": "LK_na_room",
                            "kind": "knowledge",
                            "title": "钠与氧气的反应（常温条件）",
                            "learning_objective": "掌握常温下钠与氧气生成氧化钠的反应条件、现象与方程式。",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "teaching",
                            "source_range": [6, 6],
                            "role_spans": [{"role": "exposition", "source_range": [6, 6]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True, "rationale": "完整陈述常温反应条件与产物"},
                            "reason": "常温条件下的独立知识点",
                        },
                        {
                            "local_id": "LK_na_heat",
                            "kind": "knowledge",
                            "title": "钠与氧气的反应（加热条件）",
                            "learning_objective": "掌握加热条件下钠与氧气生成过氧化钠的反应条件、现象与方程式。",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "placement": "teaching",
                            "source_range": [8, 10],
                            "role_spans": [{"role": "exposition", "source_range": [8, 10]}],
                            "independence_review": {"subject": "closed", "can_study_independently": True, "rationale": "完整陈述加热反应条件、产物与公式"},
                            "reason": "加热条件改变导致产物与结论不同，保留独立知识点身份",
                        },
                        {
                            "local_id": "LQ_ex1",
                            "kind": "question",
                            "question_role": "lesson-practice",
                            "title": "练习1",
                            "scope_key": "sec-1.1",
                            "lesson_key": "lesson-1.1.1",
                            "source_range": [13, 13],
                            "role_spans": [{"role": "question", "source_range": [13, 13]}],
                            "knowledge_local_ids": ["LK_na_room"],
                            "reason": "本节练习题",
                        },
                        {
                            "local_id": "LA_ex1",
                            "kind": "answer",
                            "question_local_id": "LQ_ex1",
                            "scope_key": "sec-1.1",
                            "source_range": [14, 14],
                            "role_spans": [{"role": "exposition", "source_range": [14, 14]}],
                            "tail_boundary_check": "第14行解答结束，未吞并正文。",
                            "reason": "对应练习解析",
                        },
                    ],
                    "lesson_layouts": {
                        "lesson-1.1.1": [
                            {"type": "heading", "level": 2, "text": "情境引入与思考"},
                            {"type": "embed", "local_id": "LP_na_obs"},
                            {"type": "heading", "level": 2, "text": "知识讲解"},
                            {"type": "heading", "level": 3, "text": "常温与加热下的反应规律"},
                            {"type": "embed", "local_id": "LK_na_room"},
                            {"type": "embed", "local_id": "LK_na_heat"},
                            {"type": "heading", "level": 2, "text": "本节练习"},
                            {"type": "embed", "local_id": "LQ_ex1"},
                        ]
                    },
                },
            )
            code, _ = run_chunks_pipeline(staging, chunks)
            self.assertEqual(code, 2)

            cf_sha = sha256_file(staging / "chunk-final.json")
            atomic_write_json(
                staging / "semantics-review.json",
                {
                    "schema_version": "chunks-semantics-review/v1",
                    "chunk_final_sha256": cf_sha,
                    "review_method": "llm",
                    "knowledge_semantics": [
                        {
                            "knowledge_local_id": "LK_na_room",
                            "concepts": [],
                            "focus": {
                                "text": r"常温下 $4\text{Na} + \text{O}_2 = 2\text{Na}_2\text{O}$ 生成白色固体氧化钠。",
                                "excerpt": "常温下，金属钠与空气中的氧气反应生成白色固体氧化钠",
                            },
                        },
                        {
                            "knowledge_local_id": "LK_na_heat",
                            "concepts": [
                                {
                                    "local_id": "LC_molarity",
                                    "subtype": "formula",
                                    "title": "物质的量浓度公式",
                                    "excerpt": r"物质的量浓度定义为 $c = \frac{n}{V}$ 。",
                                    "definition": r"物质的量浓度定义为 $c = \frac{n}{V}$ 。",
                                }
                            ],
                            "focus": {
                                "text": r"加热下 $2\text{Na} + \text{O}_2 \xlongequal{\triangle} \text{Na}_2\text{O}_2$ 生成淡黄色固体过氧化钠。",
                                "excerpt": "加热条件下，钠剧烈燃烧，发出黄色火焰，生成淡黄色固体过氧化钠",
                            },
                        },
                    ],
                    "subject_review": {
                        "cards": [
                            {
                                "local_id": "LC_rxn_na_room",
                                "kind": "reaction",
                                "title": "钠与氧气常温反应",
                                "page": 32,
                                "knowledge_local_id": "LK_na_room",
                                "excerpt": "常温下，金属钠与空气中的氧气反应生成白色固体氧化钠",
                                "body": "常温下钠被空气中氧气缓慢氧化为白色氧化钠。",
                                "equation": r"4\text{Na} + \text{O}_2 = 2\text{Na}_2\text{O}",
                                "equation_type": "普通化学方程式",
                                "reactants": "Na、O2",
                                "products": "Na2O",
                                "conditions": "常温",
                                "phenomenon": "切面迅速变暗",
                                "scope": "常温干燥或一般空气条件",
                            },
                            {
                                "local_id": "LC_rxn_na_heat",
                                "kind": "reaction",
                                "title": "钠与氧气加热反应",
                                "page": 33,
                                "knowledge_local_id": "LK_na_heat",
                                "excerpt": "加热条件下，钠剧烈燃烧，发出黄色火焰，生成淡黄色固体过氧化钠",
                                "body": "加热条件下钠剧烈燃烧生成淡黄色固体过氧化钠。",
                                "equation": r"2\text{Na} + \text{O}_2 \xlongequal{\triangle} \text{Na}_2\text{O}_2",
                                "equation_type": "普通化学方程式",
                                "reactants": "Na、O2",
                                "products": "Na2O2",
                                "conditions": "加热（△）",
                                "phenomenon": "剧烈燃烧，发出黄色火焰，生成淡黄色固体",
                                "scope": "加热燃烧条件（条件改变导致产物不同）",
                            },
                            {
                                "local_id": "LE_na_room_exp",
                                "kind": "experiment",
                                "title": "钠切面常温氧化实验",
                                "page": 32,
                                "knowledge_local_id": "LK_na_room",
                                "excerpt": "常温下，金属钠与空气中的氧气反应生成白色固体氧化钠",
                                "body": "验证钠在常温空气中迅速氧化生成氧化钠。",
                                "purpose": "验证钠在常温空气中易被氧化",
                                "reagents_and_apparatus": "金属钠、小刀、玻璃片、滤纸、镊子",
                                "procedure": "切开金属钠观察新切面颜色变化",
                                "phenomenon": "银白色切面迅速变暗",
                                "conclusion": "钠在常温下与氧气反应生成氧化钠",
                                "safety_and_conditions": "镊子取用，切勿用手接触",
                                "data_origin": "textbook",
                                "data_reference": "教材第32页实验",
                            },
                        ],
                        "formulas": {
                            "LC_molarity": {
                                "nature": "定义式",
                                "conditions": "均相溶液，V为溶液体积",
                                "quantities": "c（mol/L）、n（mol）、V（L）",
                            }
                        },
                    },
                    "relations": [
                        {
                            "type": "motivates",
                            "from_local_id": "LP_na_obs",
                            "to_local_id": "LK_na_room",
                            "evidence": {"rationale": "切面变暗现象引出常温氧化反应"},
                        },
                        {
                            "type": "involves_reaction",
                            "from_local_id": "LK_na_room",
                            "to_local_id": "LC_rxn_na_room",
                            "evidence": {"rationale": "常温知识点对应氧化钠反应式", "page": 32},
                        },
                        {
                            "type": "involves_reaction",
                            "from_local_id": "LK_na_heat",
                            "to_local_id": "LC_rxn_na_heat",
                            "evidence": {"rationale": "加热知识点对应过氧化钠反应式", "page": 33},
                        },
                        {
                            "type": "supports",
                            "from_local_id": "LE_na_room_exp",
                            "to_local_id": "LC_rxn_na_room",
                            "evidence": {"rationale": "切面变暗实验验证常温氧化钠反应", "page": 32},
                        },
                    ],
                },
            )
            code, result = run_chunks_pipeline(staging, chunks)
            self.assertEqual(code, 0, result)
            self.assertEqual(result["audit"]["status"], "passed", result["audit"])

            # Verify derived chemistry cards materialized with equations, conditions, and evidence
            rxn_room = chunks / "化学反应/化学反应-钠与氧气常温反应.md"
            rxn_heat = chunks / "化学反应/化学反应-钠与氧气加热反应.md"
            exp_room = chunks / "实验/实验-钠切面常温氧化实验.md"
            self.assertTrue(rxn_room.is_file() and rxn_heat.is_file() and exp_room.is_file())
            self.assertIn(r"4\text{Na} + \text{O}_2 = 2\text{Na}_2\text{O}", rxn_room.read_text(encoding="utf-8"))
            self.assertIn(r"2\text{Na} + \text{O}_2 \xlongequal{\triangle} \text{Na}_2\text{O}_2", rxn_heat.read_text(encoding="utf-8"))

            # Import into Chemistry vault via Linker and verify replay idempotence
            importer = BookChunksImport(vault, chunks)
            applied = importer.apply()
            self.assertFalse(applied["errors"] or applied["conflicts"], applied)
            replay = BookChunksImport(vault, chunks).report()
            self.assertEqual(replay["changes"], [])

            # Both distinct-condition knowledge atoms and reactions keep independent global IDs
            k_room_id = importer.units["LK_na_room"]["global_id"]
            k_heat_id = importer.units["LK_na_heat"]["global_id"]
            c_room_id = importer.units["LC_rxn_na_room"]["global_id"]
            c_heat_id = importer.units["LC_rxn_na_heat"]["global_id"]
            self.assertNotEqual(k_room_id, k_heat_id)
            self.assertNotEqual(c_room_id, c_heat_id)
            self.assertTrue(c_room_id.startswith("C"))
            self.assertTrue(importer.units["LE_na_room_exp"]["global_id"].startswith("E"))

            # Vault cards preserve equation, conditions, and source evidence; zero broken links
            vault_rxn = (vault / "Mathmap/化学反应/化学反应-钠与氧气加热反应.md").read_text(encoding="utf-8")
            self.assertIn("**反应条件**　加热（△）", vault_rxn)
            self.assertIn("**原文依据**　第 33 页：加热条件下，钠剧烈燃烧", vault_rxn)
            self.assertEqual(run_link_audit(vault)["broken_link_count"], 0)

            # Wiki compiles cleanly for Chemistry vault with both condition-distinct Ks preserved
            from mathmap_wiki import compile_graph, warehouse
            _, pages, wiki_result = compile_graph(warehouse(vault / "Mathmap"))
            self.assertTrue(wiki_result["passed"], wiki_result)
            self.assertIn(k_room_id, pages)
            self.assertIn(k_heat_id, pages)

            # Subject registry confirms all three subjects have clean isolated profiles
            self.assertEqual(subject_profile("math")["code"], "070")
            self.assertEqual(subject_profile("physics")["reviewer"], "physics_review:review_physics")
            self.assertEqual(subject_profile("chemistry")["reviewer"], "chemistry_review:review_chemistry")
            self.assertEqual(subject_profile("chemistry")["card_renderer"], "chemistry_review:chemistry_card_body")


if __name__ == "__main__":
    unittest.main()
