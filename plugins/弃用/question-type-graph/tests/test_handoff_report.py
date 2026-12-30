from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

from question_type_graph.common import write_json_atomic
from question_type_graph.handoff import HANDOFF_SCHEMA_VERSION, write_handoff_report
from question_type_graph.inventory import build_adapter_draft, build_inventory
from question_type_graph.profile import create_profile


class TestHandoffReport(unittest.TestCase):
    def test_adapter_draft_disables_canvas_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            q_md = root / "q.md"
            q_md.write_text("# 第一章 集合\n1. 已知集合 $A=\\{1,2\\}$。\n", encoding="utf-8")
            staging = root / "staging"
            vault = root / "vault"
            profile_path = staging / "profile.json"
            profile = create_profile(
                [f"questions={q_md}"],
                "集合测试",
                staging,
                vault,
                vault / "graph",
                "zh-CN",
                "unavailable",
                False,
            )
            raw_path = Path(profile["sources"][0]["markdown_path"])
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text(q_md.read_text(encoding="utf-8"), encoding="utf-8")
            write_json_atomic(profile_path, profile)
            inv = build_inventory(profile_path)
            draft = build_adapter_draft(profile_path, inv)
            self.assertFalse(draft["output_policy"]["generate_canvas"])

    def test_write_handoff_report_emits_json_and_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            q_md = root / "q.md"
            q_md.write_text("# 第一章 集合\n", encoding="utf-8")
            staging = root / "staging"
            vault = root / "vault"
            graph = vault / "graph"
            graph.mkdir(parents=True, exist_ok=True)
            (graph / "Q00000001.md").write_text("题干", encoding="utf-8")
            profile_path = staging / "profile.json"
            profile = create_profile(
                [f"questions={q_md}"],
                "交接测试",
                staging,
                vault,
                graph,
                "zh-CN",
                "unavailable",
                False,
            )
            write_json_atomic(profile_path, profile)
            h_path = staging / "hierarchy-manifest.json"
            c_path = staging / "question-type-manifest.json"
            a_path = staging / "answer-match-manifest.json"
            au_path = staging / "final-audit-report.json"
            write_json_atomic(h_path, {"entries": [{"key": "s1", "title": "题型一", "level": 1, "output": "t1.md"}]})
            write_json_atomic(c_path, {"questions": [{"question_id": "Q00000001", "question_kind": "exercise", "answer_status": "matched"}]})
            write_json_atomic(a_path, {"matches": [{"question_id": "Q00000001"}]})
            write_json_atomic(au_path, {"status": "passed", "errors": [], "warnings": []})

            payload = write_handoff_report(
                profile_path,
                h_path,
                c_path,
                a_path,
                au_path,
                staging / "handoff-report.json",
                staging / "handoff-report.md",
            )
            self.assertEqual(payload["schema_version"], HANDOFF_SCHEMA_VERSION)
            self.assertEqual(payload["source_format"], "exercise-tree")
            self.assertFalse(payload["canvas_included"])
            self.assertEqual(payload["summary"]["question_count"], 1)
            self.assertTrue((staging / "handoff-report.json").is_file())
            self.assertTrue((staging / "handoff-report.md").is_file())


if __name__ == "__main__":
    unittest.main()
