from __future__ import annotations
import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from chunks_core import atomic_write_json, seal_artifact, sha256_file
from chunks_core import VALID_ACTIVITY_PREFIXES, prefixed_atom_filename
from exercise_layouts import validate_exercise_layouts
from materialize_chunks import materialize_chunks
from generate_report import generate_chunking_report
from validate_chunks import validate_chunk_corpus


def fixture(root):
    lines = ["## Chapter", "## Section", "## Lesson", "## Basic", "1. $1+1$",
             "## Advanced", "2. $2+2$", "## Exercises", "## Review", "1. $3+3$",
             "## Application", "2. $4+4$", "## Chapter exercises", "## Explore", "1. $5+5$"]
    raw = root / "book.raw.md"
    raw.write_text("\n".join(lines) + "\n")
    lesson = {"key": "lesson", "title": "Lesson", "heading_lines": [3], "content_range": [4, 7]}
    section_ex = {"key": "section-ex", "title": "Exercises", "heading_lines": [8], "content_range": [9, 12]}
    chapter_ex = {"key": "chapter-ex", "title": "Chapter exercises", "heading_lines": [13], "content_range": [14, 15]}
    structure = {"status": "passed", "book": {"source_id": "grouping-test", "source_label": "Grouping test",
        "system_name": "Test system", "subject_code": "070", "book_title": "Whole book"},
        "source": {"path": str(raw), "sha256": sha256_file(raw)},
        "paths": {"raw_markdown": str(raw)}, "raw_markdown_sha256": sha256_file(raw),
        "chapters": [{"key": "chapter", "title": "Chapter", "heading_lines": [1],
            "sections": [{"key": "section", "title": "Section", "heading_lines": [2],
                          "lessons": [lesson], "section_exercise_sets": [section_ex]}],
            "extension_units": [], "chapter_exercise_sets": [chapter_ex]}]}
    atoms = []
    for i, (line, scope, role) in enumerate([(5, "section", "lesson-practice"), (7, "section", "lesson-practice"),
            (10, "section-ex", "section-exercise"), (12, "section-ex", "section-exercise"),
            (15, "chapter-ex", "chapter-exercise")], 1):
        atoms.append({"local_id": "q" + str(i), "canonical_local_id": "LQ070" + str(i).zfill(9),
            "kind": "question", "title": "Question " + str(i), "scope_key": scope,
            "lesson_key": "lesson" if role == "lesson-practice" else None, "question_role": role,
            "source_range": [line, line], "source_ranges": [[line, line]], "knowledge_local_ids": []})
    aliases = {a["local_id"]: a["canonical_local_id"] for a in atoms}
    def h(line): return {"type": "heading", "level": 2, "text": lines[line-1][3:], "source_line": line}
    def q(i): return {"type": "embed", "local_id": "q" + str(i)}
    layouts = {"lesson:practice": [h(4), q(1), h(6), q(2)],
               "section-ex": [h(9), q(3), h(11), q(4)], "chapter-ex": [h(14), q(5)]}
    return lines, structure, atoms, aliases, layouts


class ExerciseLayoutsTests(unittest.TestCase):
    def test_verified_native_reading_columns_keep_their_source_names(self):
        for column in ["阅读与思考", "文献阅读与数学写作"]:
            self.assertIn(column, VALID_ACTIVITY_PREFIXES)
            self.assertEqual(prefixed_atom_filename("problem", "数学阅读任务", activity_prefix=column),
                             "问题袋/" + column + "-数学阅读任务.md")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lines, self.structure, self.atoms, self.aliases, self.layouts = fixture(self.root)

    def validate(self, layouts):
        errors = []
        out = validate_exercise_layouts(layouts, self.atoms, self.aliases, self.structure, self.lines, errors)
        return out, errors

    def test_aliases_and_frozen_headings_are_preserved(self):
        out, errors = self.validate(self.layouts)
        self.assertEqual(errors, [])
        self.assertEqual(out["section-ex"][1]["local_id"], self.aliases["q3"])
        self.assertEqual(out["section-ex"][0]["source_line"], 9)

    def test_missing_duplicate_foreign_and_reordered_questions_are_rejected(self):
        for change in ["missing", "duplicate", "foreign", "reordered"]:
            with self.subTest(change=change):
                layouts = copy.deepcopy(self.layouts)
                blocks = layouts["section-ex"]
                if change == "missing": blocks.pop()
                if change == "duplicate": blocks.append(copy.deepcopy(blocks[1]))
                if change == "foreign": blocks[1]["local_id"] = "q1"
                if change == "reordered": blocks[1], blocks[3] = blocks[3], blocks[1]
                self.assertTrue(self.validate(layouts)[1])

    def test_fabricated_or_moved_or_question_overlapping_heading_is_rejected(self):
        for change in ["fabricated", "moved", "overlap"]:
            with self.subTest(change=change):
                layouts = copy.deepcopy(self.layouts)
                if change == "fabricated": layouts["section-ex"][0]["text"] = "Not in source"
                if change == "moved": layouts["section-ex"][0] = copy.deepcopy(layouts["chapter-ex"][0])
                if change == "overlap": layouts["section-ex"][0].update(source_line=10, text="1. $3+3$")
                self.assertTrue(self.validate(layouts)[1])

    def test_free_prose_unknown_pages_and_inline_body_blocks_are_rejected(self):
        for bad in [{"unknown": self.layouts["chapter-ex"]}, {"section-ex": [{"type": "text", "text": "invention"}]},
                    {"section-ex": []}, ["not-a-map"]]:
            self.assertTrue(self.validate(bad)[1])

    def test_default_old_layout_is_unchanged(self):
        out, errors = self.validate(None)
        self.assertEqual(out, {})
        self.assertEqual(errors, [])

    def materialize(self, output, layouts):
        sf = self.root / "structure-final.json"
        atomic_write_json(sf, seal_artifact(self.structure))
        cf = self.root / "chunk-final.json"
        atomic_write_json(cf, seal_artifact({"status": "passed", "structure_final_sha256": sha256_file(sf),
            "atoms": self.atoms, "conventions": [], "tips": [], "excluded_lines": [1,2,3,4,6,8,9,11,13,14],
            "exercise_layouts": layouts}))
        sem = self.root / "semantics-final.json"
        atomic_write_json(sem, seal_artifact({"status": "passed", "chunk_final_sha256": sha256_file(cf),
            "concepts": [], "focuses": [], "concept_ownership": {}, "relations": []}))
        return materialize_chunks(sf, cf, sem, output, self.root)

    def test_all_three_actual_page_types_render_groups_without_mutating_questions(self):
        old = self.root / "old"
        new = self.root / "new"
        self.materialize(old, {})
        layouts, errors = self.validate(self.layouts)
        self.assertFalse(errors)
        index = self.materialize(new, layouts)
        pages = {p["page_key"]: p for p in index["exercise_pages"]}
        for key, headings in [("section-ex", ["Review", "Application"]),
                              ("chapter-ex", ["Explore"]), ("lesson:practice", ["Basic", "Advanced"])]:
            content = (new / pages[key]["path"]).read_text()
            positions = [content.index("## " + name) for name in headings]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(content.count("![]("), len(pages[key]["question_local_ids"]))
            self.assertNotIn("## " + headings[0], (old / pages[key]["path"]).read_text())
        for p in (old / "习题").glob("*.md"):
            self.assertEqual(p.read_bytes(), (new / "习题" / p.name).read_bytes())
        self.assertFalse(list(new.rglob("*.canvas")))

    def test_corpus_validator_accepts_only_the_declared_source_group_layout(self):
        output = self.root / "corpus"
        layouts, errors = self.validate(self.layouts)
        self.assertFalse(errors)
        index = self.materialize(output, layouts)
        generate_chunking_report(output, self.root)
        audit = validate_chunk_corpus(output, self.root, refresh_report=False)
        self.assertEqual(audit["status"], "passed", audit.get("errors"))
        exercise = output / next(p["path"] for p in index["exercise_pages"] if p["page_key"] == "section-ex")
        original = exercise.read_text()
        for bad in [original.replace("## Review", "## Invented"),
                    original + "\n# Undeclared heading\n",
                    original.replace("## Application", "Unreviewed prose")]:
            exercise.write_text(bad)
            generate_chunking_report(output, self.root)
            audit = validate_chunk_corpus(output, self.root, refresh_report=False)
            self.assertEqual(audit["status"], "failed")
            self.assertTrue(any(e["gate"] == "D10_exercise_layout" for e in audit["errors"]))

    def test_native_optional_column_survives_note_and_report_handoff(self):
        raw = Path(self.structure["paths"]["raw_markdown"])
        raw.write_text(raw.read_text() + "完成文献阅读写作任务。\n")
        self.structure["raw_markdown_sha256"] = sha256_file(raw)
        self.atoms.append({"local_id": "p-reading", "canonical_local_id": "p-reading", "kind": "problem",
            "title": "数学阅读写作任务", "activity_prefix": "文献阅读与数学写作",
            "source_range": [16, 16], "source_ranges": [[16, 16]], "scope_key": "chapter",
            "source_activity_label": "文献阅读与数学写作*", "source_activity_optional": True,
            "source_activity_heading_line": 15, "source_activity_pdf_page": 147})
        output = self.root / "reading"
        index = self.materialize(output, {})
        record = next(a for a in index["atoms"] if a["local_id"] == "p-reading")
        note = (output / record["path"]).read_text()
        self.assertIn('source_activity_label: "文献阅读与数学写作*"', note)
        self.assertIn("source_activity_optional: true", note)
        self.assertNotIn("source_activity_pdf_page:", note)
        report = generate_chunking_report(output, self.root)
        transferred = next(a for a in report["atoms"] if a["local_id"] == "p-reading")
        self.assertEqual(transferred["source_activity_pdf_page"], 147)
        self.assertTrue(transferred["source_activity_optional"])


if __name__ == "__main__":
    unittest.main()
