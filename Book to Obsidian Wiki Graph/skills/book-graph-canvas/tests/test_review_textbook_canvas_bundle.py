from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from review_textbook_canvas_bundle import digest, finalize, prepare


class ReviewBundleTests(unittest.TestCase):
    def test_every_canvas_needs_bound_review_decision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = [Path("overview.canvas"), Path("chapters/01.canvas"),
                     Path("sections/01-01.canvas")]
            entries = []
            for path in paths:
                canvas = root / path
                png = canvas.with_suffix(".png")
                canvas.parent.mkdir(parents=True, exist_ok=True)
                canvas.write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
                png.write_bytes(b"png fixture")
                entries.append({"path": path.as_posix(), "sha256": digest(canvas),
                                "png_path": png.relative_to(root).as_posix(),
                                "png_sha256": digest(png)})
            index = root / "canvas-index.json"
            index.write_text(json.dumps({"status": "passed", "profile": "/profile.json",
                                         "source_sha256": "a" * 64,
                                         "layout": {"mode": "three-level-constellation"},
                                         "atlas": entries[0],
                                         "chapter_maps": [entries[1]],
                                         "section_maps": [entries[2]]}), encoding="utf-8")
            jobs = prepare(index, root / "jobs.json")
            self.assertEqual(len(jobs["jobs"]), 3)
            decisions_path = root / "decisions.json"
            decisions = {"index_sha256": digest(index), "decisions": [
                {"path": entry["path"], "logic": "passed", "visual": "passed",
                 "review_note": "逐图检查了节点、连线和布局。"}
                for entry in entries
            ]}
            decisions_path.write_text(json.dumps(decisions, ensure_ascii=False),
                                      encoding="utf-8")
            report = finalize(index, decisions_path, root / "report.json")
            self.assertEqual(report["status"], "passed")
            decisions["decisions"].pop()
            decisions_path.write_text(json.dumps(decisions, ensure_ascii=False),
                                      encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "every Canvas"):
                finalize(index, decisions_path, root / "report.json")


if __name__ == "__main__":
    unittest.main()
