#!/usr/bin/env python3
"""Tests for book-chunks-v2 importer, strict verbatim guard, bound A<qnum>-01 IDs, and zero Canvas."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

LINKER_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
CHUNKS_SCRIPTS = Path(__file__).resolve().parents[2] / "book-cardification/scripts"
LEGACY_CHUNKS_SCRIPTS = Path(__file__).resolve().parents[3] / "弃用/book-llmwiki-chunks-agent/scripts"
LEGACY_CHUNKS_TESTS = Path(__file__).resolve().parents[3] / "弃用/book-llmwiki-chunks-agent/tests"
for p in (LINKER_SCRIPTS, CHUNKS_SCRIPTS, LEGACY_CHUNKS_SCRIPTS, LEGACY_CHUNKS_TESTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from chunk_verbatim_guard import verify_verbatim_body
from chunks_core import load_json, atomic_write_json, sha256_file
from import_book_chunks import BookChunksImport
from run_chunks_pipeline import run_pipeline as run_chunks_pipeline
from test_chunks_pipeline import SAMPLE_TEXTBOOK


def _produce_sample_chunk_package(root: Path, source_id: str = "rja-test-ch2", source_label: str = "高中选择性必修 第一册·人教A版数学") -> Path:
    src_md = root / "sample_book.md"
    src_md.write_text(SAMPLE_TEXTBOOK, encoding="utf-8")
    staging = root / f"staging_{source_id}"
    out = root / f"chunk_out_{source_id}"
    code, _ = run_chunks_pipeline(
        staging,
        out,
        source=src_md,
        source_id=source_id,
        source_label=source_label,
        system_name="人教A-选择性必修第一册",
        subject_code="070",
    )
    assert code == 2
    profile_sha = sha256_file(staging / "chunks-profile.json")
    raw_sha = sha256_file(staging / "book.raw.md")
    atomic_write_json(
        staging / "structure-review.json",
        {
            "schema_version": "chunks-structure-review/v1",
            "profile_sha256": profile_sha,
            "raw_markdown_sha256": raw_sha,
            "review_method": "llm",
            "excluded_ranges": [{"start": 1, "end": 2, "reason": "目录"}],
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
        },
    )
    code, _ = run_chunks_pipeline(staging, out)
    assert code == 2
    sf_sha = sha256_file(staging / "structure-final.json")
    atomic_write_json(
        staging / "chunk-decisions.json",
        {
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
                    "reason": "2.1节引导语",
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
                    "independence_review": {"subject": "closed", "can_study_independently": True, "rationale": "完整"},
                    "reason": "目标1",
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
                    "independence_review": {"subject": "closed", "can_study_independently": True, "rationale": "完整"},
                    "reason": "目标2",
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
                    "source_range": [21, 21],
                    "role_spans": [{"role": "question", "source_range": [21, 21]}],
                    "knowledge_local_ids": ["LK_slope_def"],
                    "reason": "例1",
                },
                {
                    "local_id": "LA_ex1",
                    "kind": "answer",
                    "question_local_id": "LQ_ex1",
                    "scope_key": "sec-2.1",
                    "source_range": [22, 22],
                    "role_spans": [{"role": "exposition", "source_range": [22, 22]}],
                    "tail_boundary_check": "第22行解答完毕，未吞并正文。",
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
                    "reason": "随堂1",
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
                    "reason": "随堂2",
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
                    "reason": "数学规定",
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
                    "reason": "生活类比",
                }
            ],
        },
    )
    code, _ = run_chunks_pipeline(staging, out)
    assert code == 2
    cf_sha = sha256_file(staging / "chunk-final.json")
    atomic_write_json(
        staging / "semantics-review.json",
        {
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
                        }
                    ],
                },
            ],
            "relations": [
                {
                    "type": "prerequisite",
                    "from_local_id": "LK_geom_tilt",
                    "to_local_id": "LK_slope_def",
                    "evidence": {"source_range": [12, 14], "rationale": "斜率依赖倾斜角"},
                }
            ],
        },
    )
    code, res = run_chunks_pipeline(staging, out)
    assert code == 0, res
    return out


class TestImportBookChunks(unittest.TestCase):
    def test_verbatim_guard_blocks_non_link_mutation(self) -> None:
        src = "直线斜率 $k=\\tan\\alpha$，参见 ![](解析/LA070000000001-01.md)。"
        ok_same, err = verify_verbatim_body(src, "直线斜率 $k=\\tan\\alpha$，参见 ![](解析/A070000000001-01.md)。")
        self.assertTrue(ok_same, err)

        ok_mut, err = verify_verbatim_body(src, "直线斜率 $k=\\tan\\alpha$（已擅自删改），参见 ![](解析/A070000000001-01.md)。")
        self.assertFalse(ok_mut)
        self.assertIn("chunk_body_mutated", err or "")

    def test_full_11dir_import_idempotent_zero_canvas_and_bound_answer_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chunk_out = _produce_sample_chunk_package(root)
            vault = root / "vault"
            (vault / "Mathmap").mkdir(parents=True)

            # 1. Dry-run plan
            plan = BookChunksImport(vault, chunk_out, output="Mathmap").report()
            self.assertEqual(plan["errors"], [])
            self.assertEqual(plan["conflicts"], [])
            self.assertFalse(plan["canvas_generated"])
            self.assertEqual(plan["canvas_handoff"], "mathmap-linker-agent:mathmap-canvas-fusion")
            self.assertEqual(plan["body_immutability_policy"], "preserve-chunks-verbatim/v1")
            self.assertGreater(plan["summary"]["create"], 10)

            # 2. Apply
            applied = BookChunksImport(vault, chunk_out, output="Mathmap").apply()
            self.assertTrue(applied["applied"])
            mm = vault / "Mathmap"
            self.assertEqual(list(mm.rglob("*.canvas")), [])

            # Check 11-dir unified naming & bound A070000000001-01.md
            self.assertTrue((mm / "知识点/知识点-直线斜率的定义与两点斜率公式.md").is_file())
            self.assertTrue((mm / "概念或公式/概念/概念-直线的斜率.md").is_file())
            self.assertTrue((mm / "概念或公式/重点/重点-直线斜率的定义与两点斜率公式.md").is_file())
            self.assertTrue((mm / "约定与规定/约定-倾斜角为90°的直线没有斜率.md").is_file())
            self.assertTrue((mm / "小提示/小提示-坡度与锐角直线斜率的生活类比.md").is_file())
            self.assertTrue((mm / "问题袋/情境引入-确定直线位置的几何要素.md").is_file())
            self.assertTrue((mm / "习题/Q070000000001.md").is_file())
            self.assertTrue((mm / "习题/解析/A070000000001-01.md").is_file())
            self.assertTrue((mm / "组织层/人教A-选择性必修第一册.md").is_file())
            # Import preserves the source report's actual lesson path; section
            # subdirectories are optional for a section with one lesson.
            source_report = load_json(chunk_out / "chunking-report.json")
            for lesson in source_report["lessons"]:
                self.assertTrue((mm / lesson["path"]).is_file())

            # Verify concept-ownership and article-reviews were populated for Curator Canvas
            co_files = list((mm / ".mathmap-linker/concept-ownership").glob("K*.json"))
            ar_files = list((mm / ".mathmap-linker/article-reviews").glob("K*.json"))
            self.assertEqual(len(co_files), 2)
            self.assertEqual(len(ar_files), 2)

            # Verify Q070000000001 embeds bound A070000000001-01.md verbatim
            q_text = (mm / "习题/Q070000000001.md").read_text(encoding="utf-8")
            self.assertIn("A070000000001-01.md", q_text)
            self.assertIn("例 1 已知 $A(3,2)$", q_text)

            # 3. Repeat dry-run must be strictly zero changes (idempotent!)
            repeat = BookChunksImport(vault, chunk_out, output="Mathmap").report()
            self.assertEqual(repeat["errors"], [])
            self.assertEqual(repeat["conflicts"], [])
            self.assertEqual(repeat["summary"]["create"], 0)
            self.assertEqual(repeat["summary"]["update"], 0)


if __name__ == "__main__":
    unittest.main()
