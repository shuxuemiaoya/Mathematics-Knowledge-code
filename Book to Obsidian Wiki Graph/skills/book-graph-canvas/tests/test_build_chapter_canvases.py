from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_chapter_canvases import chapter_plans, concept_key


class ChapterCanvasTests(unittest.TestCase):
    def test_includes_cross_category_examples_practice_and_concepts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = {"paths": {"book_root": str(root / "vault" / "book"),
                                 "vault_root": str(root / "vault")}}
            split = {"nodes": [
                {"key": "book-root", "parent_key": None, "category": "root"},
                {"key": "ch1", "parent_key": "book-root", "category": "knowledge",
                 "organizer_type": "chapter", "title": "第一章",
                 "filename": "第一章/第一章.md"},
                {"key": "topic", "parent_key": "ch1", "category": "knowledge"},
                {"key": "example", "parent_key": "topic", "category": "exercise"},
                {"key": "practice", "parent_key": "ch1", "category": "exercise"},
                {"key": "question", "parent_key": "practice", "category": "exercise"},
            ]}
            concepts = {"concepts": [
                {"target": "概念/集合.md", "definition_unit": "topic"},
            ]}
            keys = ["group-ch1", "note-ch1", "note-topic", "note-example",
                    "note-practice", "note-question", concept_key("概念/集合.md")]
            graph = {"profile": "profile.json", "source_sha256": "source",
                     "nodes": [
                         {"key": key, "type": "group" if key == "group-ch1" else "text",
                          "x": 100, "y": 200, "width": 400, "height": 400}
                         for key in keys
                     ],
                     "edges": [
                         {"key": "a", "from": "note-ch1", "to": "note-topic"},
                         {"key": "b", "from": "note-topic", "to": "note-example"},
                         {"key": "c", "from": "note-ch1", "to": "note-practice"},
                         {"key": "d", "from": "note-practice", "to": "note-question"},
                         {"key": "e", "from": "note-topic", "to": concept_key("概念/集合.md")},
                     ]}
            plans = chapter_plans(profile, split, concepts, graph, root / "stage")
            self.assertEqual(len(plans), 1)
            plan = plans[0]
            self.assertEqual(plan["note_count"], 5)
            self.assertEqual(plan["concept_count"], 1)
            self.assertEqual(len(plan["manifest"]["edges"]), 5)
            self.assertEqual(plan["manifest"]["nodes"][0]["x"], 0)
            self.assertEqual(plan["manifest"]["nodes"][0]["y"], 0)
            self.assertEqual(
                plan["canvas_path"],
                (root / "vault" / "book" / "知识点" / "第一章" / "第一章.canvas").resolve(),
            )


if __name__ == "__main__":
    unittest.main()
