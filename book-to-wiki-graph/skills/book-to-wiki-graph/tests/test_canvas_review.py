from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import canvas_review
from PIL import Image
from validate_book_graph import sha256_file, validate_canvas_review_artifact


class CanvasReviewTests(unittest.TestCase):
    def test_prepare_binds_every_png_and_finalize_requires_logic_first_pass(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            canvas = root / "overview.canvas"
            png = root / "overview.png"
            manifest = root / "book-graph.json"
            index = root / "canvas-index.json"
            canvas.write_text(json.dumps({"nodes": [{"id": "n", "type": "text", "text": "Book", "x": 0, "y": 0, "width": 100, "height": 60}], "edges": []}), encoding="utf-8")
            Image.new("RGB", (20, 12)).save(png)
            manifest.write_text(json.dumps({"nodes": [], "relations": []}), encoding="utf-8")
            index.write_text(json.dumps({
                "schema_version": 3, "manifest": str(manifest), "book_root": str(root),
                "manifest_sha256": sha256_file(manifest),
                "atlas": {"role": "book-atlas", "root_key": "root", "path": "overview.canvas", "png_path": "overview.png",
                          "canvas_sha256": sha256_file(canvas), "png_sha256": sha256_file(png)},
                "chapter_maps": [], "section_maps": [],
            }), encoding="utf-8")
            jobs_path = root / "canvas-review-jobs.json"
            jobs = canvas_review.prepare(index, jobs_path)
            self.assertEqual(len(jobs["jobs"]), 1)
            decision = {
                "job_id": jobs["jobs"][0]["job_id"],
                "image_observations": ["PNG 已检查，节点边界清晰"],
                "logic": {"score": 1.0, "missing_relations": [], "wrong_relations": [], "orphan_nodes": [], "port_violations": []},
                "visual": {"score": 0.9, "visual_issues": []},
                "verdict": "passed", "confidence": 0.98,
                "actions": [{"priority": "logic", "action": "no-change", "evidence": "无逻辑修改"}],
            }
            draft_path = root / "canvas-review-draft.json"
            draft_path.write_text(json.dumps({
                "reviewer": {"type": "codex-agent", "model": "test"},
                "canvas_review_jobs_sha256": jobs["artifact_sha256"],
                "decisions": [decision],
            }, ensure_ascii=False), encoding="utf-8")
            decisions_path = root / "canvas-review-decisions.json"
            decisions = canvas_review.seal_decisions(jobs_path, draft_path, decisions_path)
            self.assertEqual(
                decisions["decisions"][0]["png_sha256"],
                jobs["jobs"][0]["png_sha256"],
            )
            report = canvas_review.validate(jobs_path, decisions_path)
            self.assertEqual(report["status"], "passed", report)
            final = canvas_review.finalize(jobs_path, decisions_path, root / "review")
            self.assertEqual(final["status"], "passed", final)
            self.assertTrue((root / "review" / "canvas-review-final.json").is_file())
            final_path = root / "review" / "canvas-review-final.json"
            self.assertEqual(validate_canvas_review_artifact(final_path, index), [])
            reused = canvas_review.prepare(index, root / "second-review.json", previous_review=final_path)
            self.assertEqual(len(reused["reusable_decisions"]), 1)

            decision["logic"]["wrong_relations"] = ["Wrong endpoint in the rendered map"]
            draft_path.write_text(json.dumps({
                "reviewer": {"type": "codex-agent"}, "canvas_review_jobs_sha256": jobs["artifact_sha256"],
                "decisions": [decision],
            }))
            canvas_review.seal_decisions(jobs_path, draft_path, decisions_path, overwrite=True)
            self.assertEqual(canvas_review.validate(jobs_path, decisions_path)["status"], "review_required")
            canvas.write_text('{"nodes": [], "edges": []}')
            self.assertIn("canvas-review-image-binding-invalid", {item["code"] for item in validate_canvas_review_artifact(final_path, index)})
            self.assertIn("canvas-review-image-changed", {item["code"] for item in canvas_review.validate(jobs_path, decisions_path)["errors"]})


if __name__ == "__main__":
    unittest.main()
