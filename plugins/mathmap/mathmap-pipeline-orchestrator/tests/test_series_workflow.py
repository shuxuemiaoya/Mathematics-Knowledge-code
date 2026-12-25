import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from book_workflow import approve_review, approved, prepare_adapter, prepare_pilot, submit
from intake_triage import detect_subject
from pipeline_state import STAGES, _atomic_write_json, load_state
from series_templates import differences, inspect_source, match, portable, publish


def submit_fixture(run, scope, *, approve=True):
    state = load_state(run)
    package = run / ("fixture-" + scope)
    package.mkdir(exist_ok=True)
    (package / "entry.md").write_text("# 例题\n")
    if scope == "pilot":
        prepare_pilot(run, state, 1, 1)
    prepare_adapter(run, state, "示例系列", [{"text": "例题", "line": 1, "expected_role": "example"}],
                    {"content": {"roles": [{"role": "example", "pattern": "^例题$"}]}})
    submit(run, state, scope, package)
    if approve:
        approve_review(state, scope, "测试中用户明确批准")
    _atomic_write_json(run / "state.json", state)


class SeriesWorkflowTests(unittest.TestCase):
    def test_reuse_and_diff(self):
        with tempfile.TemporaryDirectory() as td:
            registry = Path(td)
            adapter = {"reviewer_confirmed": True, "profile": "/tmp/book", "answers": {"recovered_answers": [{}]},
                       "content": {"roles": [{"role": "band", "pattern": "^方法帮", "source_line": 12}]}}
            rows = [{"text": "方法帮", "expected_role": "band", "line": 10}]
            original = publish(registry, "math", "workbook-hybrid", "教材帮", adapter, rows, "book1")
            self.assertEqual(original, publish(registry, "math", "workbook-hybrid", "教材帮", adapter, rows, "book2"))
            self.assertIsNone(match(registry, "physics", "workbook-hybrid", "教材帮", rows))
            found = match(registry, "math", "workbook-hybrid", "教材帮 新版", rows)
            self.assertEqual(found["sources"], ["book1", "book2"])
            self.assertNotIn("source_line", str(found["rules"]))
            self.assertEqual(differences(found["rules"], rows), [])
            report = differences(found["rules"], rows + [{"text": "新考法", "band": "新考法", "line": 25}])
            self.assertEqual(report[0]["kind"], "new-band")
            self.assertEqual(report[0]["locations"], [{"line": 25}])
            self.assertEqual(set(portable(adapter)), {"content"})

    def test_missing_question_inside_table(self):
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td) / "source.md"
            raw.write_text("## 方法帮\n<table><tr><td>例3-4 下列结论正确的是</td></tr></table>")
            manifest = Path(td) / "qs.json"
            manifest.write_text('{"questions":[]}')
            issues = inspect_source(raw, manifest)
            self.assertEqual((issues[-1]["issue"], issues[-1]["line"]), ("missing-question", 2))

    def test_scope_and_drift(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run = root / "run"
            run.mkdir()
            src = root / "book.md"
            src.write_text("第一章\n第二章")
            state = {"book_workflow": {}, "processing_plan": {"subject": "math", "document_genre": "exercise-only"},
                     "target_vault": str(root / "vault"), "stages": {STAGES[1]: {"status": "pending"}},
                     "runtime_lock": {"source": {"path": str(src), "sha256": "book"}}}
            _atomic_write_json(run / "state.json", state)
            self.assertFalse(approved(state, "pilot"))
            submit_fixture(run, "pilot")
            state = load_state(run)
            self.assertTrue(approved(state, "pilot"))
            self.assertEqual((run / "pilot-input/pilot.md").read_text(), "第一章\n")
            with self.assertRaisesRegex(ValueError, "全书切分"):
                submit(run, state, "full", run / "full")
            (run / "fixture-pilot/entry.md").write_text("changed")
            self.assertFalse(approved(state, "pilot"))
            self.assertEqual(detect_subject("扫描资料")[0], "unknown")

    def test_cross_ref_and_reviewed_boundary_diff_filtering(self):
        rules = {"content": {"roles": [{"role": "band", "pattern": "^方法帮"}]}}
        obs = [
            {"text": "1 元素与集合", "line": 10, "expected_role": "knowledge-item", "band": True, "reviewed_boundary": True},
            {"text": "例5(2)", "line": 88, "file": "Q1A1.md", "resolution": "source-cross-reference", "evidence": "原文回引"},
            {"text": "未定界新栏目", "line": 99, "band": True},
        ]
        diffs = differences(rules, obs)
        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0]["kind"], "new-band")
        self.assertEqual(diffs[0]["excerpt"], "未定界新栏目")
