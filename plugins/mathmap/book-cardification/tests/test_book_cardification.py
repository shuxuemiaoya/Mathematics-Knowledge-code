#!/usr/bin/env python3
"""Automated unit & integration tests for Book Cardification v2 (adaptive profiles & open categories)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import parse_frontmatter, parse_page_range, serialize_frontmatter, write_json
from emit_cards import _normalize_section_key, emit_book_cards, insert_safe_inline_link
from profile_adapter import resolve_book_profile
from render_pdf_pages import render_pdf
from semantic_windows import load_window_pages
from sharded_workflow import filter_pending_jobs, plan_shard_waves, render_workflow_script
from stitch_and_crop import _join_stitched_markdown
from validate_cards import validate_book_dir
from vision_driver import prepare_windows


def _make_sample_pdf(pdf_path: Path, num_pages: int = 2) -> None:
    pages: list[Image.Image] = []
    for i in range(1, num_pages + 1):
        img = Image.new("RGB", (1200, 1600), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([80, 100, 1100, 220], fill=(230, 240, 255), outline=(40, 90, 200), width=4)
        draw.rectangle([120, 420, 620, 760], fill=(245, 245, 220), outline=(80, 80, 80), width=3)
        draw.ellipse([200, 480, 520, 700], outline=(200, 60, 60), width=4)
        draw.text((100, 140), f"Sample Book Page {i}", fill=(20, 20, 20))
        pages.append(img)
    pages[0].save(pdf_path, format="PDF", save_all=True, append_images=pages[1:])


class TestBookCardification(unittest.TestCase):
    def test_old_visual_package_rejects_duplicate_pages_and_unbound_answer_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = Path(tmp)
            work = book / "_cardification"
            write_json(work / "pages-index.json", {"selected_pages": [475, 476, 477, 478], "pages": []})
            for start in (475, 477):
                write_json(work / f"windows/window-p{start:04d}-{start+1:04d}-blocks.json",
                           {"window_id": "window-p0477-0478", "pages": [{"page_number": 477}, {"page_number": 478}]})
            with self.assertRaisesRegex(ValueError, r"Duplicate page 477.*missing=\[475, 476\]"):
                load_window_pages(work)
            (book / "书.md").write_text("# 书")
            card = {"id": "LA662", "kind": "answer", "title": "续解", "subject_code": "070",
                    "question_id": "LQ662", "来源": ["清单"]}
            (book / "解.md").write_text(serialize_frontmatter(card) + "\n\n> [!faq]- 解析\n> 续解。")
            write_json(work / "cardification-manifest.json", {"book_index_file": "书.md", "cards": [
                {**card, "rel_path": "解.md", "pages": [477]}]})
            report = work / "validation-report.json"
            report.write_text("历史报告")
            audit = validate_book_dir(book, write_report=False)
            self.assertEqual(report.read_text(), "历史报告")
            self.assertEqual({e["code"] for e in audit["errors"]},
                             {"invalid_window_coverage", "broken_question_binding"})

    def test_page_range_and_yaml_roundtrip(self) -> None:
        self.assertEqual(parse_page_range("1-3,5,7-8", 10), [1, 2, 3, 5, 7, 8])
        fm = {
            "id": "LK0123456789abcd",
            "kind": "knowledge",
            "title": "集合的含义",
            "knowledge_number": 1,
            "learning_objective": "理解集合定义。",
            "二次理解": ["[[二次理解/二次理解-集合本质.md]]"],
            "知识属性": "总结",
        }
        serialized = serialize_frontmatter(fm)
        parsed, keys, body = parse_frontmatter(serialized + "\n\n正文内容")
        self.assertEqual(parsed["id"], fm["id"])
        self.assertEqual(parsed["knowledge_number"], 1)
        self.assertEqual(parsed["二次理解"], ["[[二次理解/二次理解-集合本质.md]]"])
        self.assertEqual(parsed["知识属性"], "总结")
        self.assertEqual(keys[0], "id")
        self.assertEqual(body, "正文内容")

    def test_safe_inline_link_skips_math(self) -> None:
        md = "若元素 $集合 \\in A$，则我们称集合是确定的。"
        linked = insert_safe_inline_link(md, "集合", "../概念或公式/概念/概念-集合.md")
        self.assertIn("$集合 \\in A$", linked)
        self.assertIn("[集合](../概念或公式/概念/概念-集合.md)", linked)

    def test_orchestrator_processing_plan_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "processing-plan.json"
            # Pure summary knowledge handbook -> summary-checklist
            write_json(
                plan_path,
                {
                    "document_genre": "summary-knowledge",
                    "document_subtype": "summary-knowledge-only",
                    "knowledge_profile": {"kind": "summary"},
                    "question_profile": {"exercise_organization": "none"},
                },
            )
            profile, meta = resolve_book_profile(book_type="auto", processing_plan_path=plan_path)
            self.assertEqual(profile.book_type, "summary-checklist")
            self.assertFalse(profile.extract_derived)
            self.assertEqual(meta["source"], "orchestrator-processing-plan")

            # Summary-style hybrid workbook WITH exercises (e.g. 教材帮) -> workbook-hybrid
            write_json(
                plan_path,
                {
                    "document_genre": "workbook-hybrid",
                    "document_subtype": "hybrid-summary-by-type",
                    "knowledge_profile": {"kind": "summary"},
                    "question_profile": {"exercise_organization": "by_question_type"},
                },
            )
            profile2, meta2 = resolve_book_profile(book_type="auto", processing_plan_path=plan_path)
            self.assertEqual(profile2.book_type, "workbook-hybrid")
            self.assertFalse(profile2.extract_derived)
            self.assertEqual(meta2["orchestrator_document_subtype"], "hybrid-summary-by-type")

    def test_textbook_profile_with_derived_and_fault_injection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "textbook.pdf"
            _make_sample_pdf(pdf_path, num_pages=2)

            book_dir = root / "测试正式教材"
            work_dir = book_dir / "_cardification"
            idx = render_pdf(pdf_path, work_dir, pages_spec="1-2", crop_dpi=150, vlm_max_dim=1000)
            self.assertEqual(idx["total_pages"], 2)

            window_json = {
                "schema_version": "book-cardification/v2",
                "window_id": "window-0001",
                "pages": [
                    {
                        "page_number": 1,
                        "page_role": "content",
                        "blocks": [
                            {
                                "block_id": "p0001-b01",
                                "reading_order": 1,
                                "block_type": "heading",
                                "heading_level": 2,
                                "title": "第一章 集合",
                                "bbox": [60, 60, 140, 920],
                                "markdown": "",
                            },
                            {
                                "block_id": "p0001-b02",
                                "reading_order": 2,
                                "block_type": "knowledge",
                                "title": "集合的含义与元素特征",
                                "learning_objective": "理解集合的定义与三特性。",
                                "bbox": [250, 60, 560, 680],
                                "continued_on_next_page": True,
                                "markdown": "把研究对象统称为**元素**，总体叫做**集合**。\n\n{{FIG:1}}",
                                "figures": [
                                    {
                                        "fig_index": 1,
                                        "bbox": [260, 100, 480, 520],
                                        "caption": "集合示意图",
                                        "figure_type": "diagram",
                                    }
                                ],
                                "derived_concepts": [
                                    {
                                        "title": "元素与集合",
                                        "markdown": "把研究对象统称为**元素**，总体叫做**集合**。",
                                        "inline_anchor": "元素",
                                    }
                                ],
                                "focus_summary": "集合由具有确定性、互异性、无序性的元素组成。",
                            },
                        ],
                    },
                    {
                        "page_number": 2,
                        "page_role": "content",
                        "blocks": [
                            {
                                "block_id": "p0002-b01",
                                "reading_order": 1,
                                "block_type": "knowledge",
                                "title": "集合的含义与元素特征",
                                "bbox": [60, 60, 220, 920],
                                "continues_from_prev_page": True,
                                "continues_from_block_id": "p0001-b02",
                                "markdown": "元素具有确定性、互异性、无序性。",
                            },
                        ],
                    },
                ],
            }
            write_json(work_dir / "windows" / "window-0001-blocks.json", window_json)

            manifest = emit_book_cards(
                book_dir,
                book_title="测试正式教材",
                source_label="人教A版测试教材",
                book_type="textbook",
                link_style="embed",
                render_overlays=True,
            )
            self.assertTrue(manifest["extract_derived"])
            self.assertEqual(manifest["stats"]["cross_page_merges"], 1)
            self.assertEqual(manifest["stats"]["derived_cards"], 2)  # 1 concept + 1 focus
            res = validate_book_dir(book_dir)
            self.assertEqual(res["status"], "passed", msg=json.dumps(res, ensure_ascii=False, indent=2))

            # Direct-summary vaults still extract textbook concepts, without legacy focus cards.
            clean = root / "vault" / "教材"
            clean.parent.mkdir()
            write_json(clean.parent / ".kg-vault.json", {"direct_summaries_only": True})
            import shutil
            shutil.copytree(work_dir, clean / "_cardification")
            result = emit_book_cards(clean, book_title="测试正式教材", source_label="人教A版测试教材",
                                     book_type="textbook", render_overlays=False)
            self.assertEqual(result["stats"]["derived_cards"], 1)
            self.assertFalse(list(clean.rglob("重点-*.md")))
            self.assertEqual(validate_book_dir(clean)["status"], "passed")

            # Fault injection: forbidden canvas file must fail validation
            (book_dir / "illegal.canvas").write_text("{}", encoding="utf-8")
            res_fail = validate_book_dir(book_dir)
            self.assertEqual(res_fail["status"], "failed")
            self.assertTrue(any(e["code"] == "forbidden_canvas" for e in res_fail["errors"]))

    def test_summary_checklist_adaptive_promotion_and_open_custom_category(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "checklist.pdf"
            _make_sample_pdf(pdf_path, num_pages=1)

            book_dir = root / "2026高中知识清单测试"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf_path, work_dir, pages_spec="1", crop_dpi=150, vlm_max_dim=1000)

            window_json = {
                "schema_version": "book-cardification/v2",
                "window_id": "window-0001",
                "pages": [
                    {
                        "page_number": 1,
                        "page_role": "content",
                        "blocks": [
                            {
                                "block_id": "p0001-b01",
                                "reading_order": 1,
                                "block_type": "heading",
                                "heading_level": 3,
                                "title": "1.1 集合的概念",
                                "bbox": [40, 200, 90, 700],
                                "markdown": "",
                            },
                            {
                                "block_id": "p0001-b02",
                                "reading_order": 2,
                                "block_type": "knowledge",
                                "title": "集合的概念知识图谱",
                                "bbox": [100, 80, 260, 900],
                                "markdown": "{{FIG:1}}",
                                "figures": [
                                    {
                                        "fig_index": 1,
                                        "bbox": [100, 80, 260, 900],
                                        "caption": "1.1 知识图谱",
                                        "figure_type": "diagram",
                                    }
                                ],
                            },
                            {
                                "block_id": "p0001-b03",
                                "reading_order": 3,
                                "block_type": "knowledge",
                                "title": "元素与集合",
                                "learning_objective": "理解集合定义。",
                                "bbox": [270, 80, 420, 620],
                                "markdown": "研究对象统称为元素，元素组成的总体叫做集合。",
                                "custom_properties": {"星级": 2, "原栏目": "必备知识清单"},
                                "derived_concepts": [
                                    {"title": "集合", "markdown": "元素组成的总体。", "inline_anchor": "集合"}
                                ],
                            },
                            {
                                "block_id": "p0001-b04",
                                "reading_order": 4,
                                "block_type": "tip",
                                "title": "集合三特性本质",
                                "category": "深度剖析",
                                "related_block_ids": ["p0001-b03"],
                                "bbox": [270, 640, 390, 920],
                                "markdown": "集合具有描述性、整体性与广泛性。",
                            },
                            {
                                "block_id": "p0001-b05",
                                "reading_order": 5,
                                "block_type": "tip",
                                "title": "对子集的深度理解",
                                "category": "深度剖析",
                                "related_block_ids": ["p0001-b03"],
                                "bbox": [400, 640, 520, 920],
                                "markdown": "子集允许相等，也允许空集。",
                            },
                            {
                                "block_id": "p0001-b06",
                                "reading_order": 6,
                                "block_type": "tip",
                                "title": "对空集的深度理解",
                                "category": "深度剖析",
                                "related_block_ids": ["p0001-b03"],
                                "bbox": [530, 640, 650, 920],
                                "markdown": "区分 0、{0}、空集与含空集的集合。",
                            },
                            {
                                "block_id": "p0001-b07",
                                "reading_order": 7,
                                "block_type": "tip",
                                "title": "描述法注意事项",
                                "category": "温馨提示",
                                "related_block_ids": ["p0001-b03"],
                                "bbox": [660, 640, 780, 920],
                                "markdown": "先看代表元素是数还是点。",
                            },
                            {
                                "block_id": "p0001-b07b",
                                "reading_order": 7,
                                "block_type": "usage_method",
                                "title": "判断元素与集合的关系",
                                "source_column": "关键能力拓展",
                                "applied_knowledge_ids": ["p0001-b03"],
                                "bbox": [650, 80, 750, 620],
                                "markdown": "列举法直接比对，描述法先看代表元素再验共同特征。",
                            },
                            {
                                "block_id": "p0001-b08",
                                "reading_order": 8,
                                "block_type": "method_model",
                                "folder": "方法模型",
                                "file_prefix": "方法模型-",
                                "kind": "方法模型",
                                "title": "含参集合分类讨论三步法",
                                "related_block_ids": ["p0001-b03"],
                                "custom_properties": {"适用题型": "含参集合求值", "高频度": "高"},
                                "bbox": [660, 80, 860, 620],
                                "markdown": "第一步列方程，第二步讨论空集，第三步代入验互异性。",
                            },
                        ],
                    }
                ],
            }
            write_json(work_dir / "windows" / "window-0001-blocks.json", window_json)

            manifest = emit_book_cards(
                book_dir,
                book_title="2026高中知识清单测试",
                source_label="2026版《高中知识清单·数学》",
                book_type="auto",
                link_style="embed",
                render_overlays=True,
            )
            # Auto-detected as summary-checklist -> NO derived concepts/formulas/focus!
            self.assertEqual(manifest["book_profile"]["book_type"], "summary-checklist")
            self.assertFalse(manifest["extract_derived"])
            self.assertEqual(manifest["stats"]["derived_cards"], 0)
            self.assertFalse((book_dir / "概念或公式").exists())

            # Knowledge map moved to 知识图谱/ with kind: "知识图谱"
            km_path = book_dir / "知识图谱" / "知识图谱-集合的概念知识图谱.md"
            self.assertTrue(km_path.exists())
            km_fm, _, _ = parse_frontmatter(km_path.read_text(encoding="utf-8"))
            self.assertEqual(km_fm["kind"], "知识图谱")
            self.assertEqual(km_fm["类型"], "知识图谱")
            self.assertEqual(km_fm["覆盖范围"], "1.1 集合的概念")

            # Frequent 深度剖析 (>=3) auto-promoted to 二次理解/ while 温馨提示 stays in 小提示/
            self.assertEqual(manifest["adaptation_report"]["deep_understanding_blocks"], 3)
            self.assertTrue((book_dir / "二次理解" / "二次理解-集合三特性本质.md").exists())
            self.assertTrue((book_dir / "小提示" / "小提示-描述法注意事项.md").exists())

            # Summary knowledge card routed to 总结性知识点/ with summary_knowledge kind, custom properties, and links
            self.assertEqual(manifest["knowledge_role"], "summary")
            self.assertIn("总结性知识点", manifest["category_inventory"])
            self.assertTrue(manifest["source_short_label"])
            k_fm, _, _ = parse_frontmatter((book_dir / "总结性知识点" / "总结-元素与集合.md").read_text(encoding="utf-8"))
            self.assertEqual(k_fm["kind"], "summary_knowledge")
            self.assertEqual(k_fm["来源类型"], "总结")
            self.assertEqual(k_fm["知识属性"], "概念")
            self.assertEqual(k_fm["所属小节"], "[[知识图谱/知识图谱-集合的概念知识图谱.md]]")
            self.assertEqual(k_fm["星级"], 2)
            self.assertIn("[[二次理解/二次理解-集合三特性本质.md]]", k_fm["二次理解"])
            self.assertIn("[[使用方法/使用方法-判断元素与集合的关系.md]]", k_fm["使用方法"])

            u_path = book_dir / "使用方法" / "使用方法-判断元素与集合的关系.md"
            self.assertTrue(u_path.exists())
            u_fm, _, _ = parse_frontmatter(u_path.read_text(encoding="utf-8"))
            self.assertEqual(u_fm["kind"], "使用方法")
            self.assertIn("[[总结性知识点/总结-元素与集合.md]]", u_fm["应用知识点"])

            # Knowledge map stays pure (no injected inline navigation footer)
            km_body = km_path.read_text(encoding="utf-8")
            self.assertNotIn("**本节知识脉络**", km_body)
            self.assertNotIn("**分节知识图谱导航**", km_body)

            # Open custom category 方法模型/ emitted cleanly & passes validation
            custom_path = book_dir / "方法模型" / "方法模型-含参集合分类讨论三步法.md"
            self.assertTrue(custom_path.exists())
            c_fm, _, _ = parse_frontmatter(custom_path.read_text(encoding="utf-8"))
            self.assertEqual(c_fm["kind"], "方法模型")
            self.assertEqual(c_fm["适用题型"], "含参集合求值")

            res = validate_book_dir(book_dir)
            self.assertEqual(res["status"], "passed", msg=json.dumps(res, ensure_ascii=False, indent=2))

    def test_cross_page_katex_delimiter_healing(self) -> None:
        # Case A: parent ends mid inline math, child re-opens with single `$`
        healed_a = _join_stitched_markdown(
            r"得 $f\left(\dfrac{1}{x}\right) + 2f(x) =",
            r"$\dfrac{3}{x}$，故 $f(x)=\dfrac{1}{x}$。",
        )
        self.assertNotIn("\n\n", healed_a)
        self.assertEqual(healed_a.count("$") % 2, 0)
        self.assertIn(r"$f\left(\dfrac{1}{x}\right) + 2f(x) = \dfrac{3}{x}$", healed_a)

        # Case B: parent ends mid inline math, child starts with display math `$$`
        healed_b = _join_stitched_markdown(
            r"则 $a =",
            r"$$\left(\frac{4}{3}\right)^m$$" + "\n因此得证。",
        )
        self.assertIn(r"则 $a =$", healed_b)
        self.assertIn(r"$$\left(\frac{4}{3}\right)^m$$", healed_b)

        # Case C: parent ends mid inline math, child continues directly and closes `$`
        healed_c = _join_stitched_markdown("由 $a + b", "= c$ 可得结论。")
        self.assertEqual(healed_c, "由 $a + b = c$ 可得结论。")

        # Case D: display math `$$` split across page boundary
        healed_d = _join_stitched_markdown("$$\nx + y = 1,", "x - y = 3\n$$")
        self.assertNotIn("\n\n", healed_d)
        self.assertEqual(healed_d.count("$$"), 2)

        # End-to-end build with cross-page broken inline math must pass validate_cards with 0 errors
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "math_stitch.pdf"
            _make_sample_pdf(pdf_path, num_pages=2)
            book_dir = root / "跨页公式测试"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf_path, work_dir, pages_spec="1-2", crop_dpi=150, vlm_max_dim=1000)
            write_json(
                work_dir / "windows" / "window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {
                                    "block_id": "p0001-b01",
                                    "reading_order": 1,
                                    "block_type": "question",
                                    "title": "函数方程求解析式",
                                    "bbox": [60, 60, 260, 920],
                                    "markdown": r"已知 $2f(x) + f\left(\dfrac{1}{x}\right) = 3x$，求 $f(x)$。",
                                },
                                {
                                    "block_id": "p0001-b02",
                                    "reading_order": 2,
                                    "block_type": "answer",
                                    "title": "函数方程求解析式·解析",
                                    "pair_with_block_id": "p0001-b01",
                                    "continued_on_next_page": True,
                                    "bbox": [280, 60, 560, 920],
                                    "markdown": r"用 $\dfrac{1}{x}$ 替换 $x$，得 $f\left(\dfrac{1}{x}\right) + 2f(x) =",
                                },
                            ],
                        },
                        {
                            "page_number": 2,
                            "page_role": "content",
                            "blocks": [
                                {
                                    "block_id": "p0002-b01",
                                    "reading_order": 1,
                                    "block_type": "answer",
                                    "title": "函数方程求解析式·解析",
                                    "continues_from_prev_page": True,
                                    "continues_from_block_id": "p0001-b02",
                                    "bbox": [60, 60, 260, 920],
                                    "markdown": r"$\dfrac{3}{x}$，联立解得 $f(x) = 2x - \dfrac{1}{x}$。",
                                }
                            ],
                        },
                    ],
                },
            )
            emit_book_cards(
                book_dir,
                book_title="跨页公式测试",
                source_label="跨页公式测试",
                book_type="summary-checklist",
                render_overlays=False,
            )
            res = validate_book_dir(book_dir)
            self.assertEqual(res["status"], "passed", msg=json.dumps(res, ensure_ascii=False, indent=2))
            self.assertEqual(res["error_count"], 0)

    def test_normalized_section_matching_synonym_promotion_pairing_audit_and_details_index(self) -> None:
        self.assertEqual(_normalize_section_key("3.2 双曲线"), _normalize_section_key("双曲线知识图谱"))
        self.assertEqual(_normalize_section_key("7.3＊ 复数的三角表示"), _normalize_section_key("复数的三角表示-知识图谱"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "full_opt.pdf"
            _make_sample_pdf(pdf_path, num_pages=2)
            book_dir = root / "综合优化测试清单"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf_path, work_dir, pages_spec="1-2", crop_dpi=150, vlm_max_dim=1000)
            write_json(
                work_dir / "windows" / "window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {
                                    "block_id": "p0001-b01",
                                    "reading_order": 1,
                                    "block_type": "heading",
                                    "heading_level": 2,
                                    "title": "必修一 第一章 集合",
                                    "bbox": [40, 60, 90, 920],
                                    "markdown": "",
                                },
                                {
                                    "block_id": "p0001-b02",
                                    "reading_order": 2,
                                    "block_type": "heading",
                                    "heading_level": 3,
                                    "title": "1.1 集合的概念",
                                    "bbox": [100, 60, 140, 920],
                                    "markdown": "",
                                },
                                {
                                    "block_id": "p0001-b03",
                                    "reading_order": 3,
                                    "block_type": "knowledge_map",
                                    "title": "集合的概念知识图谱",
                                    "scope": "集合的概念",
                                    "bbox": [150, 60, 300, 920],
                                    "markdown": "集合的概念核心图谱。",
                                },
                                {
                                    "block_id": "p0001-b04",
                                    "reading_order": 4,
                                    "block_type": "knowledge",
                                    "title": "集合的三特性",
                                    "bbox": [310, 60, 420, 600],
                                    "markdown": "确定性、互异性、无序性。",
                                },
                                # 2 x 深度剖析 + 1 x 剖析 = 3 in semantic group -> ALL 3 promoted!
                                {
                                    "block_id": "p0001-b05",
                                    "reading_order": 5,
                                    "block_type": "tip",
                                    "title": "剖析一",
                                    "source_column": "深度剖析",
                                    "related_block_ids": ["p0001-b04"],
                                    "bbox": [310, 620, 400, 920],
                                    "markdown": "本质说明 1。",
                                },
                                {
                                    "block_id": "p0001-b06",
                                    "reading_order": 6,
                                    "block_type": "tip",
                                    "title": "剖析二",
                                    "source_column": "深度剖析",
                                    "related_block_ids": ["p0001-b04"],
                                    "bbox": [410, 620, 500, 920],
                                    "markdown": "本质说明 2。",
                                },
                                {
                                    "block_id": "p0001-b07",
                                    "reading_order": 7,
                                    "block_type": "tip",
                                    "title": "单条简写剖析",
                                    "source_column": "剖析",
                                    "related_block_ids": ["p0001-b04"],
                                    "bbox": [510, 620, 600, 920],
                                    "markdown": "同义简写栏目也应联合计数升格。",
                                },
                                {
                                    "block_id": "p0001-b08",
                                    "reading_order": 8,
                                    "block_type": "tip",
                                    "title": "包含与属于辨析",
                                    "source_column": "易混辨析",
                                    "related_block_ids": ["p0001-b04"],
                                    "bbox": [610, 620, 700, 920],
                                    "markdown": "元素与集合用属于，集合与集合用包含。",
                                },
                            ],
                        },
                        {
                            "page_number": 2,
                            "page_role": "content",
                            "blocks": [
                                {
                                    "block_id": "p0002-b01",
                                    "reading_order": 1,
                                    "block_type": "heading",
                                    "heading_level": 2,
                                    "title": "选必一 第三章 圆锥曲线",
                                    "bbox": [40, 60, 90, 920],
                                    "markdown": "",
                                },
                                {
                                    "block_id": "p0002-b02",
                                    "reading_order": 2,
                                    "block_type": "heading",
                                    "heading_level": 3,
                                    "title": "3.2 双曲线",
                                    "bbox": [100, 60, 140, 920],
                                    "markdown": "",
                                },
                                {
                                    "block_id": "p0002-b03",
                                    "reading_order": 3,
                                    "block_type": "knowledge_map",
                                    "title": "双曲线知识图谱",
                                    "bbox": [150, 60, 300, 920],
                                    "markdown": "双曲线定义与标准方程图谱。",
                                },
                                {
                                    "block_id": "p0002-b04",
                                    "reading_order": 4,
                                    "block_type": "knowledge",
                                    "title": "双曲线的标准方程",
                                    "bbox": [310, 60, 450, 920],
                                    "markdown": r"$\dfrac{x^2}{a^2} - \dfrac{y^2}{b^2} = 1$（$a>0, b>0$）。",
                                },
                                # Unpaired worked example to verify pairing_audit warning
                                {
                                    "block_id": "p0002-b05",
                                    "reading_order": 5,
                                    "block_type": "question",
                                    "question_role": "worked-example",
                                    "title": "求双曲线离心率",
                                    "bbox": [460, 60, 620, 920],
                                    "markdown": "已知双曲线渐近线为 $y = \\pm x$，求离心率 $e$。",
                                },
                            ],
                        },
                    ],
                },
            )

            manifest = emit_book_cards(
                book_dir,
                book_title="综合优化测试清单",
                source_label="综合优化测试清单",
                book_type="summary-checklist",
                book_index_mode="details",
                render_overlays=False,
            )

            # 1. Semantic synonym promotion: 2 深度剖析 + 1 剖析 -> all 3 in 二次理解/, preserving 原栏目
            self.assertEqual(manifest["adaptation_report"]["deep_understanding_blocks"], 3)
            self.assertTrue(manifest["adaptation_report"]["semantic_column_groups"]["deep_understanding"]["promoted"])
            short_deep = book_dir / "二次理解" / "二次理解-单条简写剖析.md"
            self.assertTrue(short_deep.exists())
            sd_fm, _, _ = parse_frontmatter(short_deep.read_text(encoding="utf-8"))
            self.assertEqual(sd_fm["原栏目"], "剖析")

            # Concept distinction synonym normalized cleanly while keeping 原栏目
            dist_fm, _, _ = parse_frontmatter(
                (book_dir / "小提示" / "小提示-包含与属于辨析.md").read_text(encoding="utf-8")
            )
            self.assertEqual(dist_fm["原栏目"], "易混辨析")
            self.assertEqual(dist_fm["类别"], "概念辨析")

            # 2. Normalized section matching: `3.2 双曲线` matches `双曲线知识图谱`
            hyp_fm, _, _ = parse_frontmatter(
                (book_dir / "总结性知识点" / "总结-双曲线的标准方程.md").read_text(encoding="utf-8")
            )
            self.assertEqual(hyp_fm["所属小节"], "[[知识图谱/知识图谱-双曲线知识图谱.md]]")

            # 3. Collapsible details root book index passes validation with preserved order
            root_md = (book_dir / "综合优化测试清单.md").read_text(encoding="utf-8")
            self.assertIn("<details>", root_md)
            self.assertIn("<summary>展开本章内容", root_md)

            # 4. Pairing audit captures unpaired worked-example & surfaces non-blocking warning
            self.assertEqual(manifest["pairing_audit"]["worked_examples_without_answer_count"], 1)
            res = validate_book_dir(book_dir)
            self.assertEqual(res["status"], "passed", msg=json.dumps(res, ensure_ascii=False, indent=2))
            self.assertTrue(any(w["code"] == "worked_example_missing_answer" for w in res["warnings"]))

    def test_sharded_workflow_generator_and_boundary_ref(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "wf.pdf"
            _make_sample_pdf(pdf_path, num_pages=6)
            book_dir = root / "工作流测试书"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf_path, work_dir, pages_spec="1-6", crop_dpi=120, vlm_max_dim=800)
            jobs = prepare_windows(
                work_dir,
                book_title="工作流测试书",
                source_label="工作流测试书",
                window_size=2,
                page_named_windows=True,
            )
            self.assertEqual(len(jobs), 3)
            self.assertIsNone(jobs[0]["previous_page_ref"])
            self.assertEqual(jobs[1]["previous_page_ref"]["page_number"], 2)
            self.assertEqual(jobs[2]["previous_page_ref"]["page_number"], 4)

            # Neither a partial result nor a neighbouring window is a cache hit.
            for wid, numbers in [(0, [1]), (1, [3, 4]), (0, [3, 4]), (0, [2, 1])]:
                write_json(Path(jobs[0]["expected_output"]),
                           {"window_id": jobs[wid]["window_id"], "pages": [{"page_number": n} for n in numbers]})
                self.assertEqual(len(filter_pending_jobs(book_dir)[1]), 3)
            write_json(Path(jobs[0]["expected_output"]), {"window_id": jobs[0]["window_id"],
                                                          "pages": [{"page_number": 1}, {"page_number": 2}]})
            mode, pending, total = filter_pending_jobs(book_dir)
            self.assertEqual(mode, "visual")
            self.assertEqual(total, 3)
            self.assertEqual(len(pending), 2)

            waves = plan_shard_waves([f"j{i}" for i in range(26)], shard_size=2, max_concurrency=5)
            self.assertEqual(len(waves), 3)  # 13 shards -> 5 + 5 + 3
            self.assertEqual([len(w) for w in waves], [5, 5, 3])

            script = render_workflow_script(book_dir, batch_name="TestBatch", shard_size=1, max_concurrency=5)
            # Syntax-check generated script inside an async wrapper (top-level await is valid in run_workflow)
            wrapped = "async def _wf():\n" + "\n".join("    " + ln for ln in script.splitlines())
            compile(wrapped, "generated_workflow.py", "exec")
            self.assertIn("MAX_CONCURRENCY", script)
            self.assertIn("run_shard_with_retry", script)
            self.assertIn("resource_exhausted", script)
            self.assertIn("previous_page_ref", script)

    def test_textbook_lesson_chain_conventions_series_template_and_exercise_role(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "tb.pdf"
            _make_sample_pdf(pdf_path, num_pages=1)
            tpl_path = root / "series.json"
            write_json(
                tpl_path,
                {
                    "schema_version": "mathmap-cardification-series/v1",
                    "template_id": "test-math-textbook",
                    "series_name": "测试北师大课本",
                    "vlm_guidance_appendix": "保留原书活动栏目名。",
                },
            )
            book_dir = root / "【2024版】【北师大版】七年级上册测试"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf_path, work_dir, pages_spec="1", crop_dpi=150, vlm_max_dim=1000)

            window_json = {
                "schema_version": "book-cardification/v2",
                "window_id": "window-0001",
                "pages": [
                    {
                        "page_number": 1,
                        "page_role": "content",
                        "blocks": [
                            {"block_id": "p0001-b01", "reading_order": 1, "block_type": "heading", "heading_level": 1, "title": "第一章 丰富的图形世界", "bbox": [30, 50, 70, 900], "markdown": ""},
                            {"block_id": "p0001-b02", "reading_order": 2, "block_type": "problem", "title": "情境引入-图形世界", "bbox": [80, 50, 120, 900], "markdown": "观察周围的世界。", "custom_properties": {"原栏目": "章引言"}},
                            {"block_id": "p0001-b03", "reading_order": 3, "block_type": "heading", "heading_level": 2, "title": "1 生活中的立体图形", "bbox": [130, 50, 170, 900], "markdown": ""},
                            {"block_id": "p0001-b04", "reading_order": 4, "block_type": "problem", "title": "观察思考-棱柱的顶点", "lesson_title": "常见的几何体与棱柱", "bbox": [180, 50, 230, 900], "markdown": "观察·思考\n\n指出顶点和棱。", "custom_properties": {"原栏目": "观察·思考"}},
                            {
                                "block_id": "p0001-b05",
                                "reading_order": 5,
                                "block_type": "knowledge",
                                "title": "棱柱与直棱柱",
                                "lesson_title": "常见的几何体与棱柱",
                                "bbox": [240, 50, 340, 900],
                                "markdown": "本书今后主要讨论直棱柱（简称棱柱）。",
                                "derived_conventions": [
                                    {
                                        "title": "直棱柱的简称与讨论范围约定",
                                        "markdown": "本书今后主要讨论直棱柱（简称棱柱）。",
                                        "inline_anchor": "直棱柱",
                                    }
                                ],
                                "focus_summary": "掌握直棱柱侧面是长方形。",
                            },
                            {"block_id": "p0001-b06", "reading_order": 6, "block_type": "deep_understanding", "title": "棱柱与圆柱的本质对比", "lesson_title": "常见的几何体与棱柱", "related_block_ids": ["p0001-b05"], "bbox": [350, 50, 410, 900], "markdown": "棱柱底面是多边形，圆柱底面是圆。"},
                            {"block_id": "p0001-b07", "reading_order": 7, "block_type": "tip", "title": "长方体也是四棱柱", "lesson_title": "常见的几何体与棱柱", "related_block_ids": ["p0001-b05"], "bbox": [420, 50, 460, 900], "markdown": "长方体、正方体都是四棱柱。"},
                            {"block_id": "p0001-b08", "reading_order": 8, "block_type": "heading", "heading_level": 3, "title": "随堂练习（1.1-第1组）", "bbox": [470, 50, 510, 900], "markdown": ""},
                            {"block_id": "p0001-b09", "reading_order": 9, "block_type": "question", "title": "随堂练习1-举例常见几何体", "bbox": [520, 50, 560, 900], "markdown": "1. 说一说生活中的几何体。", "custom_properties": {"原栏目": "随堂练习"}},
                            {"block_id": "p0001-b10", "reading_order": 10, "block_type": "heading", "heading_level": 2, "title": "回顾与思考", "bbox": [570, 50, 610, 900], "markdown": ""},
                            {"block_id": "p0001-b11", "reading_order": 11, "block_type": "problem", "title": "回顾与思考-全章复习", "bbox": [620, 50, 670, 900], "markdown": "1. 回顾常见几何体特征。", "custom_properties": {"原栏目": "回顾与思考"}},
                        ],
                    }
                ],
            }
            write_json(work_dir / "windows" / "window-0001-blocks.json", window_json)

            manifest = emit_book_cards(
                book_dir,
                book_title="【2024版】【北师大版】七年级上册测试",
                source_label="2024版《北师大版初中数学·七年级上册》",
                book_type="textbook",
                series_template_path=tpl_path,
                system_name="北师大-七年级上册",
                render_overlays=True,
            )
            self.assertEqual(manifest["series_template"]["template_id"], "test-math-textbook")
            self.assertEqual(manifest["pairing_audit"]["worked_examples_without_answer_count"], 0)
            tb = manifest["textbook_structure"]
            self.assertEqual(tb["organization_file"], "组织层/北师大-七年级上册.md")
            self.assertTrue(tb["granularity_audit"]["passed"])
            self.assertEqual(len(tb["lesson_files"]), 2)
            self.assertEqual(len(tb["exercise_group_files"]), 1)
            root_text = (book_dir / manifest["book_index_file"]).read_text(encoding="utf-8")
            self.assertIn('organizer_role: "full-book-reader"', root_text)
            self.assertNotIn("<details>", root_text)
            self.assertIn("知识串联/北师大-七年级上册/", root_text.replace("%20", " "))
            org_text = (book_dir / "组织层/北师大-七年级上册.md").read_text(encoding="utf-8")
            self.assertIn('node_type: "organization-layer"', org_text)
            self.assertNotIn("随堂练习（1.1-第1组）.md", org_text)
            self.assertTrue((book_dir / "约定与规定/约定-直棱柱的简称与讨论范围约定.md").is_file())
            self.assertTrue((book_dir / "问题袋/观察·思考-棱柱的顶点.md").is_file())
            self.assertFalse(any(p.name.startswith("问题-观察") for p in (book_dir / "问题袋").glob("*.md")))
            self.assertTrue((book_dir / "二次理解/二次理解-棱柱与圆柱的本质对比.md").is_file())
            k_text = (book_dir / "讲解性知识点/知识点-棱柱与直棱柱.md").read_text(encoding="utf-8")
            self.assertNotIn("所属小节:", k_text)
            self.assertNotIn("knowledge_role:", k_text)
            self.assertNotIn("来源类型:", k_text)
            self.assertIn("约定与规定:", k_text)
            self.assertIn("小提示:", k_text)
            self.assertIn("二次理解:", k_text)
            lesson_text = (book_dir / "知识串联/北师大-七年级上册/第一章 丰富的图形世界/1 生活中的立体图形/常见的几何体与棱柱.md").read_text(encoding="utf-8")
            self.assertIn("learning_objective:", lesson_text)
            self.assertIn("[[组织层/北师大-七年级上册.md#1 生活中的立体图形]]", lesson_text)
            self.assertIn("## 情境引入与思考", lesson_text)
            self.assertIn("## 知识讲解", lesson_text)
            self.assertIn("## 本节练习", lesson_text)
            ex_text = (book_dir / "题型/按章节分类/北师大-七年级上册/第一章 丰富的图形世界/随堂练习（1.1-第1组）.md").read_text(encoding="utf-8")
            self.assertIn('organizer_role: "source-exercise-page"', ex_text)
            self.assertIn('view: "question"', ex_text)
            self.assertIn("相关知识组织:", ex_text)
            self.assertIn("member_atom_ids:", ex_text)
            self.assertNotIn("\n# ", ex_text)
            q_text = (book_dir / "习题/LQ070000000001.md").read_text(encoding="utf-8")
            self.assertIn('question_role: "exercise"', q_text)
            self.assertNotIn("所属小节:", q_text)

            res = validate_book_dir(book_dir)
            self.assertEqual(res["status"], "passed", msg=json.dumps(res, ensure_ascii=False, indent=2))
            self.assertEqual(res["warning_count"], 0)
            self.assertTrue(manifest["canvas_included"])
            self.assertTrue(len(manifest["canvas_files"]) >= 4)
            for lvl in ("一层", "二层", "三层", "四层"):
                self.assertTrue(any(f"canvas/{lvl}/" in c for c in manifest["canvas_files"]), manifest["canvas_files"])

    def test_textbook_granularity_lower_bound_and_unbounded_upper_bound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "gran.pdf"
            _make_sample_pdf(pdf_path, num_pages=1)

            # Case A: 1 lesson swallows 2 inline practices -> must FAIL with d11_lesson_granularity_under_split
            book_bad = root / "gran-bad"
            w_bad = book_bad / "_cardification"
            render_pdf(pdf_path, w_bad, pages_spec="1", crop_dpi=120, vlm_max_dim=800)
            write_json(
                w_bad / "windows" / "window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {"block_id": "p1-b1", "reading_order": 1, "block_type": "heading", "heading_level": 2, "title": "第一章 数", "bbox": [30, 50, 70, 900], "markdown": ""},
                                {"block_id": "p1-b2", "reading_order": 2, "block_type": "heading", "heading_level": 2, "title": "1 正负数", "bbox": [80, 50, 120, 900], "markdown": ""},
                                {"block_id": "p1-b3", "reading_order": 3, "block_type": "knowledge", "title": "正数与负数", "lesson_title": "合并大课", "bbox": [130, 50, 200, 900], "markdown": "大于0的是正数。"},
                                {"block_id": "p1-b4", "reading_order": 4, "block_type": "heading", "heading_level": 3, "title": "随堂练习（第1组）", "bbox": [210, 50, 240, 900], "markdown": ""},
                                {"block_id": "p1-b5", "reading_order": 5, "block_type": "question", "title": "随堂练习1", "bbox": [250, 50, 300, 900], "markdown": "1. 举例正数。", "custom_properties": {"原栏目": "随堂练习"}},
                                {"block_id": "p1-b6", "reading_order": 6, "block_type": "knowledge", "title": "相反意义的量", "lesson_title": "合并大课", "bbox": [310, 50, 380, 900], "markdown": "收入与支出。"},
                                {"block_id": "p1-b7", "reading_order": 7, "block_type": "heading", "heading_level": 3, "title": "随堂练习（第2组）", "bbox": [390, 50, 420, 900], "markdown": ""},
                                {"block_id": "p1-b8", "reading_order": 8, "block_type": "question", "title": "随堂练习2", "bbox": [430, 50, 480, 900], "markdown": "1. 表示温度。", "custom_properties": {"原栏目": "随堂练习"}},
                            ],
                        }
                    ],
                },
            )
            emit_book_cards(
                book_bad, book_title="颗粒度欠切测试", source_label="测试教材", book_type="textbook",
                system_name="测试-欠切", render_overlays=True,
            )
            res_bad = validate_book_dir(book_bad)
            self.assertEqual(res_bad["status"], "failed")
            self.assertTrue(any(e["code"] == "d11_lesson_granularity_under_split" for e in res_bad["errors"]), res_bad)

            # Case B: 2 lessons with only 1 inline practice (1 lesson has 0 practices) -> must PASS with 0 errors/warnings
            book_ok = root / "gran-ok"
            w_ok = book_ok / "_cardification"
            render_pdf(pdf_path, w_ok, pages_spec="1", crop_dpi=120, vlm_max_dim=800)
            write_json(
                w_ok / "windows" / "window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {"block_id": "p1-b1", "reading_order": 1, "block_type": "heading", "heading_level": 2, "title": "第一章 数", "bbox": [30, 50, 70, 900], "markdown": ""},
                                {"block_id": "p1-b2", "reading_order": 2, "block_type": "heading", "heading_level": 2, "title": "1 正负数", "bbox": [80, 50, 120, 900], "markdown": ""},
                                {"block_id": "p1-b3", "reading_order": 3, "block_type": "knowledge", "title": "正数与负数", "lesson_title": "正数与负数的概念", "bbox": [130, 50, 200, 900], "markdown": "大于0的是正数。"},
                                {"block_id": "p1-b4", "reading_order": 4, "block_type": "knowledge", "title": "相反意义的量", "lesson_title": "相反意义的量", "bbox": [210, 50, 280, 900], "markdown": "收入与支出。"},
                                {"block_id": "p1-b5", "reading_order": 5, "block_type": "heading", "heading_level": 3, "title": "随堂练习（第1组）", "bbox": [290, 50, 320, 900], "markdown": ""},
                                {"block_id": "p1-b6", "reading_order": 6, "block_type": "question", "title": "随堂练习1", "bbox": [330, 50, 380, 900], "markdown": "1. 表示温度。", "custom_properties": {"原栏目": "随堂练习"}},
                            ],
                        }
                    ],
                },
            )
            emit_book_cards(
                book_ok, book_title="颗粒度细切测试", source_label="测试教材", book_type="textbook",
                system_name="测试-细切", render_overlays=True,
            )
            res_ok = validate_book_dir(book_ok)
            self.assertEqual(res_ok["status"], "passed", msg=json.dumps(res_ok, ensure_ascii=False, indent=2))
            self.assertEqual(res_ok["warning_count"], 0)

    def test_textbook_chunks_parity_canvas_recall_reading_split_and_gates(self) -> None:
        from semantic_windows import scan_page_recall_signals

        signals = scan_page_recall_signals(
            [
                {
                    "page_number": 1,
                    "blocks": [
                        {"id": "p0001-m001", "type": "text", "text": "一般地，我们把斜率定义为倾斜角正切值，通常规定 $0 \\le \\alpha < \\pi$。"},
                        {"id": "p0001-m002", "type": "equation", "text": "$$k = \\tan\\alpha$$"},
                        {"id": "p0001-m003", "type": "text", "text": "练习"},
                        {"id": "p0001-m004", "type": "text", "text": "例 5 求焦点弦长。"},
                    ],
                }
            ],
            "textbook",
        )
        self.assertTrue(signals["formula_and_notation_signals"])
        self.assertTrue(signals["definition_signals"])
        self.assertTrue(signals["convention_and_tip_signals"])
        self.assertEqual(len(signals["exercise_return_candidates"]), 1)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "tb2.pdf"
            _make_sample_pdf(pdf_path, num_pages=1)
            book_dir = root / "人教A选必一节选"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf_path, work_dir, pages_spec="1", crop_dpi=150, vlm_max_dim=1000)
            write_json(
                work_dir / "windows" / "window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {"block_id": "p0001-b01", "reading_order": 1, "block_type": "heading", "heading_level": 2, "title": "第三章 圆锥曲线", "bbox": [30, 50, 70, 900], "markdown": ""},
                                {"block_id": "p0001-b02", "reading_order": 2, "block_type": "heading", "heading_level": 3, "title": "3.3 抛物线", "bbox": [80, 50, 120, 900], "markdown": ""},
                                {"block_id": "p0001-b03", "reading_order": 3, "block_type": "problem", "title": "情境引入-抛物线轨迹", "placement": "section-intro", "bbox": [130, 50, 170, 900], "markdown": "观察喷泉水柱形状。"},
                                {
                                    "block_id": "p0001-b04",
                                    "reading_order": 4,
                                    "block_type": "knowledge",
                                    "title": "抛物线定义",
                                    "bbox": [180, 50, 260, 900],
                                    "markdown": "平面内到定点与定直线距离相等的点的轨迹叫做抛物线。通常规定 $p > 0$。",
                                    "focus_summary": "到焦点与准线距离相等（$p>0$）。",
                                    "inline_anchors": [
                                        {"anchor": "通常规定 $p > 0$。", "target_block_id": "p0001-b05", "anchor_scope": "statement"}
                                    ],
                                },
                                {"block_id": "p0001-b05", "reading_order": 5, "block_type": "convention", "title": "焦准距为正", "bbox": [270, 50, 310, 900], "markdown": "标准方程中约定 $p > 0$。", "related_block_ids": ["p0001-b04"]},
                                {"block_id": "p0001-b06", "reading_order": 6, "block_type": "heading", "heading_level": 3, "title": "练习", "bbox": [320, 50, 350, 900], "markdown": ""},
                                {"block_id": "p0001-b07", "reading_order": 7, "block_type": "question", "question_role": "exercise", "title": "练习1", "bbox": [360, 50, 400, 900], "markdown": "求焦点坐标。"},
                                {"block_id": "p0001-b08", "reading_order": 8, "block_type": "question", "question_role": "worked-example", "title": "例5", "motivates_block_ids": ["p0001-b04"], "bbox": [410, 50, 460, 900], "markdown": "过焦点的直线交抛物线于 A、B，求弦长。"},
                                {"block_id": "p0001-b09", "reading_order": 9, "block_type": "answer", "pair_with_block_id": "p0001-b08", "title": "例5解析", "bbox": [470, 50, 520, 900], "markdown": "利用定义得 $|AB| = x_1 + x_2 + p$。"},
                                {"block_id": "p0001-b10", "reading_order": 10, "block_type": "heading", "heading_level": 2, "title": "阅读与思考 圆锥曲线的光学性质", "bbox": [530, 50, 570, 900], "markdown": ""},
                                {"block_id": "p0001-b11", "reading_order": 11, "block_type": "fun_knowledge", "title": "光学性质全文", "presentation": "whole-source", "bbox": [580, 50, 680, 900], "markdown": "从抛物线焦点发出的光线经反射后平行于对称轴。\n\n汽车前灯就利用了这个性质。"},
                            ],
                        }
                    ],
                },
            )
            manifest = emit_book_cards(
                book_dir,
                book_title="人教A选必一节选",
                source_label="人教A版选必一",
                book_type="textbook",
                system_name="人教A-选必一",
                render_overlays=False,
            )
            res = validate_book_dir(book_dir)
            self.assertEqual(res["status"], "passed", msg=json.dumps(res, ensure_ascii=False, indent=2))
            self.assertTrue(manifest["canvas_included"])
            # Statement inline anchor with inline math preserved intact
            k_text = (book_dir / "讲解性知识点/知识点-抛物线定义.md").read_text(encoding="utf-8")
            self.assertIn("[通常规定 $p > 0$。](", k_text)
            # Worked example records 引出知识点
            q_text = (book_dir / "习题/LQ070000000002.md").read_text(encoding="utf-8")
            self.assertIn("引出知识点:", q_text)
            # Post-practice blocks split into a distinct lesson unit & Canvas
            lessons = [p for p in manifest["textbook_structure"]["lesson_files"] if "3.3 抛物线/" in p]
            self.assertEqual(len(lessons), 2, lessons)
            l4_canvases = [c for c in manifest["canvas_files"] if c.startswith("canvas/四层/")]
            self.assertEqual(len(l4_canvases), 2, l4_canvases)
            # Reading unit is whole-source & excluded from L3/L4 Canvas
            read_path = next(book_dir / p for p in manifest["textbook_structure"]["lesson_files"] if "阅读与思考" in p)
            read_txt = read_path.read_text(encoding="utf-8")
            self.assertIn('presentation: "whole-source"', read_txt)
            self.assertIn("canvas_eligible: false", read_txt)
            self.assertIn("汽车前灯就利用了这个性质。", read_txt)
            self.assertFalse(any("阅读与思考" in c for c in manifest["canvas_files"]))

            # D5 fault injection: swallowed activity heading in knowledge card must fail validation
            kp = book_dir / "讲解性知识点/知识点-抛物线定义.md"
            kp.write_text(kp.read_text(encoding="utf-8") + "\n## 思考\n为什么？\n", encoding="utf-8")
            res_d5 = validate_book_dir(book_dir)
            self.assertEqual(res_d5["status"], "failed")
            self.assertTrue(any(e["code"] == "d5_knowledge_swallowed_activity" for e in res_d5["errors"]))


if __name__ == "__main__":
    unittest.main()
