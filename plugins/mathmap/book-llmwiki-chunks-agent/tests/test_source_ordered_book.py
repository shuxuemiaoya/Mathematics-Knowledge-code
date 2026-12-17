from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from source_ordered_book import chapter_events, navigation_body, reader_blocks


class SourceOrderedBookTests(unittest.TestCase):
    def setUp(self):
        self.chapter = {"key": "ch", "title": "Chapter", "heading_lines": [10],
            "sections": [{"key": "sec", "title": "Section", "heading_lines": [20],
                "lessons": [{"key": "one", "title": "First", "heading_lines": [30], "content_range": [31, 39]},
                            {"key": "two", "title": "Second", "heading_lines": [50], "content_range": [51, 59]}],
                "section_exercise_sets": [{"key": "ex", "title": "Exercises", "heading_lines": [60], "content_range": [61, 65]}]}],
            "extension_units": [{"key": "preface", "title": "Preface", "heading_lines": [1], "content_range": [2, 8]},
                                {"key": "inside", "title": "Interleaved exploration", "heading_lines": [40], "content_range": [41, 49]},
                                {"key": "outside", "title": "After section", "heading_lines": [70], "content_range": [71, 79]}],
            "chapter_exercise_sets": [{"key": "end", "title": "Chapter exercises", "heading_lines": [80], "content_range": [81, 90]}]}
        self.lessons = [{"lesson_key": key, "path": "知识串联/" + key + ".md"} for key in ["one", "two", "preface", "inside", "outside"]]
        self.exercises = [{"page_key": key, "path": "题型/" + key + ".md"} for key in ["ex", "end"]]
        self.atoms = [{"canonical_local_id": "P1", "kind": "problem", "scope_key": "ch",
                       "placement": "chapter-intro", "source_range": [11, 15], "title": "Chapter introduction"}]
        self.paths = {"P1": "问题袋/情境引入.md"}

    def test_extension_between_lessons_does_not_move_after_section_exercises(self):
        events = chapter_events(self.chapter, self.atoms, self.lessons, self.exercises, self.paths)
        self.assertEqual([e["line"] for e in events], [1, 11, 20, 30, 40, 50, 60, 70, 80])
        self.assertTrue(next(e for e in events if e["line"] == 40)["nested"])
        self.assertFalse(next(e for e in events if e["line"] == 70)["nested"])

    def test_preface_is_embedded_once_before_root_chapter_heading(self):
        blocks, prefix = reader_blocks(self.chapter, self.atoms, self.lessons, self.exercises,
            self.paths, "组织层/Book/Chapter.md", "Book.md")
        self.assertEqual(len(prefix), 2)
        self.assertIn("preface.md", prefix[1])
        chapter_body = "\n".join(blocks)
        self.assertNotIn("preface.md", chapter_body)
        self.assertLess(chapter_body.index("one.md"), chapter_body.index("inside.md"))
        self.assertLess(chapter_body.index("inside.md"), chapter_body.index("two.md"))
        self.assertLess(chapter_body.index("two.md"), chapter_body.index("ex.md"))

    def test_organization_expands_every_unit_in_actual_source_order(self):
        structure = {"book": {"source_label": "Book"}, "chapters": [self.chapter]}
        body = navigation_body(structure, self.atoms, self.lessons, self.exercises, self.paths, "组织层/Book.md")
        self.assertLess(body.index("## Preface"), body.index("## Chapter"))
        positions = [body.index(target) for target in ["one.md", "inside.md", "two.md", "ex.md", "outside.md", "end.md"]]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("#### Interleaved exploration", body)
        self.assertIn("### After section", body)
        self.assertEqual(body.count("inside.md"), 1)

    def test_reader_does_not_repeat_chapter_intro_already_in_actual_lesson(self):
        self.lessons[0]["teaching_sequence"] = [{"role": "leading-problem", "local_id": "P1"}]
        blocks, prefix = reader_blocks(self.chapter, self.atoms, self.lessons, self.exercises,
            self.paths, "组织层/Book/Chapter.md", "Book.md")
        self.assertFalse(any("情境引入" in b for b in blocks))
        self.assertTrue(any("one.md" in b for b in blocks))
        body = navigation_body({"book": {"source_label": "Book"}, "chapters": [self.chapter]},
            self.atoms, self.lessons, self.exercises, self.paths, "组织层/Book.md")
        self.assertIn("Chapter introduction", body)

    def test_chapter_without_heading_lines_anchors_on_sections_and_extensions(self):
        ch = {
            "key": "ch-8",
            "title": "第八单元 可能性",
            "heading_lines": [],
            "sections": [
                {
                    "key": "sec-8.1",
                    "title": "不确定性",
                    "heading_lines": [5188],
                    "lessons": [
                        {"key": "l-8.1", "title": "不确定性", "content_range": [5189, 5250]}
                    ],
                }
            ],
            "extension_units": [],
            "chapter_exercise_sets": [],
        }
        body = navigation_body(
            {"book": {"source_label": "Book"}, "chapters": [ch]},
            [],
            [{"lesson_key": "l-8.1", "path": "知识串联/Book/第八单元 可能性/不确定性.md"}],
            [],
            {},
            "组织层/Book.md",
        )
        self.assertIn("## 第八单元 可能性", body)
        self.assertIn("### 不确定性", body)
        self.assertIn("[不确定性](", body)


if __name__ == "__main__":
    unittest.main()
