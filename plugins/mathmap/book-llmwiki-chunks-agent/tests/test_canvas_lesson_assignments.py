"""Regression gates for lesson splits left pointing at a shared L4 canvas."""
from __future__ import annotations
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from canvas_audit import audit_distinct_lesson_canvas_assignments
from canvas_core import VaultIndex


class DistinctLessonCanvasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mm = self.root / "Mathmap"
        self.lessons = self.mm / "知识串联/教材/章/节"
        self.canvases = self.mm / "canvas/四层/教材"
        self.lessons.mkdir(parents=True)
        self.canvases.mkdir(parents=True)
        self.shared = self.canvases / "canvas-性质.canvas"
        self.shared.write_text(json.dumps({"nodes": [], "edges": [], "mathmap": {
            "scope_key": "properties", "scope_keys": ["properties", "applications"],
            "shared_lesson_canvas": True}}))
        self.write_lesson("性质", "properties", self.shared.name)
        self.write_lesson("方程应用", "applications", self.shared.name)

    def write_lesson(self, name, key, canvas):
        (self.lessons / (name + ".md")).write_text(
            '---\norganizer_role: "lesson-unit"\nlesson_key: "' + key
            + '"\ncanvas: ["[[Mathmap/canvas/四层/教材/' + canvas + ']]"]\n---\n# ' + name)

    def audit(self, scopes=None):
        return audit_distinct_lesson_canvas_assignments(VaultIndex(self.root), scopes)

    def test_shared_flag_and_multi_scope_do_not_discharge_a_split(self):
        findings = self.audit()
        self.assertEqual([x["code"] for x in findings], ["distinct_lessons_share_l4_canvas"])
        self.assertEqual(findings[0]["lesson_keys"], ["applications", "properties"])

    def test_canvas_scope_finds_both_lesson_owners(self):
        self.assertEqual(len(self.audit(["canvas/四层/教材/canvas-性质.canvas"])), 1)

    def test_renamed_title_is_not_a_canvas_split(self):
        payload = json.loads(self.shared.read_text())
        payload["nodes"] = [{"type": "text", "text": "# 性质与应用"}]
        self.shared.write_text(json.dumps(payload))
        self.assertEqual(len(self.audit()), 1)

    def test_two_separate_canvases_pass(self):
        other = self.canvases / "canvas-应用.canvas"
        other.write_text('{"nodes": [], "edges": []}')
        self.write_lesson("方程应用", "applications", other.name)
        self.assertEqual(self.audit(), [])

    def test_explicit_review_requires_matching_lesson_owners_and_reason(self):
        payload = json.loads(self.shared.read_text())
        approval = {"authorization": "user-explicit", "review_method": "llm", "reason": "用户要求保留这两个课时的共同复习图。", "lesson_keys": ["properties", "applications"]}
        payload["mathmap"]["shared_lesson_canvas_approval"] = approval
        self.shared.write_text(json.dumps(payload))
        self.assertEqual(self.audit(), [])
        approval["lesson_keys"] = ["properties"]
        self.shared.write_text(json.dumps(payload))
        self.assertEqual(len(self.audit()), 1)

    def test_unrelated_scope_is_not_mutated_or_reported(self):
        self.assertEqual(self.audit(["canvas/四层/另一教材"]), [])


if __name__ == "__main__":
    unittest.main()
