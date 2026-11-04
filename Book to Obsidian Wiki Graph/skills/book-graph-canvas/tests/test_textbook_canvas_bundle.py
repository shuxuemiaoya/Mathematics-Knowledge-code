from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_textbook_canvas_bundle import TextbookBundle


class TextbookCanvasBundleTests(unittest.TestCase):
    def test_example_only_knowledge_bridge_is_not_a_teaching_card(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            profile = {"source": {"sha256": "a" * 64},
                       "paths": {"book_root": str(root / "book")},
                       "categories": [{"role": "knowledge", "directory": "知识点"},
                                      {"role": "exercise", "directory": "习题"}]}
            bridge = {"key": "bridge", "title": "例题关联", "parent_key": "section",
                      "category": "knowledge", "node_type": "knowledge",
                      "start_line": 4, "end_line": 9}
            split = {"source_sha256": "a" * 64, "nodes": [
                {"key": "book-root", "title": "书", "parent_key": None,
                 "category": "root", "node_type": "organizer"},
                {"key": "chapter", "title": "第一章", "parent_key": "book-root",
                 "category": "knowledge", "node_type": "organizer",
                 "organizer_type": "chapter"},
                {"key": "section", "title": "1.1", "parent_key": "chapter",
                 "category": "knowledge", "node_type": "organizer",
                 "organizer_type": "section"},
                bridge,
                {"key": "example", "title": "例1", "parent_key": "bridge",
                 "category": "exercise", "node_type": "worked-example",
                 "start_line": 4, "end_line": 9},
            ]}
            builder = TextbookBundle(profile, split,
                                     {"source_sha256": "a" * 64, "edges": []},
                                     root / "book" / "Canvas")
            self.assertFalse(builder.visible(bridge))

    def test_three_levels_collapse_questions_into_section_portal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            book = root / "vault" / "book"
            for relative in (
                "知识点/第一章/第一章.md",
                "知识点/第一章/1.1/1.1.md",
                "知识点/第一章/1.1/集合.md",
                "知识点/第一章/1.1/元素.md",
                "习题/第一章/1.1/练习/练习.md",
                "习题/第一章/1.1/练习/第1题.md",
                "阅读/第一章/阅读.md",
                "知识点/第一章/小结/回顾.md",
                "知识点/第一章/小结/结构.md",
            ):
                path = book / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("内容\n", encoding="utf-8")
            profile = {
                "source": {"sha256": "a" * 64},
                "paths": {"book_root": str(book)},
                "categories": [
                    {"role": "knowledge", "directory": "知识点"},
                    {"role": "exercise", "directory": "习题"},
                    {"role": "reading", "directory": "阅读"},
                ],
            }
            split = {"source_sha256": "a" * 64, "nodes": [
                {"key": "book-root", "title": "书", "parent_key": None,
                 "category": "root", "node_type": "organizer"},
                {"key": "chapter", "title": "第一章", "parent_key": "book-root",
                 "category": "knowledge", "node_type": "organizer",
                 "organizer_type": "chapter", "filename": "第一章/第一章.md"},
                {"key": "section", "title": "1.1", "parent_key": "chapter",
                 "category": "knowledge", "node_type": "organizer",
                 "organizer_type": "section", "filename": "第一章/1.1/1.1.md"},
                {"key": "atom", "title": "集合", "parent_key": "section",
                 "category": "knowledge", "node_type": "knowledge",
                 "filename": "第一章/1.1/集合.md"},
                {"key": "atom-two", "title": "元素", "parent_key": "section",
                 "category": "knowledge", "node_type": "knowledge",
                 "filename": "第一章/1.1/元素.md"},
                {"key": "practice", "title": "练习", "parent_key": "section",
                 "category": "exercise", "node_type": "organizer",
                 "organizer_type": "practice", "filename": "第一章/1.1/练习/练习.md"},
                {"key": "question", "title": "第1题", "parent_key": "practice",
                 "category": "exercise", "node_type": "practice-question",
                 "filename": "第一章/1.1/练习/第1题.md"},
                {"key": "reading", "title": "阅读", "parent_key": "chapter",
                 "category": "reading", "node_type": "reading",
                 "filename": "第一章/阅读.md"},
                {"key": "summary", "title": "小结", "parent_key": "chapter",
                 "category": "knowledge", "node_type": "organizer",
                 "organizer_type": "section"},
                {"key": "recap", "title": "回顾", "parent_key": "summary",
                 "category": "knowledge", "node_type": "knowledge",
                 "filename": "第一章/小结/回顾.md"},
                {"key": "summary-structure", "title": "结构", "parent_key": "summary",
                 "category": "knowledge", "node_type": "knowledge",
                 "filename": "第一章/小结/结构.md"},
                {"key": "review", "title": "复习参考题", "parent_key": "chapter",
                 "category": "exercise", "node_type": "organizer",
                 "organizer_type": "section-exercise",
                 "filename": "第一章/复习参考题.md"},
            ]}
            builder = TextbookBundle(profile, split,
                                     {"source_sha256": "a" * 64, "edges": []},
                                     book / "Canvas")
            payloads, index = builder.plan(root / "profile.json")
            self.assertEqual(len(payloads), 3)
            self.assertEqual(len(index["chapter_maps"]), 1)
            self.assertEqual(len(index["section_maps"]), 1)
            self.assertEqual(index["section_maps"][0]["root_key"], "section")
            self.assertNotIn("summary", builder.section_paths)
            chapter = payloads[builder.root_paths["chapter"]]
            section = payloads[builder.section_paths["section"]]
            chapter_text = "\n".join(node.get("text", "") for node in chapter["nodes"])
            section_text = "\n".join(node.get("text", "") for node in section["nodes"])
            self.assertIn("⌕ 放大", chapter_text)
            self.assertIn("1 题", chapter_text)
            self.assertNotIn("第1题", chapter_text)
            self.assertIn("练习入口", section_text)
            self.assertNotIn("第1题", section_text)


if __name__ == "__main__":
    unittest.main()
