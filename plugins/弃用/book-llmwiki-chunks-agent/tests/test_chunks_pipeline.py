#!/usr/bin/env python3
"""End-to-end tests for book-llmwiki-chunks-agent modeling Chapter 2 Section 2.1 gold standard."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from chunks_core import atomic_write_json, load_json, sha256_file
from run_chunks_pipeline import run_pipeline

SAMPLE_TEXTBOOK = """# 目录
第二章 直线和圆的方程 ... 51

# 第二章 直线和圆的方程
## 2.1 直线的倾斜角与斜率
我们知道，点是构成直线的基本元素。在平面直角坐标系中，可以用坐标表示点，那么，如何用坐标表示直线呢？

### 2.1.1 倾斜角与斜率
思考
确定一条直线的几何要素是什么？如何利用坐标系确定直线的位置？

两点确定一条直线，一点和一个方向也可以确定一条直线。我们规定，当直线与 $x$ 轴平行或重合时，它的倾斜角为 $0^\\circ$。

我们把一条直线的倾斜角 $\\alpha$ 的正切值叫做这条直线的斜率，记作 $k = \\tan\\alpha$。
倾斜角是 $90^\\circ$ 的直线没有斜率。日常生活中常用坡度表示倾斜面的倾斜程度，当倾斜角为锐角时斜率与坡度类似。
如果直线经过两点 $P_1(x_1,y_1)$、$P_2(x_2,y_2)$（$x_1\\ne x_2$），那么斜率公式为 $k = \\frac{y_2-y_1}{x_2-x_1}$。

思考
当直线的倾斜角由 $0^\\circ$ 逐渐增大到 $180^\\circ$ 时，斜率如何变化？

例 1 已知 $A(3,2)$，$B(-4,1)$，求直线 $AB$ 的斜率并判断倾斜角类型。
解：直线 $AB$ 的斜率 $k_{AB} = \\frac{1-2}{-4-3} = \\frac{1}{7} > 0$，故倾斜角为锐角。

练习
1. 已知直线过点 $(0,0)$ 和 $(1,1)$，求斜率。
2. 已知直线倾斜角为 $45^\\circ$，求斜率。

### 习题2.1
1. 求经过点 $M(1,2)$、$N(3,6)$ 的直线斜率。
"""


class TestChunksPipeline(unittest.TestCase):
    def test_end_to_end_chapter2_style_output_zero_canvas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_md = root / "sample_book.md"
            src_md.write_text(SAMPLE_TEXTBOOK, encoding="utf-8")
            staging = root / "staging"
            out = root / "chunk_out"

            # Checkpoint 1: structure review required
            code, res = run_pipeline(
                staging,
                out,
                source=src_md,
                source_id="rja-test-ch2",
                source_label="高中选择性必修 第一册·人教A版数学",
                system_name="人教A-选择性必修第一册",
                subject_code="070",
            )
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "structure")

            profile_sha = sha256_file(staging / "chunks-profile.json")
            raw_sha = sha256_file(staging / "book.raw.md")
            structure_review = {
                "schema_version": "chunks-structure-review/v1",
                "profile_sha256": profile_sha,
                "raw_markdown_sha256": raw_sha,
                "review_method": "llm",
                "excluded_ranges": [{"start": 1, "end": 2, "reason": "印刷目录"}],
                "chapters": [
                    {
                        "key": "ch-2",
                        "title": "第二章 直线和圆的方程",
                        "heading_lines": [4],
                        "sections": [
                            {
                                "key": "sec-2.1",
                                "title": "2.1 直线的倾斜角与斜率",
                                "heading_lines": [5],
                                "section_intro_range": [6, 6],
                                "lessons": [
                                    {
                                        "key": "lesson-2.1.1",
                                        "title": "直线的倾斜角与斜率",
                                        "learning_objective": "理解确定直线的几何要素以及倾斜角与斜率概念。",
                                        "heading_lines": [8],
                                        "content_range": [9, 27],
                                    }
                                ],
                                "section_exercise_sets": [
                                    {
                                        "key": "ex-2.1",
                                        "title": "习题2.1",
                                        "heading_lines": [28],
                                        "content_range": [29, 29],
                                    }
                                ],
                            }
                        ],
                        "extension_units": [],
                        "chapter_exercise_sets": [],
                    }
                ],
                "formula_summaries": [],
                "problem_taxonomies": [],
            }
            atomic_write_json(staging / "structure-review.json", structure_review)

            # Checkpoint 2: chunking decisions required
            code, res = run_pipeline(staging, out)
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "chunking")

            sf_sha = sha256_file(staging / "structure-final.json")
            chunk_decisions = {
                "schema_version": "chunks-decisions/v1",
                "structure_final_sha256": sf_sha,
                "raw_markdown_sha256": raw_sha,
                "review_method": "llm",
                "inline_heading_lines": [24],
                "atoms": [
                    {
                        "local_id": "LP_sec21_intro",
                        "kind": "problem",
                        "activity_prefix": "情境引入",
                        "title": "确定直线位置的几何要素",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "placement": "section-intro",
                        "source_range": [6, 6],
                        "role_spans": [{"role": "context", "source_range": [6, 6]}],
                        "reason": "2.1节总引导语",
                    },
                    {
                        "local_id": "LP_lead_1",
                        "kind": "problem",
                        "activity_prefix": "思考",
                        "title": "确定一条直线的几何要素与位置",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "placement": "leading-problem",
                        "source_range": [9, 10],
                        "role_spans": [{"role": "question", "source_range": [9, 10]}],
                        "reason": "前置思考",
                    },
                    {
                        "local_id": "LK_geom_tilt",
                        "kind": "knowledge",
                        "title": "一点和一个方向确定一条直线与倾斜角",
                        "learning_objective": "理解确定直线的几何要素与倾斜角约定。",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "placement": "teaching",
                        "source_range": [12, 12],
                        "role_spans": [{"role": "exposition", "source_range": [12, 12]}],
                        "independence_review": {
                            "subject": "closed",
                            "conditions_notation": "closed",
                            "figures_references": "not-needed",
                            "reasoning_conclusion": "closed",
                            "can_study_independently": True,
                            "rationale": "完整陈述几何要素及平行x轴倾斜角规定",
                        },
                        "reason": "独立目标1",
                    },
                    {
                        "local_id": "LK_slope_def",
                        "kind": "knowledge",
                        "title": "直线斜率的定义与两点斜率公式",
                        "learning_objective": "掌握直线斜率定义与两点斜率公式。",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "placement": "teaching",
                        "source_range": [14, 16],
                        "role_spans": [{"role": "exposition", "source_range": [14, 16]}],
                        "independence_review": {
                            "subject": "closed",
                            "conditions_notation": "closed",
                            "figures_references": "not-needed",
                            "reasoning_conclusion": "closed",
                            "can_study_independently": True,
                            "rationale": "定义斜率并给出两点公式及x1!=x2条件",
                        },
                        "reason": "独立目标2",
                    },
                    {
                        "local_id": "LP_post_1",
                        "kind": "problem",
                        "activity_prefix": "思考",
                        "title": "直线的倾斜角增大时斜率的变化规律",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "placement": "post-problem",
                        "source_range": [18, 19],
                        "role_spans": [{"role": "question", "source_range": [18, 19]}],
                        "reason": "后置思考",
                    },
                    {
                        "local_id": "LQ_ex1",
                        "kind": "question",
                        "question_role": "worked-example",
                        "title": "例1",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "placement": "teaching-example",
                        "source_range": [21, 21],
                        "role_spans": [{"role": "question", "source_range": [21, 21]}],
                        "knowledge_local_ids": ["LK_slope_def"],
                        "reason": "例1题干",
                    },
                    {
                        "local_id": "LA_ex1",
                        "kind": "answer",
                        "question_local_id": "LQ_ex1",
                        "scope_key": "sec-2.1",
                        "source_range": [22, 22],
                        "role_spans": [{"role": "exposition", "source_range": [22, 22]}],
                        "tail_boundary_check": "第22行完成锐角判定，第25行起为课后练习，未吞并正文。",
                        "reason": "例1解析",
                    },
                    {
                        "local_id": "LQ_prac1",
                        "kind": "question",
                        "question_role": "lesson-practice",
                        "title": "练习1",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "source_range": [25, 25],
                        "role_spans": [{"role": "question", "source_range": [25, 25]}],
                        "knowledge_local_ids": ["LK_slope_def"],
                        "reason": "随堂练习1",
                    },
                    {
                        "local_id": "LQ_prac2",
                        "kind": "question",
                        "question_role": "lesson-practice",
                        "title": "练习2",
                        "scope_key": "sec-2.1",
                        "lesson_key": "lesson-2.1.1",
                        "source_range": [26, 26],
                        "role_spans": [{"role": "question", "source_range": [26, 26]}],
                        "knowledge_local_ids": ["LK_slope_def"],
                        "reason": "随堂练习2",
                    },
                    {
                        "local_id": "LQ_sec_ex1",
                        "kind": "question",
                        "question_role": "section-exercise",
                        "title": "习题2.1第1题",
                        "scope_key": "ex-2.1",
                        "source_range": [29, 29],
                        "role_spans": [{"role": "question", "source_range": [29, 29]}],
                        "knowledge_local_ids": ["LK_slope_def"],
                        "reason": "习题2.1",
                    },
                ],
                "conventions": [
                    {
                        "local_id": "LR_no_slope_90",
                        "title": "倾斜角为90°的直线没有斜率",
                        "category": "补充规定",
                        "source_knowledge_ids": ["LK_slope_def"],
                        "source_range": [15, 15],
                        "body": "倾斜角是 $90^\\circ$ 的直线没有斜率，倾斜角不是 $90^\\circ$ 的直线都有斜率。",
                        "reason": "明确斜率不存在情形",
                    }
                ],
                "tips": [
                    {
                        "local_id": "LT_grade_analogy",
                        "title": "坡度与锐角直线斜率的生活类比",
                        "category": "生活类比",
                        "tags": ["生活类比", "教材边注"],
                        "lesson_key": "lesson-2.1.1",
                        "insert_after_local_id": "LK_slope_def",
                        "source_knowledge_ids": ["LK_slope_def"],
                        "source_range": [15, 15],
                        "body": "日常生活中常用坡度表示倾斜面的倾斜程度，当直线倾斜角为锐角时斜率与坡度类似。",
                        "reason": "生活直观类比",
                    }
                ],
            }
            atomic_write_json(staging / "chunk-decisions.json", chunk_decisions)

            # Checkpoint 3: semantics review required
            code, res = run_pipeline(staging, out)
            self.assertEqual(code, 2)
            self.assertEqual(res["stage"], "semantics")

            cf_sha = sha256_file(staging / "chunk-final.json")
            semantics_review = {
                "schema_version": "chunks-semantics-review/v1",
                "chunk_final_sha256": cf_sha,
                "review_method": "llm",
                "knowledge_semantics": [
                    {
                        "knowledge_local_id": "LK_geom_tilt",
                        "focus": {"text": "一点和一个方向确定一条直线", "excerpt": "一点和一个方向也可以确定一条直线"},
                        "concepts": [
                            {
                                "local_id": "LC_point_dir",
                                "subtype": "concept",
                                "title": "一点和一个方向确定一条直线",
                                "excerpt": "一点和一个方向也可以确定一条直线",
                                "definition": "在平面直角坐标系中，一个定点和一个确定的方向唯一确定一条直线。",
                            }
                        ],
                    },
                    {
                        "knowledge_local_id": "LK_slope_def",
                        "focus": {"text": "$k=\\tan\\alpha$（$\\alpha\\ne 90^\\circ$）", "excerpt": "叫做这条直线的斜率"},
                        "concepts": [
                            {
                                "local_id": "LC_slope",
                                "subtype": "concept",
                                "title": "直线的斜率",
                                "excerpt": "叫做这条直线的斜率",
                                "definition": "把倾斜角 $\\alpha \\ne 90^\\circ$ 的直线的倾斜角正切值叫做这条直线的斜率，记作 $k=\\tan\\alpha$。",
                            },
                            {
                                "local_id": "LC_two_point_slope",
                                "subtype": "formula",
                                "title": "过两点的直线斜率公式",
                                "excerpt": "斜率公式为",
                                "definition": "经过两点 $P_1(x_1,y_1)$、$P_2(x_2,y_2)$（$x_1\\ne x_2$）的直线斜率公式为 $k=\\frac{y_2-y_1}{x_2-x_1}$。",
                            },
                        ],
                    },
                ],
                "relations": [
                    {
                        "type": "prerequisite",
                        "from_local_id": "LK_geom_tilt",
                        "to_local_id": "LK_slope_def",
                        "evidence": {"source_range": [12, 14], "rationale": "斜率用倾斜角定义"},
                    },
                    {
                        "type": "motivates",
                        "from_local_id": "LP_lead_1",
                        "to_local_id": "LK_geom_tilt",
                        "evidence": {"source_range": [9, 12], "rationale": "引出几何要素"},
                    },
                ],
            }
            atomic_write_json(staging / "semantics-review.json", semantics_review)

            # Final run -> exit 0!
            code, res = run_pipeline(staging, out)
            self.assertEqual(code, 0, msg=json.dumps(res, ensure_ascii=False))
            self.assertEqual(res["status"], "passed")
            self.assertEqual(list(out.rglob("*.canvas")), [])

            # Check 11-dir unified naming outputs
            self.assertTrue((out / "知识点/知识点-直线斜率的定义与两点斜率公式.md").is_file())
            self.assertTrue((out / "概念或公式/概念/概念-直线的斜率.md").is_file())
            self.assertTrue((out / "概念或公式/公式/公式-过两点的直线斜率公式.md").is_file())
            self.assertTrue((out / "概念或公式/重点/重点-直线斜率的定义与两点斜率公式.md").is_file())
            self.assertTrue((out / "约定与规定/约定-倾斜角为90°的直线没有斜率.md").is_file())
            self.assertTrue((out / "小提示/小提示-坡度与锐角直线斜率的生活类比.md").is_file())
            self.assertTrue((out / "问题袋/情境引入-确定直线位置的几何要素.md").is_file())
            self.assertTrue((out / "问题袋/思考-确定一条直线的几何要素与位置.md").is_file())
            self.assertTrue((out / "习题/LQ070000000001.md").is_file())
            self.assertTrue((out / "习题/解析/LA070000000001-01.md").is_file())
            self.assertTrue((out / "组织层/人教A-选择性必修第一册.md").is_file())
            self.assertTrue(
                (out / "知识串联/人教A-选择性必修第一册/第二章 直线和圆的方程/直线的倾斜角与斜率.md").is_file()
            )
            self.assertTrue(
                (out / "题型/按章节分类/人教A-选择性必修第一册/第二章 直线和圆的方程/直线的倾斜角与斜率练习.md").is_file()
            )
            self.assertTrue(
                (out / "题型/按章节分类/人教A-选择性必修第一册/第二章 直线和圆的方程/习题2.1.md").is_file()
            )
            # Optional dirs absent when source has none
            self.assertFalse((out / "公式总结").exists())
            self.assertFalse((out / "问题归类").exists())

            # Verify structured report for mathmap-linker-agent
            report = load_json(out / "chunking-report.json")
            self.assertEqual(report["schema_version"], "book-chunks-report/v1")
            self.assertEqual(report["canvas_included"], False)
            self.assertEqual(report["body_immutability"], "strict-verbatim")
            self.assertEqual(report["quality_audit"]["status"], "passed")
            self.assertEqual(report["directory_summary"]["知识点"], 2)
            self.assertEqual(report["directory_summary"]["概念或公式/重点"], 2)
            self.assertEqual(report["directory_summary"]["习题"], 4)
            self.assertEqual(report["directory_summary"]["习题/解析"], 1)
            # Full cover-to-cover readable book directly at chunk_out root & single-file 组织层/<system_name>.md (no chapter subdirs)
            reader = report["full_book_reader"]
            self.assertNotIn("/", reader["root_path"])
            self.assertTrue(reader["root_path"].endswith(".md"))
            self.assertTrue((out / reader["root_path"]).is_file())
            self.assertEqual(reader["chapter_paths"], [])
            self.assertEqual([p.name for p in (out / "组织层").iterdir()], ["人教A-选择性必修第一册.md"])
            org_reader_text = (out / "组织层/人教A-选择性必修第一册.md").read_text(encoding="utf-8")
            self.assertIn("![直线的倾斜角与斜率](", org_reader_text)
            self.assertIn("![习题2.1](", org_reader_text)
            root_reader_text = (out / reader["root_path"]).read_text(encoding="utf-8")
            self.assertIn("![直线的倾斜角与斜率](", root_reader_text)
            self.assertIn("![习题2.1](", root_reader_text)
            self.assertTrue((out / "chunking-report.md").is_file())

    def test_section_exercise_fallback_learning_objective_and_single_kp_subheading(self) -> None:
        from materialize_chunks import _derive_learning_objective, _match_section_exercise_paths

        self.assertEqual(
            _derive_learning_objective("", [{"learning_objective": "掌握十万与一万的进率关系。"}]),
            "掌握十万与一万的进率关系。",
        )
        self.assertEqual(
            _derive_learning_objective("自定义目标。", [{"learning_objective": "被忽略"}]),
            "自定义目标。",
        )
        sec = {
            "lessons": [{"key": "lesson-1", "title": "十万有多大"}],
            "section_exercise_sets": [{"key": "ex-1", "title": "练一练（十万有多大）"}],
        }
        matched = _match_section_exercise_paths(
            sec,
            ["题型/按章节分类/北师大-小学四年级上册/第一单元/练一练（十万有多大）.md"],
            sec["lessons"][0],
        )
        self.assertEqual(matched, ["题型/按章节分类/北师大-小学四年级上册/第一单元/练一练（十万有多大）.md"])


if __name__ == "__main__":
    unittest.main()
