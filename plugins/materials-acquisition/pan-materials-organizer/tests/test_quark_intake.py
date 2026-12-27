"""未分类整夹入库的本地预检，覆盖新方案与复用的历史方案。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts/quark_intake"))
import intake_batch
from build_intake_proposal import classify, validate_intake_proposal


class TestQuarkIntakeBookTitle(unittest.TestCase):
    def test_intake_moves_named_book_directly_under_workbooks(self):
        for module, name in [
            ("课堂同步", "高中数学《53单元突破卷》必修第一册"),
            ("总复习", "高中数学《53高考总复习》A版"),
        ]:
            self.assertEqual(classify(name)[:2], ("ingest", f"高中/数学/{module}/教辅"))
        self.assertEqual(classify("高中数学53")[:2], ("unclassified", None))

    def test_cached_intake_checks_the_final_path_before_cli(self):
        root = "高中/数学/课堂同步/教辅"
        for path, name in [(root + "/53", "53单元突破卷"), (root, "53")]:
            plan = {"new_folders": [{"plan_id": "dst", "parent_fid": "0", "path": path}],
                    "operations": [{"to": "dst", "items": [{"origin_name": name}]}]}
            with self.subTest(path=path, name=name), self.assertRaises(ValueError):
                validate_intake_proposal(plan)
        plan["operations"][0]["items"][0] = {"origin_name": "高中数学《53单元突破卷》"}
        validate_intake_proposal(plan)
        plan["operations"][0]["items"][0]["new_name"] = "曲一线"
        with self.assertRaises(ValueError):
            validate_intake_proposal(plan)

    def test_apply_of_stale_batch_is_rejected_before_quark_check(self):
        plan = {"new_folders": [{"plan_id": "dst", "parent_fid": "0",
                                 "path": "高中/数学/课堂同步/教辅/53"}],
                "operations": [{"to": "dst", "items": [{"origin_name": "53单元突破卷"}]}]}
        with tempfile.TemporaryDirectory() as task:
            (Path(task) / "proposal-old.json").write_text(json.dumps(plan), encoding="utf-8")
            with patch.object(sys, "argv", ["intake_batch", task, "session", "old", "--apply"]), \
                    patch.object(intake_batch, "run") as cli, self.assertRaises(ValueError):
                intake_batch.main()
            cli.assert_not_called()
