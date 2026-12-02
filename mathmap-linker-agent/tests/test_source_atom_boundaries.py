from __future__ import annotations

import json
import unittest

import test_six_folder_import as fixtures
from import_book_graph import body, json_bytes
from mathmap_registry import sha256_bytes, sha256_text


class SourceAtomBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests("runTest")
        self.fx.setUp()

    def tearDown(self):
        self.fx.tearDown()

    def approve(self, *files):
        changes = self.fx.review.setdefault("boundary_changes", {})
        for filename in files:
            raw = (self.fx.source / filename).read_bytes()
            text = body(raw.decode())
            changes[filename] = {"sha256": sha256_bytes(raw), "review_method": "llm", "reason": "用户要求局部修复，已核对原文范围。",
                                 "evidence": [{"start": 0, "end": len(text), "sha256": sha256_text(text)}]}

    def merge(self):
        filename = "原子层/情景引入/P.md"
        self.fx.review["nodes"][filename]["pieces"][0].update(group="k", kind="knowledge", title="函数的定义")
        self.fx.review.pop("problem_organization", None)
        return "原子层/知识点/K.md", filename

    def test_import_preserves_each_source_body_and_records_upstream_findings(self):
        filename = "原子层/知识点/K.md"
        text = "为了建立新的表示方法，我们首先考虑确定对象的几何要素。"
        self.fx.write(filename, text)
        decision = self.fx.review["nodes"][filename]
        decision.update(sha256=sha256_bytes(text.encode()), pieces=[
            {"start": 0, "end": len(text), "group": "k", "kind": "knowledge", "title": "表示方法"},
        ])
        # The independent concept card stays independent of the suspect setup.
        concept = self.fx.review["nodes"]["原子层/概念/C.md"]
        concept.pop("alias_to")
        concept["pieces"] = [{"start": 0, "end": len(body((self.fx.source / "原子层/概念/C.md").read_text())),
                              "group": "c", "kind": "concept_formula", "title": "函数定义"}]
        self.fx.seal()
        plan = self.fx.plan()
        self.assertEqual(plan.errors, [])
        self.assertEqual(plan.units["k"]["sources"], [filename])
        rendered = plan.outputs[plan.units["k"]["destination"]].decode()
        self.assertIn(text, rendered)
        self.assertNotIn("温度随时间变化，会得到怎样的函数？", rendered)
        report = plan.report()["source_atom_reuse"]
        self.assertEqual(report["changes"], [])
        self.assertTrue(any(issue["issue"] == "knowledge-may-be-introduction" for issue in report["issues"]))
        plan.apply()
        self.assertEqual(self.fx.plan().report()["changes"], [])
        published = fixtures.audit(self.fx.vault, "book-a", source=self.fx.source)
        self.assertTrue(published["passed"], published["errors"])
        self.assertEqual(published["source_atom_reuse"]["issues"], report["issues"])

    def test_cross_file_merge_requires_evidence_for_every_affected_file(self):
        knowledge, problem = self.merge()
        plan = self.fx.plan()
        self.assertTrue(any(error["kind"] == "source_atom_boundary_change" for error in plan.errors))
        with self.assertRaisesRegex(RuntimeError, "审计错误"):
            plan.apply()
        self.assertFalse((self.fx.vault / "Mathmap").exists())
        self.approve(knowledge)
        self.assertTrue(self.fx.plan().errors)
        self.approve(problem)
        plan = self.fx.plan()
        self.assertEqual(plan.errors, [])
        self.assertTrue(plan.report()["source_atom_reuse"]["changes"][0]["reviewed"])
        plan.apply()
        self.assertEqual(self.fx.plan().report()["changes"], [])

    def test_whole_file_split_blocks_even_when_both_pieces_cover_the_source(self):
        filename = "原子层/知识点/K.md"
        part = self.fx.review["nodes"][filename]["pieces"][0]
        cut = len("定义：f(x)=x。")
        self.fx.review["nodes"][filename]["pieces"] = [
            {**part, "end": cut}, {**part, "start": cut, "group": "k-image", "title": "函数图像"},
        ]
        self.assertIn("source-atom-split", {error.get("change") for error in self.fx.plan().errors})

    def test_hash_evidence_does_not_replace_model_boundary_review(self):
        files = self.merge()
        self.approve(*files)
        for approval in self.fx.review["boundary_changes"].values():
            approval.pop("review_method")
        self.assertIn("source_atom_boundary_change", {error["kind"] for error in self.fx.plan().errors})

    def test_reviewer_findings_and_boundary_evidence_are_hash_bound(self):
        filename = "原子层/知识点/K.md"
        self.fx.review["source_atom_issues"] = [{"file": filename, "sha256": "stale", "issue": "classification", "reason": "待复核"}]
        with self.assertRaisesRegex(ValueError, "来源原子问题"):
            self.fx.plan()
        self.fx.review.pop("source_atom_issues")
        files = self.merge()
        self.approve(*files)
        self.fx.review["boundary_changes"][filename]["evidence"][0]["sha256"] = "stale"
        with self.assertRaisesRegex(ValueError, "原文证据"):
            self.fx.plan()

    def test_context_projection_and_nonidentical_alias_cannot_append_text_silently(self):
        problem = "原子层/情景引入/P.md"
        self.fx.review["derived_knowledge"] = [{
            "file": problem, "start": 0, "end": len(body((self.fx.source / problem).read_text())),
            "group": "k", "kind": "knowledge", "title": "函数定义的上下文",
        }]
        self.assertIn("source-content-projected", {error.get("change") for error in self.fx.plan().errors})
        self.fx.review.pop("derived_knowledge")
        concept = "原子层/概念/C.md"
        text = "定义：f(x)=x。这里还有一个单独的限制条件。"
        self.fx.write(concept, text)
        self.fx.review["nodes"][concept]["sha256"] = sha256_bytes(text.encode())
        self.fx.seal()
        self.assertIn("alias-adds-source-content", {error.get("change") for error in self.fx.plan().errors})

    def test_existing_legacy_merge_is_reported_and_reimport_stays_idempotent(self):
        files = self.merge()
        self.approve(*files)
        self.fx.plan().apply()
        record_path = self.fx.vault / "Mathmap/.mathmap-linker/sources/book-a.json"
        record = json.loads(record_path.read_bytes())
        record.pop("source_atom_reuse")
        record["review"].pop("boundary_changes")
        self.fx.review.pop("boundary_changes")
        record_path.write_bytes(json_bytes(record))
        state_path = self.fx.vault / "Mathmap/.mathmap-linker/import-registry.json"
        state = json.loads(state_path.read_bytes())
        state["files"][record_path.relative_to(self.fx.vault).as_posix()] = sha256_bytes(record_path.read_bytes())
        state_path.write_bytes(json_bytes(state))
        plan = self.fx.plan()
        self.assertEqual(plan.errors, [])
        self.assertEqual(plan.report()["changes"], [])
        self.assertIn("inherited_source_atom_boundary_change", {issue["kind"] for issue in plan.warnings})
