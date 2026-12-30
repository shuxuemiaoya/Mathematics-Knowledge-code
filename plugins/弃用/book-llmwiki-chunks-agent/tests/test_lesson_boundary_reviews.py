"""Lesson boundary review regressions for instruction resumed after practice."""
from __future__ import annotations
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from chunks_core import atomic_write_json, seal_artifact, sha256_file
from plan_structure import finalize_structure, prepare_structure_job
from recall_scanner import scan_exercise_return_candidates

SOURCE = "# 圆锥曲线\n## 抛物线\n研究范围、对称轴与顶点。\n## 练习\n1. 求焦点和准线。\n例 5 求焦弦关系。\n解：利用方程求轨迹。\n## 练习\n1. 求轨迹方程。\n"


class LessonBoundaryReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.raw = self.root / "book.raw.md"
        self.raw.write_text(SOURCE)
        self.profile = self.root / "chunks-profile.json"
        atomic_write_json(self.profile, seal_artifact({"book": {}, "source": {},
                          "paths": {"raw_markdown": str(self.raw)}}))

    def review(self, split=False, verdict=None):
        lessons = ([{"key": "properties", "title": "几何性质", "content_range": [3, 5]},
                    {"key": "applications", "title": "方程的应用", "content_range": [6, 9]}]
                   if split else [{"key": "properties", "title": "几何性质", "content_range": [3, 9]}])
        review = {"review_method": "llm", "profile_sha256": sha256_file(self.profile),
                  "raw_markdown_sha256": sha256_file(self.raw),
                  "chapters": [{"key": "ch", "title": "圆锥曲线", "heading_lines": [1],
                    "sections": [{"key": "sec", "title": "抛物线", "heading_lines": [2],
                                  "lessons": lessons}]}]}
        if verdict is not None:
            review["lesson_boundary_reviews"] = [verdict]
        path = self.root / "structure-review.json"
        atomic_write_json(path, review)
        return path

    def test_job_recalls_no_introduction_no_new_heading_boundary(self):
        job = prepare_structure_job(self.profile, self.root)
        self.assertEqual(job["exercise_return_candidates"][0]["line_range"], [4, 6])
        self.assertEqual(len(job["exercise_return_candidates"]), 1)

    def test_merged_lesson_without_specific_semantic_review_is_blocked(self):
        for verdict in [None, {"signal_id": "SIG-LB-4-6", "decision": "passed"}]:
            with self.subTest(verdict=verdict):
                with self.assertRaisesRegex(ValueError, "lesson_boundary_review_required"):
                    finalize_structure(self.profile, self.review(verdict=verdict), self.root)

    def test_two_lessons_pass_without_a_synthetic_introduction(self):
        final = finalize_structure(self.profile, self.review(split=True), self.root)
        lessons = [scope for scope in final["scopes"] if scope["scope_role"] == "lesson"]
        self.assertEqual([s["range"] for s in lessons], [[3, 5], [6, 9]])

    def test_scanner_does_not_force_a_split_when_llm_reviews_same_objective(self):
        verdict = {"signal_id": "SIG-LB-4-6", "decision": "same_learning_objective",
                   "lesson_key": "properties", "learning_objective": "比较同一方程的表示方法",
                   "rationale": "后续例题继续比较同一目标，仅练习形式改变。"}
        final = finalize_structure(self.profile, self.review(verdict=verdict), self.root)
        self.assertEqual(final["lesson_boundary_reviews"], [verdict])

    def test_foreign_or_duplicate_review_cannot_discharge_current_signal(self):
        with self.assertRaisesRegex(ValueError, "Unknown or duplicate"):
            finalize_structure(self.profile, self.review(verdict={"signal_id": "SIG-LB-999-1000"}), self.root)

    def test_code_and_math_labels_are_not_recalled(self):
        source = "```text\n## 练习\n例 5 引用\n```\n$$\n练习\n例 5 公式\n$$\n## 练习\n1. 只有练习，没有后续讲解。"
        self.assertEqual(scan_exercise_return_candidates(source.splitlines()), [])


if __name__ == "__main__":
    unittest.main()
