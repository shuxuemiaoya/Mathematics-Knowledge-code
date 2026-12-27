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


if __name__ == "__main__":
    unittest.main()
