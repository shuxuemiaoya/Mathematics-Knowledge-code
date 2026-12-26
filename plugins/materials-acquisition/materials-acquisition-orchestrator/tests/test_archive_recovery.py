"""Exercise process death and restart using the regular CLI and a temporary volume."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_materials_orchestrator import SCRIPTS_DIR, VALID_PDF, _build_mock_whw
import acceptance_gate as gates
import pipeline_state as pipeline
import whw_organizer as organizer


class ArchiveRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vol, self.lib = _build_mock_whw(self.root)
        self.src = self.root / "inputs"
        self.src.mkdir()
        (self.src / "更多资料").mkdir()  # a mixed intake folder, not a single book
        self.journal = self.root / "run" / "move-journal.json"
        self.plan_path = self.root / "plan.json"

    def plan(self, mode="move"):
        plan = organizer.create_plan(self.src, self.lib, self.vol, mode=mode, allow_non_mount=True)
        self.plan_path.write_text(json.dumps(plan))
        return plan

    def command(self, name):
        args = [name, "--journal", str(self.journal)]
        if name != "status":
            args.append("--allow-non-mount")
        if name == "apply":
            args += ["--plan", str(self.plan_path)]
        return args

    def cli(self, name):
        result = subprocess.run([sys.executable, str(SCRIPTS_DIR / "whw_organizer.py"), *self.command(name)],
                                text=True, capture_output=True, check=True)
        return json.loads(result.stdout)

    def crash(self, fault, command="apply"):
        program = "import os, sys\nimport whw_organizer as org\nj = org.journal_io\n" + fault + "\norg.main(sys.argv[1:])"
        result = subprocess.run([sys.executable, "-c", program, *self.command(command)],
                                cwd=SCRIPTS_DIR, capture_output=True, text=True)
        self.assertEqual(result.returncode, 73, result.stderr)

    def test_between_items_resume_then_final_requires_evidence(self):
        for n in (1, 2):
            (self.src / f"高中数学知识清单{n}.pdf").write_bytes(VALID_PDF + str(n).encode())
        plan = self.plan()
        self.crash("""
original = j.save
def save(path, state):
    original(path, state)
    if state["executed_count"] == 1:
        os._exit(73)
j.save = save
""")
        self.assertEqual([a["state"] for a in self.cli("status")["actions"]], ["completed", "pending"])
        for _ in range(2):
            self.assertEqual(self.cli("apply")["executed_count"], 2)
        target = Path(plan["actions"][0]["target"]).parent
        run = self.journal.parent
        stages = pipeline.load_contract()["stages"]
        pipeline.init_run(run, "local-ingest", str(self.src), str(target))
        pipeline.advance_stage(run, stages[1], "skipped")
        pipeline.advance_stage(run, stages[2])
        pipeline.advance_stage(run, stages[3], artifact=str(self.journal))
        pipeline.advance_stage(run, stages[4])
        report = run / "final.json"
        for artifact in (None, str(report)):
            with self.assertRaises(ValueError):
                pipeline.advance_stage(run, stages[-1], artifact=artifact)
        self.assertEqual(pipeline.load_state(run)["stages"][stages[-1]]["status"], "pending")
        real = gates.gate3_final(target, volume_root=self.vol, allow_non_mount=True)
        for changes in ({"target": str(self.src)}, {"score": 84}, {"passed": False}, {"blocking_count": 1},
                        {"gate": "gate2_archive"}, {"evaluated_at": "2000-01-01T00:00:00Z"}):
            report.write_text(json.dumps({**real, **changes}))
            with self.assertRaises(ValueError):
                pipeline.advance_stage(run, stages[-1], artifact=str(report))
        report.write_text(json.dumps(real))
        with self.assertRaises(ValueError):
            pipeline.advance_stage(run, stages[-1], "skipped", artifact=str(report))
        self.assertEqual(pipeline.advance_stage(run, stages[-1], artifact=str(report))["status"], "passed")
        report.unlink()
        self.assertEqual(pipeline.load_state(run)["status"], "awaiting_final")
        report.write_text(json.dumps(real))
        self.cli("rollback")
        self.assertEqual(pipeline.load_state(run)["status"], "awaiting_final")

    def test_partial_merge_rollback_restores_all_files_and_keeps_library_copy(self):
        folder = "小学北师大版数学课本"
        staged = self.src / folder
        staged.mkdir()
        (staged / "a.pdf").write_bytes(VALID_PDF)
        (staged / "b.pdf").write_bytes(VALID_PDF + b"b")
        dst = Path(self.plan()["actions"][0]["target"])
        dst.mkdir(parents=True)
        (dst / "a.pdf").write_bytes(VALID_PDF)
        self.assertEqual(self.plan()["actions"][0]["status"], "merge_missing")
        self.crash("""
original = j.remove_original
def interrupt(path, op):
    original(path, op)
    os._exit(73)
j.remove_original = interrupt
""")
        self.assertFalse((staged / "a.pdf").exists())
        self.assertEqual(self.cli("rollback")["restored_count"], 1)
        self.assertEqual((staged / "a.pdf").read_bytes(), VALID_PDF)
        self.assertEqual((staged / "b.pdf").read_bytes(), VALID_PDF + b"b")
        self.assertEqual(list(dst.iterdir()), [dst / "a.pdf"])
        self.assertEqual(self.cli("rollback")["error_count"], 0)

    def test_crash_after_publish_and_changed_source(self):
        source = self.src / "高中数学知识清单.pdf"
        source.write_bytes(VALID_PDF)
        dst = Path(self.plan()["actions"][0]["target"])
        self.crash("""
def stop(path, op):
    os._exit(73)
j.remove_original = stop
""")
        self.assertEqual(dst.read_bytes(), source.read_bytes())
        source.write_bytes(b"another edition")
        with self.assertRaises(organizer.GuardError):
            organizer.apply_plan(json.loads(self.plan_path.read_text()), self.journal, allow_non_mount=True)
        self.assertEqual(source.read_bytes(), b"another edition")
        source.write_bytes(VALID_PDF)
        self.assertEqual(self.cli("apply")["executed_count"], 1)
        self.assertFalse(source.exists())
        self.cli("rollback")
        self.assertEqual(source.read_bytes(), VALID_PDF)
        self.assertFalse(dst.exists())

    def test_interrupted_copy_retries_and_keeps_the_source(self):
        source = self.src / "高中数学知识清单.pdf"
        source.write_bytes(VALID_PDF)
        plan = self.plan(mode="copy")
        dst = Path(plan["actions"][0]["target"])
        self.crash("""
def stop(src, dst):
    from pathlib import Path
    Path(dst).write_bytes(b'partial')
    os._exit(73)
j.copy_file = stop
""")
        with self.assertRaises(organizer.GuardError):
            organizer.apply_plan({**plan, "mode": "move"}, self.journal, allow_non_mount=True)
        self.assertFalse(dst.exists())
        self.cli("apply")
        self.assertEqual(dst.read_bytes(), source.read_bytes())
        self.cli("rollback")
        self.assertFalse(dst.exists())
        self.assertEqual(source.read_bytes(), VALID_PDF)

    def test_restart_rollback_after_unpublished_copy_was_discarded(self):
        src = self.src / "高中数学知识清单.pdf"
        src.write_bytes(VALID_PDF)
        dst = Path(self.plan()["actions"][0]["target"])
        self.crash("""
def stop(dst, op):
    os._exit(73)
j.publish = stop
""")
        self.crash("""
original = j.discard
def stop(tmp):
    original(tmp)
    os._exit(73)
j.discard = stop
""", command="rollback")
        self.assertEqual(self.cli("rollback")["error_count"], 0)
        self.assertEqual(src.read_bytes(), VALID_PDF)
        self.assertFalse(dst.exists())

    def test_legacy_journal_still_rolls_back(self):
        src = self.src / "高中数学知识清单.pdf"
        dst = self.lib / src.name
        dst.write_bytes(VALID_PDF)
        self.journal.parent.mkdir()
        self.journal.write_text(json.dumps({
            "schema_version": "1.0", "volume_root": str(self.vol), "library_root": str(self.lib),
            "executed": [{"mode": "move", "source": str(src), "target": str(dst)}],
            "executed_count": 1, "skipped_count": 0,
        }))
        self.assertEqual(self.cli("rollback")["restored_count"], 1)
        self.assertEqual(src.read_bytes(), VALID_PDF)
        self.assertFalse(dst.exists())

    def test_final_cannot_jump_over_archive_review(self):
        run = self.root / "run"
        stages = pipeline.load_contract()["stages"]
        pipeline.init_run(run, "web-textbook", "book", str(self.lib))
        with self.assertRaisesRegex(ValueError, "前序"):
            pipeline.advance_stage(run, stages[-1], artifact="final.json")
