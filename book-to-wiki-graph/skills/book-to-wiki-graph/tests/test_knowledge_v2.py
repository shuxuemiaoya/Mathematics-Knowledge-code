from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

import test_semantic_atomization as fixtures

semantic = fixtures.semantic
materialize = fixtures.materialize_book
validator = fixtures.validate_book_graph
from knowledge_numbering import NAMED_POLICY, knowledge_filename, merge_ledgers, validate_ledger


class KnowledgeV2Tests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SemanticAtomizationTests()

    def test_short_method_is_independent_when_its_core_context_is_closed(self):
        lines = ["列举法：把集合的元素逐一列出，放在花括号内，用逗号分隔。"]
        atom = self.fixture.atom("method", [1, 1], "knowledge", "列举法", standalone_kind="method")
        self.assertLess(semantic.normalized_char_count(lines), 150)
        self.assertEqual(semantic.quality_issues(atom, lines, semantic.DEFAULT_ATOMIZATION, "round2", True), [])
        atom["independence_review"]["figures_references"] = "missing"
        atom["independence_review"]["can_study_independently"] = False
        codes = {i["code"] for i in semantic.quality_issues(atom, lines, semantic.DEFAULT_ATOMIZATION, "round2", True)}
        self.assertIn("knowledge-core-context-not-closed", codes)

    def test_long_knowledge_also_requires_internal_reading_evidence(self):
        lines = ["上图所示对象的各个性质依次说明如下。" * 20, "另一个单元。"]
        atom = self.fixture.atom("k", [1, 1], "knowledge", "性质说明")
        atom["independence_review"]["evidence_ranges"] = [[2, 2]]
        self.assertIn("knowledge-independent-reading-evidence-outside-atom", {i["code"] for i in semantic.quality_issues(atom, lines, semantic.DEFAULT_ATOMIZATION, "round2", True)})
        atom.pop("learning_objective")
        atom.pop("independence_review")
        codes = {i["code"] for i in semantic.quality_issues(atom, lines, semantic.DEFAULT_ATOMIZATION, "round2", True)}
        self.assertIn("knowledge-learning-objective-missing", codes)
        self.assertIn("knowledge-independent-reading-review-missing", codes)

    def test_round_two_blocks_missing_reading_review_even_after_boundaries_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            items = self.fixture.passed(Path(tmp))
            jobs = copy.deepcopy(items["jobs"])
            jobs["atomization"].update({"knowledge_unit_policy": "objective-and-context-closed", "independent_reading_review": "required-round2"})
            jobs = semantic.seal_artifact(jobs)
            first = copy.deepcopy(items["round1"])
            first["jobs_sha256"] = jobs["artifact_sha256"]
            first = semantic.seal_artifact(first)
            audits = copy.deepcopy(items["audit_jobs"])
            audits.update({"jobs_sha256": jobs["artifact_sha256"], "round_1_decisions_sha256": first["artifact_sha256"]})
            audits = semantic.seal_artifact(audits)
            second = copy.deepcopy(items["round2"])
            second["round_2_jobs_sha256"] = audits["artifact_sha256"]
            second["decisions"][0]["atoms"][0].pop("independence_review")
            final, queue = semantic.finalize_payload(jobs, first, audits, semantic.seal_artifact(second))
            self.assertEqual(final["status"], "review_required")
            self.assertIn("knowledge-independent-reading-review-missing", {i["code"] for i in queue["items"]})

    def test_named_files_survive_renaming_and_reuse_book_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = self.fixture.passed(root)
            profile = json.loads(items["profile"].read_text())
            profile["markdown_rendering"]["knowledge_filename_policy"] = NAMED_POLICY
            items["profile"].write_text(json.dumps(profile, ensure_ascii=False))
            book, graph_path = root / "book", root / "result" / "book-graph.json"
            materialize.materialize(items["manifest"], items["final_path"], book, graph_path)
            graph = json.loads(graph_path.read_text())
            key = materialize.final_key(items["final"]["atoms"][0])
            first = next(n for n in graph["nodes"] if n["key"] == key)
            self.assertEqual(first["knowledge_number"], 1)
            self.assertTrue(first["filename"].endswith("--000001.md"))
            self.assertIn("knowledge_number: 1", (book / first["filename"]).read_text())
            self.assertEqual(validator.validate_graph(graph_path, book)["errors"], [])
            items["final"]["atoms"][0]["title"] = "点线面体的运动关系"
            final = semantic.seal_artifact(items["final"])
            items["final_path"].write_text(json.dumps(final, ensure_ascii=False))
            materialize.materialize(items["manifest"], items["final_path"], book, graph_path, overwrite=True)
            renamed = json.loads(graph_path.read_text())
            current = next(n for n in renamed["nodes"] if n["key"] == key)
            self.assertEqual(current["filename"], "原子层/知识点/点线面体的运动关系--000001.md")
            self.assertEqual(graph["knowledge_numbering"], renamed["knowledge_numbering"])
            self.assertEqual(validator.validate_graph(graph_path, book)["errors"], [])
            self.assertFalse((book / first["filename"]).exists())
            # Categories outside knowledge retain their original filename policy.
            for n in renamed["nodes"]:
                if n.get("category") == "exercise":
                    self.assertRegex(n["filename"], r"/\d{4}-E\.md$")

    def test_new_earlier_unit_appends_without_reusing_retired_numbers(self):
        ledger = {"version": 1, "next_number": 8, "by_key": {"old": 3, "retired": 7}}
        from knowledge_numbering import reserve_number
        self.assertEqual(reserve_number(ledger, "old"), 3)
        self.assertEqual(reserve_number(ledger, "inserted-before-old"), 8)
        self.assertEqual(ledger["by_key"]["retired"], 7)
        self.assertEqual(knowledge_filename("同名知识", 8), "同名知识--000008.md")
        with self.assertRaises(ValueError):
            merge_ledgers(ledger, {"version": 1, "next_number": 9, "by_key": {"old": 4}})
        with self.assertRaises(ValueError):
            validate_ledger({"version": 1, "next_number": 2, "by_key": {"a": True}})

    def test_old_profile_does_not_silently_require_v2_review(self):
        old = {"mode": "llm-two-pass", "confidence_threshold": .9, "short_atom_confidence_threshold": .95}
        self.assertNotIn("knowledge_unit_policy", semantic.effective_config(old))
        self.assertEqual(materialize.final_key({"owner_key": "x", "source_range": [3, 5], "category": "knowledge", "title": "旧名"}), materialize.final_key({"owner_key": "x", "source_range": [3, 5], "category": "knowledge", "title": "新名"}))

    def test_knowledge_title_and_swallowed_definition_guards(self):
        self.assertEqual(validator.knowledge_title_issues("集合的概念"), [])
        self.assertEqual(validator.knowledge_title_issues("列举法"), [])
        self.assertEqual(validator.knowledge_title_issues("描述法"), [])
        self.assertIn("knowledge-title-code-only", validator.knowledge_title_issues("0001-K"))
        self.assertIn("knowledge-title-generic-placeholder", validator.knowledge_title_issues("1.4.1 充分条件与必要条件·核心概念"))
        self.assertIn("knowledge-title-punctuation-or-noise", validator.knowledge_title_issues("• • • • • •"))
        self.assertIn("knowledge-title-bare-list-prefix", validator.knowledge_title_issues("1. 周期性"))
        self.assertIn("knowledge-title-bare-list-prefix", validator.knowledge_title_issues("(4) 最大值、最小值"))
        self.assertIn("knowledge-title-question-or-fragment", validator.knowledge_title_issues("由计算工具得"))
        lines = [
            "#### 思考",
            "上面的例(3)到例(6)也都能组成集合吗？",
            "一般地，我们把研究对象统称为元素，把一些元素组成的总体叫做集合。",
            "全体非负整数组成的集合称为非负整数集（或自然数集），记作 N。",
        ]
        scenario_atom = self.fixture.atom("s", [1, 4], "scenario", "集合的概念·思考", scenario_role="reflection-question")
        codes = {i["code"] for i in semantic.quality_issues(scenario_atom, lines, semantic.DEFAULT_ATOMIZATION, "round2", True)}
        self.assertIn("scenario-swallows-formal-definition", codes)
        ex_lines = ["3. 求集合的并集。", "一般地，如果一个集合含有所研究问题中涉及的所有元素，那么就称这个集合为全集。", "例 5 设 U={1,2,3}，求补集。"]
        ex_atom = self.fixture.atom("e", [1, 3], "exercise", "练习 3")
        ex_codes = {i["code"] for i in semantic.quality_issues(ex_atom, ex_lines, semantic.DEFAULT_ATOMIZATION, "round2", True)}
        self.assertIn("exercise-swallows-teaching-content", ex_codes)



if __name__ == "__main__":
    unittest.main()
