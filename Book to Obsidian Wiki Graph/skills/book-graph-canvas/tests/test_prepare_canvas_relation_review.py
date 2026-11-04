from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prepare_canvas_relation_review import relation_review_queue


class RelationReviewQueueTests(unittest.TestCase):
    def test_adjacent_atoms_are_candidates_until_a_semantic_edge_is_reviewed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            profile = {"source": {"sha256": "a" * 64},
                       "paths": {"book_root": temporary}, "categories": []}
            split = {"source_sha256": "a" * 64, "nodes": [
                {"key": "book-root", "parent_key": None},
                {"key": "ch", "title": "第一章", "parent_key": "book-root",
                 "node_type": "organizer", "category": "knowledge",
                 "organizer_type": "chapter"},
                {"key": "sec", "title": "1.1", "parent_key": "ch",
                 "node_type": "organizer", "category": "knowledge",
                 "organizer_type": "section"},
                {"key": "a", "title": "集合", "parent_key": "sec",
                 "node_type": "knowledge", "category": "knowledge",
                 "start_line": 10, "end_line": 12},
                {"key": "b", "title": "子集", "parent_key": "sec",
                 "node_type": "knowledge", "category": "knowledge",
                 "start_line": 13, "end_line": 18},
            ]}
            graph = {"source_sha256": "a" * 64, "edges": []}
            queue = relation_review_queue(profile, split, graph)
            self.assertEqual(queue["missing_relation_sections"], 1)
            self.assertEqual(queue["source_order_candidate_pairs"], 1)
            self.assertEqual(queue["sections"][0]["candidates"][0]["status"],
                             "candidate_only")
            graph["edges"] = [{"key": "semantic-a-b", "from": "note-a",
                               "to": "note-b", "label": "发展"}]
            queue = relation_review_queue(profile, split, graph)
            self.assertEqual(queue["status"], "passed")


if __name__ == "__main__":
    unittest.main()
