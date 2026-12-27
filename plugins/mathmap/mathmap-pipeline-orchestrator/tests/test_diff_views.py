import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from book_workflow import approve_review, prepare_adapter, prepare_pilot, submit
from diff_views import diff_view
from runtime_guard import file_sha
from series_templates import differences, inspect_source


class DiffViewsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "run"
        self.raw = self.root / "raw.md"
        self.raw.write_text("首章\n" + "长" * 800 + "题型1 边界\n下一行")
        self.state = {"book_workflow": {}, "target_vault": str(self.root / "vault"),
                      "processing_plan": {"subject": "math", "document_genre": "workbook-hybrid"},
                      "runtime_lock": {"source": {"path": str(self.raw), "sha256": file_sha(self.raw)}}}
        self.rows = [{"text": f"题型{1 + i % 2} 边界", "line": 2 + i, "parent": "方法帮", "layout": "左栏"}
                     for i in range(70)]
        self.rows.extend({"text": f"其他栏目{i}", "line": 100 + i} for i in range(10))
        self.binding = {"path": str(self.raw), "sha256": file_sha(self.raw)}
        prepare_adapter(self.run, self.state, "系列", self.rows, {}, raw_source=self.binding)

    def patch_group(self, group, pattern):
        patch = {"series_role_changes": [{"rule": {"role": "exercise", "pattern": pattern}}]}
        return prepare_adapter(self.run, self.state, "系列", [], patch, group=group, role="exercise")

    def test_summary_pages_drilldown_and_source_drift(self):
        first = diff_view(self.run)
        self.assertEqual((first["diff_count"], first["group_count"], len(first["groups"])), (80, 11, 6))
        self.assertLess(len(json.dumps(first, ensure_ascii=False)), 2000)
        second = diff_view(self.run, offset=first["next_offset"])
        self.assertIsNone(second["next_offset"])
        self.assertEqual(len({g["id"] for g in first["groups"] + second["groups"]}), 11)
        group = first["groups"][0]["id"]
        view = diff_view(self.run, group=group)
        self.assertIn("题型1", view["context"][1]["text"])
        self.assertLessEqual(max(len(r["text"]) for r in view["context"]), 180)
        self.assertEqual(diff_view(self.run, group=group, member=2)["excerpt"], "题型2 边界")
        self.raw.write_text("资料已变更")
        with self.assertRaisesRegex(ValueError, "已变化"):
            diff_view(self.run, group=group)

    def test_group_replay_checks_all_members_and_scope(self):
        first = diff_view(self.run)["groups"][0]["id"]
        with self.assertRaisesRegex(ValueError, "组外"):
            self.patch_group(first, ".*")
        self.assertEqual(diff_view(self.run)["diff_count"], 80)
        result = self.patch_group(first, "^题型1")
        self.assertEqual(result["replay"], {"id": first, "checked": 70, "remaining": 35})
        left = diff_view(self.run)["groups"][0]["id"]
        prepare_pilot(self.run, self.state, 1, 1)
        package = self.root / "pilot"
        package.mkdir()
        (package / "note.md").write_text("正文")
        submit(self.run, self.state, "pilot", package)
        with self.assertRaisesRegex(ValueError, "还有未命中"):
            approve_review(self.state, "pilot", "批准")
        self.assertEqual(self.patch_group(left, "^题型2")["replay"]["remaining"], 0)
        self.assertEqual(diff_view(self.run)["diff_count"], 10)

    def test_separate_context_and_embedded_examples(self):
        base = self.rows[0]
        groups = differences({}, [base, dict(base, parent="高考帮"), dict(base, layout="右栏")])
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups[0]["id"], differences({}, [base])[0]["id"])
        rules = {"content": {"roles": [{"role": "band", "pattern": f"题型{n}"} for n in (1, 2)]}}
        self.assertEqual(len(differences(rules, [dict(r, expected_role="other") for r in self.rows[:2]])), 2)
        prepare_pilot(self.run, self.state, 1, 1)
        package = self.root / "pilot"
        package.mkdir()
        answer = package / "Q1A1.md"
        answer.write_text("解析。"+ "长" * 500 + "。例3-4 下列判断\n例11 已知条件")
        report = submit(self.run, self.state, "pilot", package)
        groups = report["summary"]["groups"][:2]
        self.assertEqual({g["sample"]["question"] for g in groups}, {"11", "3-4"})
        first = diff_view(self.run, "pilot", group=groups[0]["id"])
        self.assertTrue(any(first["excerpt"] in line["text"] for line in first["context"]))
        with self.assertRaisesRegex(ValueError, "漏题"):
            approve_review(self.state, "pilot", "批准")
        answer.write_text("编辑后的答案")
        with self.assertRaisesRegex(ValueError, "已变化"):
            diff_view(self.run, "pilot", group=groups[0]["id"])

    def test_reviewed_numbered_titles_share_context_only_when_identified(self):
        self.raw.write_text("## 方法帮\n## 题型 1 运算\n## 题型 2 证明")
        reviewed = [{"text": text, "line": line, "parent": "方法帮", "expected_role": "question-type"}
                    for line, text in enumerate(("题型 1 运算", "题型 2 证明"), 2)]
        rows = inspect_source(self.raw, reviewed=reviewed)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(differences({}, rows[1:])), 1)
        self.assertEqual(len(differences({}, [dict(r, layout=None) for r in rows[1:]])), 2)
