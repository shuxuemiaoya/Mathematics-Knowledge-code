"""A source Canvas revision must never authorize primary-note or manual-layout changes."""
import json
from pathlib import Path
import tempfile
import unittest

from test_import_book_chunks import _produce_sample_chunk_package
from import_book_chunks import BookChunksImport
from migrate_source_canvases import migrate_source_canvases
from canvas_updater import build_full_scope_canvases
from generate_report import generate_chunking_report
from validate_chunks import validate_chunk_corpus


class CanvasSnapshotUpdateTests(unittest.TestCase):
    def setup_book(self, root):
        chunks = _produce_sample_chunk_package(root)
        staging = root / "staging_rja-test-ch2"
        build_full_scope_canvases(chunks, "人教A-选择性必修第一册", output_dir=".", apply=True, backup_dir=root / "backup")
        generate_chunking_report(chunks, staging)
        self.assertEqual(validate_chunk_corpus(chunks, staging)["status"], "passed")
        vault = root / "vault"
        vault.mkdir()
        imported = BookChunksImport(vault, chunks)
        imported.apply()
        migrate_source_canvases(vault, chunks, apply=True)
        return chunks, staging, vault, imported

    def revise_canvas(self, chunks, staging):
        canvas = next((chunks / "canvas/一层").glob("*.canvas"))
        payload = json.loads(canvas.read_text())
        payload["nodes"][0]["x"] += 20
        canvas.write_text(json.dumps(payload, ensure_ascii=False))
        generate_chunking_report(chunks, staging)
        self.assertEqual(validate_chunk_corpus(chunks, staging)["status"], "passed")
        return canvas

    def test_canvas_only_revision_preserves_primary_notes_and_can_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chunks, staging, vault, imported = self.setup_book(root)
            primary = vault / imported.units["LK_slope_def"]["destination"]
            before = primary.read_bytes()
            canvas = self.revise_canvas(chunks, staging)
            with self.assertRaises(ValueError):
                BookChunksImport(vault, chunks)
            update = BookChunksImport(vault, chunks, canvas_only_update=True)
            self.assertEqual(update.canvas_snapshot_update["changed_canvases"], [canvas.relative_to(chunks).as_posix()])
            update.apply()
            self.assertEqual(primary.read_bytes(), before)
            self.assertTrue(migrate_source_canvases(vault, chunks, apply=True)["applied"])
            replay = BookChunksImport(vault, chunks).report()
            self.assertEqual(replay["summary"]["create"] + replay["summary"]["update"], 0)
            self.assertEqual(migrate_source_canvases(vault, chunks)["total_writes"], 0)

    def test_manual_destination_layout_drift_blocks_canvas_only_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chunks, staging, vault, imported = self.setup_book(root)
            canvas = self.revise_canvas(chunks, staging)
            target = vault / "Mathmap" / canvas.relative_to(chunks)
            target.write_bytes(target.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "layout drift"):
                BookChunksImport(vault, chunks, canvas_only_update=True)

    def test_layout_change_after_planning_blocks_before_any_note_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chunks, staging, vault, imported = self.setup_book(root)
            canvas = self.revise_canvas(chunks, staging)
            update = BookChunksImport(vault, chunks, canvas_only_update=True)
            registry = vault / "Mathmap/.mathmap-linker/import-registry.json"
            original = registry.read_bytes()
            target = vault / "Mathmap" / canvas.relative_to(chunks)
            target.write_bytes(target.read_bytes() + b" ")
            with self.assertRaisesRegex(RuntimeError, "after planning"):
                update.apply()
            self.assertEqual(registry.read_bytes(), original)
