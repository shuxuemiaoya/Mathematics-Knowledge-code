"""Safety and actual-rendering regressions for source-ordered teaching projections."""
from __future__ import annotations
import copy
import sys
import tempfile
import unittest
from urllib.parse import unquote
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from chunk_book import finalize_chunks
from chunks_core import atomic_write_json, load_json, seal_artifact, sha256_file, sha256_text, verify_sealed_artifact
from extract_semantics import prepare_semantics_jobs
from generate_report import generate_chunking_report
from materialize_chunks import materialize_chunks
from validate_chunks import validate_chunk_corpus
from teaching_excerpts import validate_knowledge_contexts, knowledge_body


class TeachingExcerptsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lines = ["## 第一章", "## 1.1 正数", "## 正数的平方", "设 $x>0$。", "",
                      "## 思考", "为什么 $x^2>0$？", "", "正数乘正数为正数，所以 $x^2>0$。"]
        self.raw = self.root / "book.raw.md"
        self.raw.write_text("\n".join(self.lines) + "\n")
        self.sf = self.root / "structure-final.json"
        self.structure = {"status": "passed", "raw_markdown_sha256": sha256_file(self.raw),
            "book": {"source_id": "teaching-test", "source_label": "测试课本",
                     "system_name": "测试体系", "subject_code": "070", "book_title": "测试课本"},
            "source": {"path": str(self.raw), "sha256": sha256_file(self.raw)},
            "paths": {"raw_markdown": str(self.raw)}, "heading_lines": [1, 2, 3, 6],
            "scopes": [{"scope_key": "s", "lesson_key": "l", "scope_role": "lesson", "range": [4, 9]}],
            "chapters": [{"key": "ch", "title": "第一章", "heading_lines": [1],
                "sections": [{"key": "s", "title": "1.1 正数", "heading_lines": [2],
                    "lessons": [{"key": "l", "title": "正数的平方", "heading_lines": [3],
                                 "learning_objective": "理解正数平方为正", "content_range": [4, 9]}],
                    "section_exercise_sets": []}], "extension_units": [], "chapter_exercise_sets": []}]}
        self.k = {"local_id": "LK", "kind": "knowledge", "title": "正数的平方",
            "learning_objective": "根据正数条件说明其平方为正。", "lesson_key": "l", "scope_key": "s",
            "source_ranges": [[4, 4], [9, 9]],
            "role_spans": [{"role": "exposition", "source_range": [4, 4]},
                           {"role": "exposition", "source_range": [9, 9]}],
            "independence_review": {"subject": "closed", "can_study_independently": True}}
        self.p = {"local_id": "LP", "kind": "problem", "title": "解释平方的正性",
            "activity_prefix": "思考", "lesson_key": "l", "scope_key": "s", "source_range": [7, 7],
            "role_spans": [{"role": "question", "source_range": [7, 7]}]}
        self.dec = {"review_method": "llm", "atoms": [self.k, self.p], "tips": [], "conventions": [],
            "lesson_layouts": {"l": [{"type": "embed", "local_id": x} for x in ["LX1", "LP", "LX2"]]},
            "teaching_excerpts": [self.view("LX1", 4), self.view("LX2", 9)]}

    def view(self, lid, line):
        return {"local_id": lid, "knowledge_local_id": "LK", "lesson_key": "l",
                "source_ranges": [[line, line]], "source_sha256": sha256_text(self.lines[line-1]),
                "rationale": "Reviewed continuous source exposition at its original teaching position."}

    def finalize(self, decisions=None):
        self.raw.write_text("\n".join(self.lines) + "\n")
        self.structure["raw_markdown_sha256"] = sha256_file(self.raw)
        self.structure["source"]["sha256"] = sha256_file(self.raw)
        atomic_write_json(self.sf, seal_artifact(self.structure))
        decision = copy.deepcopy(self.dec if decisions is None else decisions)
        decision.update(structure_final_sha256=sha256_file(self.sf), raw_markdown_sha256=sha256_file(self.raw))
        path = self.root / "chunk-decisions.json"
        atomic_write_json(path, decision)
        return finalize_chunks(self.sf, path, self.root, strict_transitions=True)

    def test_new_public_d5_still_rejects_unreviewed_cross_problem_knowledge(self):
        bad = copy.deepcopy(self.dec)
        bad.pop("teaching_excerpts")
        bad["lesson_layouts"]["l"] = [{"type": "embed", "local_id": x} for x in ["LK", "LP"]]
        with self.assertRaises(ValueError):
            self.finalize(bad)
        errors = load_json(self.root / "chunk-final.json")["errors"]
        self.assertTrue(any(e["gate"] == "D5_knowledge_cross_example_discontinuity" for e in errors))

    def test_only_complete_exact_source_ordered_views_allow_interrupted_identity(self):
        final = self.finalize()
        self.assertEqual(final["status"], "passed")
        self.assertEqual([v["source_line_numbers"] for v in final["exposition_views"]], [[4], [9]])
        self.assertEqual([a["kind"] for a in final["atoms"]].count("knowledge"), 1)

    def test_missing_changed_reordered_duplicate_and_full_parent_presentations_fail(self):
        for mode in ["missing", "changed", "order", "duplicate", "full-parent", "cross-problem"]:
            with self.subTest(mode=mode):
                dec = copy.deepcopy(self.dec)
                if mode == "missing": dec["teaching_excerpts"].pop()
                if mode == "changed": dec["teaching_excerpts"][0]["source_sha256"] = "wrong"
                if mode == "order": dec["lesson_layouts"]["l"].reverse()
                if mode == "duplicate": dec["lesson_layouts"]["l"].append({"type": "embed", "local_id": "LX1"})
                if mode == "full-parent": dec["lesson_layouts"]["l"].append({"type": "embed", "local_id": "LK"})
                if mode == "cross-problem":
                    dec["teaching_excerpts"] = [{"local_id": "LXall", "knowledge_local_id": "LK", "lesson_key": "l",
                        "source_ranges": [[4, 9]], "source_sha256": "untrusted", "rationale": "not valid"}]
                with self.assertRaises(ValueError):
                    self.finalize(dec)

    def add_context(self):
        self.lines[3] = ""
        self.lines[6] = "已知 $x>0$。为什么 $x^2>0$？"
        givens = "已知 $x>0$。"
        self.k["source_ranges"] = [[9, 9]]
        self.k["role_spans"] = [{"role": "exposition", "source_range": [9, 9]}]
        self.k["independence_review"].update(context_required=True, required_context_sha256=[sha256_text(givens)])
        self.k["context_source_ranges"] = [{"source_parent_problem_id": "LP", "source_range": [7, 7],
            "char_range": [0, len(givens)], "excerpt": givens, "excerpt_sha256": sha256_text(givens),
            "role": "givens", "rationale": "Exact required condition stated in the preceding inquiry."}]
        self.dec["teaching_excerpts"] = [self.view("LX2", 9)]
        self.dec["lesson_layouts"]["l"] = [{"type": "embed", "local_id": x} for x in ["LP", "LX2"]]
        return givens

    def test_exact_context_is_used_for_independent_evidence_but_not_primary_coverage(self):
        givens = self.add_context()
        final = self.finalize()
        self.assertEqual(final["status"], "passed")
        jobs = prepare_semantics_jobs(self.root / "chunk-final.json", self.root)
        self.assertTrue(jobs["knowledge_jobs"][0]["body_text"].startswith(givens))
        parent = next(a for a in final["atoms"] if a["kind"] == "knowledge")
        self.assertEqual(parent["source_ranges"], [[9, 9]])

    def test_missing_wrong_parent_modified_question_and_out_of_bounds_contexts_fail(self):
        self.add_context()
        for mode in ["missing", "parent", "scope", "changed", "question", "bounds", "full-in-lesson"]:
            with self.subTest(mode=mode):
                dec = copy.deepcopy(self.dec)
                k = dec["atoms"][0]
                context = k["context_source_ranges"][0]
                if mode == "missing": k["context_source_ranges"] = []
                if mode == "parent": context["source_parent_problem_id"] = "LK"
                if mode == "scope": dec["atoms"][1]["lesson_key"] = "unrelated"
                if mode == "changed": context["excerpt"] += " invented"
                if mode == "question":
                    context.update(char_range=[0, len(self.lines[6])], excerpt=self.lines[6],
                                   excerpt_sha256=sha256_text(self.lines[6]))
                    k["independence_review"]["required_context_sha256"] = [context["excerpt_sha256"]]
                if mode == "bounds": context["char_range"] = [0, 999]
                if mode == "full-in-lesson":
                    dec.pop("teaching_excerpts")
                    dec["lesson_layouts"]["l"] = [{"type": "embed", "local_id": x} for x in ["LP", "LK"]]
                with self.assertRaises(ValueError):
                    self.finalize(dec)

    def test_multiline_formula_context_is_exactly_cut_from_its_complete_problem(self):
        lines = ["", "应该研究双曲线", "$$", r"\frac{x^2}{a^2}-\frac{y^2}{b^2}=1\quad(a>0,b>0)",
                 "$$", "的哪些几何性质？", "", "由标准方程研究双曲线的范围。"]
        formula = "\n".join(lines[2:5])
        problem = {"local_id": "LP", "kind": "problem", "lesson_key": "l", "scope_key": "s",
                   "source_range": [2, 6]}
        parent = {"local_id": "LK", "kind": "knowledge", "lesson_key": "l", "scope_key": "s",
                  "source_range": [8, 8], "independence_review": {"context_required": True,
                  "required_context_sha256": [sha256_text(formula)]},
                  "context_source_ranges": [{"source_parent_problem_id": "LP", "source_range": [3, 5],
                    "char_range": [0, len(formula)], "excerpt": formula, "excerpt_sha256": sha256_text(formula),
                    "role": "givens", "rationale": "Only the original standard equation, not the question."}]}
        errors = []
        validated = validate_knowledge_contexts([parent, problem], lines, set(), errors)
        self.assertEqual(errors, [])
        parent["context_source_ranges"] = validated["LK"]
        self.assertTrue(knowledge_body(parent, lines).startswith(formula))
        self.assertNotIn("哪些", knowledge_body(parent, lines))

    def test_exclusive_tip_consumes_only_a_bound_unowned_source_line_in_place(self):
        self.lines += ["", "运用结论时应先检查条件。"]
        self.structure["scopes"][0]["range"][1] = 11
        self.structure["chapters"][0]["sections"][0]["lessons"][0]["content_range"][1] = 11
        tip = {"local_id": "LT", "title": "先检查条件", "category": "方法提示", "body": self.lines[10],
               "source_range": [11, 11], "source_knowledge_ids": ["LK"], "lesson_key": "l"}
        self.dec["tips"] = [tip]
        use = {"tip_local_id": "LT", "knowledge_local_id": "LK", "lesson_key": "l",
               "source_ownership": "exclusive", "source_ranges": [[11, 11]], "source_excerpt": self.lines[10],
               "source_sha256": sha256_text(self.lines[10]), "tip_body_sha256": sha256_text(tip["body"]),
               "rationale": "Reviewed standalone margin tip, not a fake knowledge atom."}
        self.dec["tip_consumptions"] = [use]
        self.dec["lesson_layouts"]["l"].append({"type": "embed", "local_id": "LT"})
        final = self.finalize()
        self.assertEqual(final["exclusive_tip_coverage"], {"11": "LT"})
        bad = copy.deepcopy(self.dec)
        bad["lesson_layouts"]["l"].pop()
        with self.assertRaises(ValueError):
            self.finalize(bad)

    def test_multiple_exclusive_tip_lines_keep_a_valid_seal_after_json_roundtrip(self):
        self.lines += [""] * (101 - len(self.lines))
        self.lines[10] = "运用结论时应先检查条件。"
        self.lines[100] = "使用公式时应核对适用范围。"
        self.structure["scopes"][0]["range"][1] = 101
        self.structure["chapters"][0]["sections"][0]["lessons"][0]["content_range"][1] = 101
        for lid, line in [("LTfirst", 11), ("LTsecond", 101)]:
            body = self.lines[line - 1]
            self.dec["tips"].append({"local_id": lid, "title": "检查条件" + str(line),
                "category": "方法提示", "body": body, "source_range": [line, line],
                "source_knowledge_ids": ["LK"], "lesson_key": "l"})
            self.dec.setdefault("tip_consumptions", []).append({"tip_local_id": lid,
                "knowledge_local_id": "LK", "lesson_key": "l", "source_ownership": "exclusive",
                "source_ranges": [[line, line]], "source_excerpt": body,
                "source_sha256": sha256_text(body), "tip_body_sha256": sha256_text(body),
                "rationale": "Audited separate source-only tip."})
            self.dec["lesson_layouts"]["l"].append({"type": "embed", "local_id": lid})
        self.finalize()
        saved = load_json(self.root / "chunk-final.json")
        self.assertTrue(verify_sealed_artifact(saved))
        self.assertEqual(saved["exclusive_tip_coverage"], {"11": "LTfirst", "101": "LTsecond"})
        self.assertEqual(len(prepare_semantics_jobs(self.root / "chunk-final.json", self.root)["knowledge_jobs"]), 1)

    def materialize(self, subject_review=None):
        final = self.finalize()
        cf = self.root / "chunk-final.json"
        sem = self.root / "semantics-final.json"
        atomic_write_json(sem, seal_artifact({"status": "passed", "chunk_final_sha256": sha256_file(cf),
            "concepts": [], "relations": [{"type": "motivates", "from_local_id": "LP", "to_local_id": "LK"}],
            "focuses": [{"local_id": "LH", "knowledge_local_id": "LK", "title": "正数的平方",
                         "body": "$x>0\\Rightarrow x^2>0$", "excerpt": "正数乘正数为正数"}],
            "concept_ownership": {"LK": {"focus_local_id": "LH", "concept_local_ids": []}},
            **({"subject_review": subject_review} if subject_review else {})}))
        output = self.root / "output"
        index = materialize_chunks(self.sf, cf, sem, output, self.root)
        generate_chunking_report(output, self.root)
        return output, index

    def test_new_source_activity_and_derived_reference_preserve_view_sequence(self):
        from subject_profiles import subject_identity
        self.structure["book"].update(subject_code="080", subject_profile=subject_identity("physics"))
        self.p.update(activity_prefix="演示", source_activity_label="演示")
        card = {"local_id": "LM_test", "kind": "model", "title": "测试模型", "knowledge_local_id": "LK",
                "page": 1, "excerpt": "设 $x>0$。", "body": "该卡仅用于校验派生引用的教学序列。",
                "system": "测试对象", "reference_frame": "实验室", "assumptions": "明示条件", "limits": "仅用于测试"}
        output, index = self.materialize({"cards": [card], "formulas": {}})
        lesson = index["lessons"][0]
        self.assertEqual(sum(x["local_id"] == "LM_test" for x in lesson["teaching_sequence"]), 1)
        audit = validate_chunk_corpus(output, self.root, refresh_report=False)
        self.assertEqual(audit["errors"], [])

    def test_actual_materialization_has_one_k_and_source_ordered_contextual_views(self):
        self.add_context()
        output, index = self.materialize()
        self.assertEqual(len([a for a in index["atoms"] if a["kind"] == "knowledge"]), 1)
        self.assertEqual(len(index["exposition_views"]), 1)
        view = index["exposition_views"][0]
        body = (output / view["path"]).read_text()
        self.assertIn('organizer_role: "source-exposition-view"', body)
        self.assertNotIn("为什么", body)
        self.assertNotIn("已知", body)
        audit = validate_chunk_corpus(output, self.root, refresh_report=False)
        self.assertEqual(audit["status"], "passed", audit.get("errors"))
        lesson = output / index["lessons"][0]["path"]
        self.assertLess(unquote(lesson.read_text()).index("问题袋"), unquote(lesson.read_text()).index("讲解片段"))
        original = (output / view["path"]).read_text()
        (output / view["path"]).write_text(original + "\nInvented explanation.\n")
        generate_chunking_report(output, self.root)
        audit = validate_chunk_corpus(output, self.root, refresh_report=False)
        self.assertEqual(audit["status"], "failed")
        self.assertTrue(any(e["gate"] == "D5_teaching_view" for e in audit["errors"]))


if __name__ == "__main__":
    unittest.main()
