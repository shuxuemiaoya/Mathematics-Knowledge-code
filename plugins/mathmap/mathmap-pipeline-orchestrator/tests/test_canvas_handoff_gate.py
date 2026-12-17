"""A successful atom import must not hide an incomplete or damaged Canvas handoff."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MATHMAP_PLUGINS = Path(__file__).resolve().parents[2]
for directory in ["mathmap-pipeline-orchestrator", "mathmap-linker-agent"]:
    sys.path.insert(0, str(MATHMAP_PLUGINS / directory / "scripts"))
from quality_gate import evaluate_gate2_linker


class CanvasHandoffGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Path(self.tmp.name)
        self.mm = self.vault / "Mathmap"
        self.canvas = "canvas/一层/canvas-Book.canvas"
        self.source = {"source_id": "book", "source_format": "book-chunks-v2",
                       "system_name": "Book", "units": {}, "source_canvas_files": [self.canvas]}
        self.write_source()
        self.result = self.vault / "import.json"
        self.write(self.result, {"source_format": "book-chunks-v2", "canvas_generated": False,
                                 "body_immutability_policy": "preserve-chunks-verbatim/v1"})
        self.master_audit = patch("fuse_master_canvas.audit_master_canvas", return_value={"gate_passed": True})
        self.master_audit.start()
        self.addCleanup(self.master_audit.stop)

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def write_source(self):
        self.write(self.mm / ".mathmap-linker/sources/book.json", self.source)

    def publish_canvas(self):
        self.write(self.mm / self.canvas, {"nodes": [], "edges": []})
        rel = f"Mathmap/{self.canvas}"
        self.registry = {"files": {rel: hashlib.sha256((self.mm / self.canvas).read_bytes()).hexdigest()},
                         "sources": {"book": {"maps": [rel]}}}
        self.write(self.mm / ".mathmap-linker/source-canvas-registry.json", self.registry)
        self.write(self.mm / "canvas/miaomathmap.canvas", {"nodes": [], "edges": []})

    def gate(self, chunk_out=None):
        return evaluate_gate2_linker(self.result, self.vault, "book", chunk_out=chunk_out)

    def codes(self, result):
        return {x["code"] for x in result["blocking_issues"]}

    def test_atom_success_does_not_hide_missing_migration_or_fusion(self):
        result = self.gate()
        self.assertFalse(result["passed"])
        self.assertIn("missing_or_invalid_source_canvas_registry", self.codes(result))
        self.assertIn("missing_master_canvas", self.codes(result))

    def test_registered_published_canvas_passes_but_file_drift_blocks(self):
        self.publish_canvas()
        self.assertTrue(self.gate()["passed"])
        self.write(self.mm / self.canvas, {"nodes": [{"id": "unexpected"}], "edges": []})
        self.assertIn("source_canvas_hash_mismatch", self.codes(self.gate()))

    def test_registry_from_another_snapshot_cannot_supply_source_coverage(self):
        self.publish_canvas()
        self.registry["sources"]["book"]["maps"] = ["Mathmap/canvas/一层/old.canvas"]
        self.write(self.mm / ".mathmap-linker/source-canvas-registry.json", self.registry)
        self.assertIn("source_canvas_registry_scope_mismatch", self.codes(self.gate()))

    def test_published_source_canvas_deletion_blocks(self):
        self.publish_canvas()
        (self.mm / self.canvas).unlink()
        self.assertIn("missing_migrated_source_canvas", self.codes(self.gate()))

    def test_current_package_requires_zero_change_migration_replay(self):
        self.publish_canvas()
        package = self.vault / "package"
        self.write(package / "chunking-report.json", {"book": {"system_name": "Book"}, "canvas_files": [self.canvas]})
        atom = {"summary": {"create": 0, "update": 0}, "errors": []}
        with patch("import_book_chunks.BookChunksImport") as importer, patch("migrate_source_canvases.migrate_source_canvases") as migration:
            importer.return_value.report.return_value = atom
            migration.return_value = {"status": "no_changes", "changes": [], "conflicts": [], "unresolved_links": []}
            self.assertTrue(self.gate(package)["passed"])
            self.assertFalse(migration.call_args.kwargs["apply"])
            migration.return_value = {"status": "dry_run", "changes": [{"destination": self.canvas}]}
            self.assertIn("source_canvas_migration_not_idempotent", self.codes(self.gate(package)))
            self.source["source_canvas_files"] = []
            self.write_source()
            self.assertIn("source_canvas_declaration_mismatch", self.codes(self.gate(package)))

    def test_legacy_zero_canvas_source_keeps_its_existing_gate_contract(self):
        self.source["source_canvas_files"] = []
        self.write_source()
        self.assertTrue(self.gate()["passed"])


if __name__ == "__main__":
    unittest.main()
