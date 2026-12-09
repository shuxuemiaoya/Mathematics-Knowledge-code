#!/usr/bin/env python3
"""Unit tests for migrate_source_canvases.py (book-chunks-v2 single-source Canvas migration)."""
from __future__ import annotations

import json
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from migrate_source_canvases import migrate_source_canvases


class TestMigrateSourceCanvases(unittest.TestCase):
    def _setup_vault_and_chunk(self, root: Path) -> tuple[Path, Path]:
        vault = root / "vault"
        mm = vault / "Mathmap"
        chunk = root / "chunk_book"
        for sub in (
            "知识点",
            "概念或公式/重点",
            "知识串联/人教A-测试/第一章/1.1 集合",
            ".mathmap-linker/sources",
        ):
            (mm / sub).mkdir(parents=True, exist_ok=True)
        for sub in (
            "canvas/一层",
            "canvas/四层/人教A-测试",
            "知识点",
            "概念或公式/重点",
            "知识串联/人教A-测试/第一章/1.1 集合",
        ):
            (chunk / sub).mkdir(parents=True, exist_ok=True)

        (mm / "知识点/知识点-集合的概念.md").write_text("---\nid: K001\ntitle: 集合的概念\n---\n正文。\n", encoding="utf-8")
        (mm / "概念或公式/重点/重点-集合的概念.md").write_text("---\nid: H001\ntitle: 重点-集合的概念\n---\n确定性。\n", encoding="utf-8")
        (mm / "知识串联/人教A-测试/第一章/1.1 集合/集合的概念.md").write_text(
            "---\norganizer_role: lesson-unit\ntitle: 集合的概念\n---\n![](../../../../知识点/知识点-集合的概念.md)\n",
            encoding="utf-8",
        )
        (chunk / "chunking-report.json").write_text(
            json.dumps({"book": {"source_id": "rja-test", "system_name": "人教A-测试"}}, ensure_ascii=False),
            encoding="utf-8",
        )
        (mm / ".mathmap-linker/sources/rja-test.json").write_text(
            json.dumps(
                {
                    "source_id": "rja-test",
                    "system_name": "人教A-测试",
                    "active_lessons": [{
                        "path": "Mathmap/知识串联/人教A-测试/第一章/1.1 集合/集合的概念.md",
                        "sha256": hashlib.sha256((mm / "知识串联/人教A-测试/第一章/1.1 集合/集合的概念.md").read_bytes()).hexdigest(),
                    }],
                    "units": {
                        "LK001": {
                            "source_file": "知识点/知识点-集合的概念.md",
                            "destination": "Mathmap/知识点/知识点-集合的概念.md",
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # Single-source L4 & L1 Canvases inside chunk_out/canvas/
        l4 = {
            "nodes": [
                {
                    "id": "1111222233334444",
                    "type": "text",
                    "text": "[[知识点/知识点-集合的概念|集合的概念]]\n![[概念或公式/重点/重点-集合的概念]]",
                    "mathmap_file": "知识点/知识点-集合的概念.md",
                    "x": 120,
                    "y": 240,
                    "width": 330,
                    "height": 200,
                }
            ],
            "edges": [],
        }
        l1 = {
            "nodes": [
                {
                    "id": "5555666677778888",
                    "type": "text",
                    "text": "[集合的概念](../四层/人教A-测试/canvas-集合的概念.canvas)",
                    "x": 0,
                    "y": 0,
                    "width": 360,
                    "height": 100,
                }
            ],
            "edges": [],
        }
        (chunk / "canvas/四层/人教A-测试/canvas-集合的概念.canvas").write_text(json.dumps(l4, ensure_ascii=False), encoding="utf-8")
        (chunk / "canvas/一层/canvas-人教A-测试.canvas").write_text(json.dumps(l1, ensure_ascii=False), encoding="utf-8")
        lesson_rel = "知识串联/人教A-测试/第一章/1.1 集合/集合的概念.md"
        source_lesson = (mm / lesson_rel).read_text().replace('\n---\n', '\ncanvas: ["[[canvas/四层/人教A-测试/canvas-集合的概念.canvas]]"]\n---\n', 1)
        (chunk / lesson_rel).write_text(source_lesson)
        inventory = {p.relative_to(chunk).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in chunk.rglob('*') if p.is_file() and p.name != 'chunking-report.json'}
        report = {"schema_version": "book-chunks-report/v1", "canvas_included": True,
                  "book": {"source_id": "rja-test", "system_name": "人教A-测试"},
                  "inventory": inventory, "canvas_files": sorted(p for p in inventory if p.endswith('.canvas')),
                  "lessons": [{"lesson_key": "l1", "path": lesson_rel}]}
        (chunk / 'chunking-report.json').write_text(json.dumps(report, ensure_ascii=False))
        source_path = mm / '.mathmap-linker/sources/rja-test.json'
        record = json.loads(source_path.read_text())
        record.update({"source_format": "book-chunks-v2", "input_inventory": inventory,
                       "local_to_global_paths": {lesson_rel: "Mathmap/" + lesson_rel}})
        source_path.write_text(json.dumps(record, ensure_ascii=False))
        return vault, chunk

    def test_migrate_rewrites_links_preserves_geometry_syncs_index_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault, chunk = self._setup_vault_and_chunk(Path(td))
            plan = migrate_source_canvases(vault, chunk, apply=False)
            self.assertEqual(plan["status"], "dry_run")
            self.assertEqual(plan["migrated_count"], 2)
            self.assertEqual(plan["unresolved_links"], [])

            res = migrate_source_canvases(vault, chunk, apply=True)
            self.assertTrue(res["applied"])
            dst_l4 = vault / "Mathmap/canvas/四层/人教A-测试/canvas-集合的概念.canvas"
            self.assertTrue(dst_l4.is_file())
            data = json.loads(dst_l4.read_text(encoding="utf-8"))
            node = data["nodes"][0]
            self.assertEqual((node["id"], node["x"], node["y"]), ("1111222233334444", 120, 240))
            self.assertIn("[[Mathmap/知识点/知识点-集合的概念|集合的概念]]", node["text"])
            self.assertIn("![[Mathmap/概念或公式/重点/重点-集合的概念]]", node["text"])
            self.assertEqual(node["mathmap_file"], "Mathmap/知识点/知识点-集合的概念.md")

            # Index updated with both miaomathmap entry and L1 system entry
            idx_text = (vault / "Mathmap/canvas/索引.md").read_text(encoding="utf-8")
            self.assertIn("miaomathmap.canvas", idx_text)
            self.assertIn("人教A-测试", idx_text)

            # Lesson YAML updated
            lesson_text = (vault / "Mathmap/知识串联/人教A-测试/第一章/1.1 集合/集合的概念.md").read_text(encoding="utf-8")
            self.assertIn("Mathmap/canvas/四层/人教A-测试/canvas-集合的概念.canvas", lesson_text)

            # Strictly idempotent on repeat run
            repeat = migrate_source_canvases(vault, chunk, apply=False)
            self.assertEqual(repeat["status"], "no_changes")
            self.assertEqual(repeat["total_writes"], 0)

    def test_manual_destination_edit_blocks_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault, chunk = self._setup_vault_and_chunk(Path(td))
            migrate_source_canvases(vault, chunk, apply=True)

            # Simulate user manually moving a node in Obsidian
            dst_l4 = vault / "Mathmap/canvas/四层/人教A-测试/canvas-集合的概念.canvas"
            edited = json.loads(dst_l4.read_text(encoding="utf-8"))
            edited["nodes"][0]["x"] = 999
            dst_l4.write_text(json.dumps(edited, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            res = migrate_source_canvases(vault, chunk, apply=True)
            self.assertEqual(res["status"], "blocked_conflicts")
            self.assertEqual(len(res["conflicts"]), 1)
            # Manual coordinate preserved
            self.assertEqual(json.loads(dst_l4.read_text(encoding="utf-8"))["nodes"][0]["x"], 999)

    def test_forbidden_non_knowledge_canvas_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vault, chunk = self._setup_vault_and_chunk(Path(td))
            (chunk / "canvas/四层/人教A-测试/canvas-同步练习.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                migrate_source_canvases(vault, chunk, apply=False)


if __name__ == "__main__":
    unittest.main()
