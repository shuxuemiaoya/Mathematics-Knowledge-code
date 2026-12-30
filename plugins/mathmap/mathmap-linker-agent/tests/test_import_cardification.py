"""Unit tests for mathmap-linker-agent's book-cardification v2 importer."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

LINKER_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
CARD_SCRIPTS = Path(__file__).resolve().parents[2] / "book-cardification/scripts"
for _p in (LINKER_SCRIPTS, CARD_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from common import write_json
from emit_cards import emit_book_cards
from import_cardification import CardificationImport
from render_pdf_pages import render_pdf


def _make_pdf(pdf_path: Path) -> None:
    img = Image.new("RGB", (1000, 1400), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 100, 900, 400], fill=(235, 245, 255), outline=(40, 80, 180), width=3)
    draw.ellipse([150, 500, 500, 800], outline=(180, 50, 50), width=3)
    img.save(pdf_path, format="PDF")


def _build_sample_cardification_pkg(root: Path) -> Path:
    pdf = root / "checklist.pdf"
    _make_pdf(pdf)
    book_dir = root / "2026高中知识清单数学"
    work_dir = book_dir / "_cardification"
    render_pdf(pdf, work_dir, pages_spec="1", crop_dpi=120, vlm_max_dim=800)
    write_json(
        work_dir / "windows/window-0001-blocks.json",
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
                            "title": "1.1 集合的概念",
                            "bbox": [40, 50, 90, 600],
                            "markdown": "",
                        },
                        {
                            "block_id": "p0001-b02",
                            "reading_order": 2,
                            "block_type": "knowledge_map",
                            "title": "集合的概念知识图谱",
                            "bbox": [100, 100, 350, 850],
                            "markdown": "{{FIG:1}}",
                            "figures": [
                                {"fig_index": 1, "bbox": [110, 110, 340, 840], "caption": "集合导图", "figure_type": "mindmap"}
                            ],
                        },
                        {
                            "block_id": "p0001-b03",
                            "reading_order": 3,
                            "block_type": "knowledge",
                            "title": "元素与集合的含义",
                            "learning_objective": "理解集合与元素的确定性、互异性与无序性。",
                            "bbox": [360, 100, 520, 850],
                            "markdown": "把研究对象统称为**元素**，由元素组成的总体叫做**集合**。",
                        },
                        {
                            "block_id": "p0001-b04",
                            "reading_order": 4,
                            "block_type": "deep_understanding",
                            "source_column": "深度剖析",
                            "title": "集合三特性的本质解读",
                            "related_knowledge_title": "元素与集合的含义",
                            "bbox": [530, 100, 680, 850],
                            "markdown": "互异性要求集合中不允许出现重复元素。",
                        },
                        {
                            "block_id": "p0001-b05",
                            "reading_order": 5,
                            "block_type": "question",
                            "title": "例1",
                            "question_role": "worked-example",
                            "related_block_ids": ["p0001-b03"],
                            "bbox": [700, 100, 820, 850],
                            "markdown": "判断方程 $x^2 - 1 = 0$ 的解集元素个数。",
                        },
                        {
                            "block_id": "p0001-b06",
                            "reading_order": 6,
                            "block_type": "answer",
                            "title": "例1解析",
                            "answer_for_block_id": "p0001-b05",
                            "bbox": [830, 100, 940, 850],
                            "markdown": "方程的解为 $x = \\pm 1$，故解集含 2 个元素。",
                        },
                    ],
                }
            ],
        },
    )
    emit_book_cards(
        book_dir,
        book_title="2026高中知识清单数学",
        source_label="2026版《高中知识清单·数学》",
        subject_code="070",
        book_type="summary-checklist",
        render_overlays=True,
    )
    return book_dir


class TestImportCardification(unittest.TestCase):
    def test_pending_summary_preserves_book_reference_without_parent_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            write_json(vault / ".kg-vault.json", {"direct_summaries_only": True,
                                                   "content_directory": "KnowledgeGraph"})
            mm = vault / "KnowledgeGraph"
            mm.mkdir()
            book = _build_sample_cardification_pkg(vault)
            cards = json.loads((book / "_cardification/cardification-manifest.json").read_text())["cards"]
            card = next(c for c in cards if c["kind"] in {"summary_knowledge", "knowledge"})
            review = {"status": "approved", "entries": [{"local_id": card["id"], "decision": "DEFER_HOLD_OUT"}]}
            importer = CardificationImport(vault, book, output=mm.name, source_id="demo", alignment_review=review)
            self.assertTrue(importer.apply(backup_dir=vault / "backup")["applied"])
            text = (mm / "总结性知识点/总结-元素与集合的含义.md").read_text()
            self.assertIn("link_status:", text)
            self.assertNotIn("summarizes_extension:", text)
            self.assertFalse(list(mm.rglob("重点-*.md")))
            self.assertEqual(len(json.loads((importer.state_dir / "pending-knowledge-gaps.json").read_text())["gaps"]), 1)
            self.assertEqual(importer.report()["changes"], [])

    def test_import_cardification_verbatim_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = _build_sample_cardification_pkg(root)
            vault = root / "vault"
            (vault / "Mathmap").mkdir(parents=True)

            manifest = json.loads((pkg / "_cardification/cardification-manifest.json").read_text())
            summary = next(c for c in manifest["cards"] if c["kind"] in {"summary_knowledge", "knowledge"})
            review = {"status": "approved", "entries": [
                {"local_id": summary["id"], "decision": "CREATE_STUB_K", "stub_title": "集合基本概念"}
            ]}
            imp = CardificationImport(vault, pkg, output="Mathmap", source_id="checklist-2026",
                                      alignment_review=review)
            dry = imp.report()
            self.assertEqual(dry["errors"], [])
            self.assertGreater(dry["summary"]["create"], 0)
            self.assertFalse(dry["canvas_generated"])
            self.assertEqual(dry["body_immutability_policy"], "preserve-chunks-verbatim/v1")

            applied = imp.apply(backup_dir=root / "backup")
            self.assertTrue(applied["applied"])
            self.assertEqual(applied["errors"], [])
            self.assertEqual(applied["source_format"], "book-cardification-v2")

            mm = vault / "Mathmap"
            self.assertTrue((mm / "知识图谱/知识图谱-集合的概念知识图谱.md").is_file())
            self.assertTrue((mm / "二次理解/二次理解-集合三特性的本质解读.md").is_file())
            # Summary-checklist knowledge card is routed into 总结性知识点/ with source suffix, never overwriting 讲解性知识点/
            summary_files = list((mm / "总结性知识点").glob("总结-元素与集合的含义（*）.md"))
            self.assertEqual(len(summary_files), 1)
            self.assertFalse((mm / "知识点/知识点-元素与集合的含义.md").exists())
            self.assertTrue((mm / "习题/Q070000000001.md").is_file())
            self.assertTrue((mm / "习题/解析/A070000000001-01.md").is_file())
            self.assertTrue((mm / "组织层/2026高中知识清单数学.md").is_file())
            self.assertTrue((mm / ".mathmap-linker/sources/checklist-2026.json").is_file())
            self.assertEqual(list(mm.rglob("*.canvas")), [])

            q_text = (mm / "习题/Q070000000001.md").read_text(encoding="utf-8")
            self.assertIn("解析/A070000000001-01.md", q_text)
            from curator_core import get_yaml_map
            sm = get_yaml_map(summary_files[0].read_text())
            self.assertNotIn("knowledge_number", sm)
            self.assertTrue(sm["id"].startswith("S"))
            self.assertEqual(get_yaml_map(q_text)["knowledge_points"], [sm["id"]])
            self.assertNotIn(summary["id"], q_text)
            idx_text = (mm / "组织层/2026高中知识清单数学.md").read_text(encoding="utf-8")
            self.assertIn("../习题/Q070000000001.md", idx_text)
            self.assertIn("../二次理解/二次理解-集合三特性的本质解读.md", idx_text)

            # Repeat dry-run MUST be strictly 0-change idempotent!
            replay = CardificationImport(vault, pkg, output="Mathmap", source_id="checklist-2026").report()
            self.assertEqual(replay["errors"], [])
            self.assertEqual(replay["summary"]["create"], 0)
            self.assertEqual(replay["summary"]["update"], 0)

    def test_legacy_summary_needs_complete_review_and_real_knowledge_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = _build_sample_cardification_pkg(root)
            path = pkg / "_cardification/cardification-manifest.json"
            manifest = json.loads(path.read_text())
            manifest.pop("knowledge_role", None)
            path.write_text(json.dumps(manifest))
            summary = next(c for c in manifest["cards"] if c["kind"] in {"summary_knowledge", "knowledge"})
            vault = root / "vault"
            mm = vault / "Mathmap"
            (mm / "知识点").mkdir(parents=True)
            k = mm / "知识点/知识点-原教材.md"
            k.write_text('---\nid: "K123"\nkind: "knowledge"\ntitle: "原教材"\n---\n正文。')
            valid = {"local_id": summary["id"], "decision": "MATCHED", "targets": ["知识点/知识点-原教材.md"]}
            for review in [None, {"status": "pending_review", "entries": [valid]}] + [
                {"status": "approved", "entries": entries} for entries in (
                    [], [valid, valid], [dict(valid, targets=[])], [dict(valid, decision="NEEDS_LLM_REVIEW")],
                    [dict(valid, targets=["知识点/不存在.md"])], [dict(valid, targets=["../其他.md"])],
                    [dict(valid, disposition="DEFER_HOLD_OUT")], [dict(valid, decision="ATTACH_PARENT_K", targets=[])],
                    [dict(valid, decision="DEFER_HOLD_OUT", targets=[])],
                )
            ]:
                result = CardificationImport(vault, pkg, alignment_review=review).apply()
                self.assertFalse(result["applied"], review)
                self.assertTrue(result["errors"])
                self.assertEqual(list(mm.iterdir()), [k.parent])
            review = {"status": "approved", "entries": [dict(valid, decision="ATTACH_PARENT_K")]}
            result = CardificationImport(vault, pkg, alignment_review=review).apply()
            self.assertTrue(result["applied"], result)
            self.assertIn("来源总结（拓展）", k.read_text())
            target = next((mm / "总结性知识点").glob("*.md"))
            self.assertIn("summarizes_extension:", target.read_text())
            target.write_text(target.read_text() + "用户笔记")
            self.assertFalse(CardificationImport(vault, pkg).apply()["applied"])
            self.assertIn("用户笔记", target.read_text())

    def test_rogue_canvas_blocks_cardification_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = _build_sample_cardification_pkg(root)
            (pkg / "illegal.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            vault = root / "vault"
            (vault / "Mathmap").mkdir(parents=True)
            res = CardificationImport(vault, pkg, output="Mathmap").report()
            self.assertTrue(any(e["code"] == "zero_canvas_violation" for e in res["errors"]))

    def test_textbook_structure_import_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_path = root / "tb.pdf"
            from PIL import Image
            Image.new("RGB", (600, 800), color="white").save(pdf_path, "PDF", resolution=100.0)
            pkg = root / "北师大七上"
            work_dir = pkg / "_cardification"
            from render_pdf_pages import render_pdf
            from emit_cards import emit_book_cards
            from common import write_json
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
                                {"block_id": "p0001-b01", "reading_order": 1, "block_type": "heading", "heading_level": 1, "title": "第一章 几何", "bbox": [30, 50, 70, 900], "markdown": ""},
                                {"block_id": "p0001-b02", "reading_order": 2, "block_type": "heading", "heading_level": 2, "title": "1 立体图形", "bbox": [80, 50, 120, 900], "markdown": ""},
                                {"block_id": "p0001-b03", "reading_order": 3, "block_type": "knowledge", "title": "棱柱定义", "lesson_title": "认识棱柱", "bbox": [130, 50, 220, 900], "markdown": "底面是多边形。", "derived_conventions": [{"title": "直棱柱简称", "markdown": "简称棱柱。"}]},
                                {"block_id": "p0001-b04", "reading_order": 4, "block_type": "heading", "heading_level": 3, "title": "随堂练习", "bbox": [230, 50, 270, 900], "markdown": ""},
                                {"block_id": "p0001-b05", "reading_order": 5, "block_type": "question", "title": "随堂练习1-认棱柱", "bbox": [280, 50, 340, 900], "markdown": "1. 找出棱柱。", "custom_properties": {"原栏目": "随堂练习"}},
                            ],
                        }
                    ],
                },
            )
            emit_book_cards(
                pkg,
                book_title="北师大七上",
                source_label="2024版《北师大版初中数学·七年级上册》",
                book_type="textbook",
                system_name="北师大-七年级上册",
                render_overlays=False,
            )
            vault = root / "vault"
            mm = vault / "KnowledgeGraph"
            mm.mkdir(parents=True)
            res = CardificationImport(vault, pkg, output="KnowledgeGraph", source_id="bsd-7a").apply()
            self.assertTrue(res["applied"], json.dumps(res, ensure_ascii=False))
            self.assertTrue((mm / "组织层/北师大-七年级上册.md").is_file())
            lesson_path = mm / "知识串联/北师大-七年级上册/第一章 几何/1 立体图形/认识棱柱.md"
            self.assertTrue(lesson_path.is_file())
            self.assertIn("[[组织层/北师大-七年级上册.md#1 立体图形]]", lesson_path.read_text(encoding="utf-8"))
            self.assertTrue((mm / "题型/按章节分类/北师大-七年级上册/第一章 几何/随堂练习.md").is_file())
            self.assertTrue((mm / "约定与规定/约定-直棱柱简称.md").is_file())
            ex_text = (mm / "题型/按章节分类/北师大-七年级上册/第一章 几何/随堂练习.md").read_text(encoding="utf-8")
            self.assertIn("Q070000000001.md", ex_text)
            replay = CardificationImport(vault, pkg, output="KnowledgeGraph", source_id="bsd-7a").report()
            self.assertEqual(replay["errors"], [])
            self.assertEqual(replay["summary"]["create"], 0)
            self.assertEqual(replay["summary"]["update"], 0)


    def test_textbook_cardification_with_canvas_import_migrate_fuse_and_idempotency(self) -> None:
        from migrate_source_canvases import migrate_source_canvases
        from fuse_master_canvas import fuse_master_canvas

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "tb.pdf"
            _make_pdf(pdf)
            book_dir = root / "人教A测试教材"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf, work_dir, pages_spec="1", crop_dpi=120, vlm_max_dim=800)
            write_json(
                work_dir / "windows/window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {"block_id": "p0001-b01", "reading_order": 1, "block_type": "heading", "heading_level": 2, "title": "第一章 集合", "bbox": [30, 50, 70, 900], "markdown": ""},
                                {"block_id": "p0001-b02", "reading_order": 2, "block_type": "heading", "heading_level": 3, "title": "1.1 集合的概念", "bbox": [80, 50, 120, 900], "markdown": ""},
                                {"block_id": "p0001-b03", "reading_order": 3, "block_type": "problem", "title": "情境引入-集合", "placement": "section-intro", "bbox": [130, 50, 180, 900], "markdown": "观察几个具体对象。"},
                                {"block_id": "p0001-b04", "reading_order": 4, "block_type": "knowledge", "title": "集合的定义", "learning_objective": "理解集合的概念。", "bbox": [190, 50, 300, 900], "markdown": "研究对象统称为元素，总体叫做集合。", "focus_summary": "确定性、互异性、无序性。"},
                                {"block_id": "p0001-b05", "reading_order": 5, "block_type": "question", "question_role": "worked-example", "title": "例1", "related_block_ids": ["p0001-b04"], "bbox": [310, 50, 380, 900], "markdown": "判断能否构成集合。"},
                                {"block_id": "p0001-b06", "reading_order": 6, "block_type": "answer", "pair_with_block_id": "p0001-b05", "title": "例1解析", "bbox": [390, 50, 450, 900], "markdown": "满足确定性即可构成集合。"},
                            ],
                        }
                    ],
                },
            )
            manifest = emit_book_cards(
                book_dir,
                book_title="人教A测试教材",
                source_label="人教A版测试教材",
                subject_code="070",
                book_type="textbook",
                system_name="人教A-测试教材",
                render_overlays=False,
            )
            self.assertTrue(manifest["canvas_included"])
            vault = root / "vault"
            (vault / "Mathmap").mkdir(parents=True)
            imp = CardificationImport(vault, book_dir, output="Mathmap", source_id="rja-tb-canvas")
            res = imp.apply()
            self.assertEqual(res["errors"], [], res)
            self.assertTrue(res["applied"])
            self.assertFalse(res["canvas_generated"])
            self.assertTrue(res["canvas_included"])
            self.assertTrue(list((vault / "Mathmap/.mathmap-linker/concept-ownership").glob("K*.json")))

            mig = migrate_source_canvases(
                vault,
                book_dir,
                source_id="rja-tb-canvas",
                system_name="人教A-测试教材",
                output_dir="Mathmap",
                apply=True,
            )
            self.assertEqual(mig["status"], "applied", mig)
            self.assertGreaterEqual(mig["migrated_count"], 4)

            fused = fuse_master_canvas(vault, output_dir="Mathmap", apply=True)
            self.assertTrue(fused.get("applied") or fused.get("status") in {"applied", "no_changes"}, fused)

            # Repeat dry-runs must be strictly 0-change idempotent!
            imp_rep = CardificationImport(vault, book_dir, output="Mathmap", source_id="rja-tb-canvas").report()
            self.assertEqual(imp_rep["errors"], [], imp_rep)
            self.assertEqual(imp_rep["summary"]["create"], 0, imp_rep)
            self.assertEqual(imp_rep["summary"]["update"], 0, imp_rep)
            mig_rep = migrate_source_canvases(
                vault,
                book_dir,
                source_id="rja-tb-canvas",
                system_name="人教A-测试教材",
                output_dir="Mathmap",
                apply=False,
            )
            self.assertEqual(mig_rep["status"], "no_changes", mig_rep)


if __name__ == "__main__":
    unittest.main()
