"""Exercise the real public textbook recipe and its user-review write barrier."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PLUGIN = Path(__file__).resolve().parents[2]
for directory in (PLUGIN, PLUGIN / "mathmap-pipeline-orchestrator/scripts",
                  PLUGIN / "mathmap-linker-agent/scripts", PLUGIN / "mathmap-linker-agent/tests"):
    sys.path.insert(0, str(directory))

from test_import_book_chunks import _produce_sample_chunk_package
from import_book_chunks import BookChunksImport
from migrate_source_canvases import migrate_source_canvases
from pipeline_runner import start, resume, approve_step, status
from pipeline_state import advance_stage, load_state, STAGES
from textbook_review import MARKER, review_path, snapshot, require_approved_package, publish_package


class TextbookReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.chunks = _produce_sample_chunk_package(self.root)
        book = json.loads((self.chunks / "chunking-report.json").read_text())["book"]
        self.spec = {key: book[key] for key in ("source_id", "source_label", "system_name")}
        self.spec.update(book_title=book["source_label"], prepared_package=str(self.chunks))
        self.spec_file = self.root / "spec.json"
        self.spec_file.write_text(json.dumps(self.spec))
        self.vault = self.root / "vault"
        self.vault.mkdir()
        self.remote = str(self.root / "origin.git")
        subprocess.run(["git", "init", "-b", "main", str(self.vault)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.vault), "remote", "add", "origin", self.remote], check=True)
        self.run = self.root / "run"
        start(self.run, self.root / "sample_book.md", vault=self.vault, expected_remote=self.remote,
              project_root=self.root / "tools", book_spec=self.spec_file)
        self.public = review_path(self.vault, self.spec)

    def tearDown(self):
        self.temp.cleanup()

    def publish(self):
        result = resume(self.run)
        self.assertEqual(result["status"], "awaiting_approval", result)
        self.assertEqual(result["step"], "textbook-link")
        return result

    def test_visible_complete_package_stops_after_gate1_and_retries_cannot_import(self):
        result = self.publish()
        self.assertEqual(snapshot(self.public), snapshot(self.chunks))
        report = json.loads((self.public / "chunking-report.json").read_text())
        reader = self.public / report["full_book_reader"]["root_path"]
        self.assertTrue(reader.is_file())
        self.assertTrue(Path(result["payload"]["review_entry"]).is_file())
        self.assertTrue(list(self.public.rglob("*.md")))
        self.assertFalse((self.vault / "Mathmap").exists())
        self.assertEqual(load_state(self.run)["execution"]["results"]["textbook-gate1"]["status"], "passed")
        self.assertEqual(status(self.run)["status"], "awaiting_book_review")
        self.assertIn("wait", status(self.run)["next_action"])
        self.assertEqual(resume(self.run, retry=True)["status"], "awaiting_approval")
        self.assertFalse((self.vault / "Mathmap").exists())

    def test_direct_write_and_force_are_blocked_before_user_approval(self):
        self.publish()
        with self.assertRaisesRegex(RuntimeError, "explicit approval"):
            BookChunksImport(self.vault, self.public).apply()
        with self.assertRaisesRegex(RuntimeError, "explicit approval"):
            migrate_source_canvases(self.vault, self.public, source_id=self.spec["source_id"],
                                    system_name=self.spec["system_name"], apply=True)
        with self.assertRaisesRegex(RuntimeError, "explicit approval"):
            advance_stage(self.run, STAGES[3], force=True)
        self.assertFalse((self.vault / "Mathmap").exists())

    def test_current_approval_allows_import_and_retains_cut_package(self):
        self.publish()
        before = snapshot(self.public)
        approve_step(self.run, "textbook-link", "Test user explicitly approved this visible version")
        require_approved_package(self.public)
        result = BookChunksImport(self.vault, self.public).apply()
        self.assertFalse(result.get("errors"), result)
        self.assertFalse(result.get("conflicts"), result)
        self.assertTrue((self.vault / "Mathmap").is_dir())
        self.assertEqual(snapshot(self.public), before)

    def test_edit_after_approval_revokes_it_and_preserves_manual_changes(self):
        self.publish()
        approve_step(self.run, "textbook-link", "Test user explicitly approved this version")
        note = next(self.public.rglob("*.md"))
        note.write_text(note.read_text() + "\n")
        self.assertEqual(resume(self.run)["status"], "awaiting_approval")
        with self.assertRaisesRegex(RuntimeError, "explicit approval"):
            require_approved_package(self.public)
        with self.assertRaises(ValueError):
            approve_step(self.run, "textbook-link", "Cannot reuse stale evidence")
        with self.assertRaisesRegex(ValueError, "manual changes"):
            publish_package(self.vault, self.chunks, self.run, self.spec)
        record = json.loads((self.run / "textbook-review.json").read_text())
        self.assertEqual(record["status"], "awaiting_user_review")
        self.assertFalse((self.vault / "Mathmap").exists())

    def test_missing_marker_cannot_bypass_visible_package_gate(self):
        self.publish()
        (self.public / MARKER).unlink()
        with self.assertRaisesRegex(RuntimeError, "explicit user review"):
            BookChunksImport(self.vault, self.public).apply()

    def test_approval_cannot_write_to_another_vault_or_directory(self):
        self.publish()
        approve_step(self.run, "textbook-link", "Test user explicitly approved this target and version")
        other = self.root / "other-vault"
        other.mkdir()
        with self.assertRaisesRegex(RuntimeError, "target vault"):
            BookChunksImport(other, self.public).apply()
        with self.assertRaisesRegex(RuntimeError, "import destination"):
            BookChunksImport(self.vault, self.public, output="Elsewhere").apply()
        self.assertFalse((other / "Mathmap").exists())
        self.assertFalse((self.vault / "Elsewhere").exists())

    def test_approval_before_cutting_is_rejected(self):
        with self.assertRaises((ValueError, FileNotFoundError)):
            approve_step(self.run, "textbook-link", "Premature approval is invalid")
        self.assertFalse(load_state(self.run)["execution"]["approvals"])
