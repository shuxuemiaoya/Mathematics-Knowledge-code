from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

import test_six_folder_import as fixture
from import_book_graph import BookImport, json_bytes
from audit_book_import import audit
from knowledge_number_ledger import LEDGER
from mathmap_registry import sha256_bytes, sha256_text
import refine_knowledge as refine


class NumberedKnowledgeImportTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.SixFolderImportTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)

    def refine_page(self, raw_context=False):
        fx = self.fx
        if raw_context:
            raw = fx.root / "frozen-raw.md"
            raw.write_text("# 数学来源\n对于自变量与函数值始终相等的对应，称为恒等函数。\n")
            graph = json.loads((fx.source / "book-graph.json").read_text())
            graph.update(source_markdown=str(raw), source_markdown_sha256=sha256_bytes(raw.read_bytes()))
            fx.write("book-graph.json", json.dumps(graph))
            fx.seal()
        fx.plan().apply()
        baseline = refine.prepare(fx.vault, "book-a")
        kid = next(iter(baseline["pages"]))
        origin = baseline["pages"][kid]
        components = [{"type": "current", "id": kid, "sha256": origin["teaching_sha256"]}]
        if raw_context:
            excerpt = raw.read_text().splitlines()[1]
            components.insert(0, {"type": "raw", "file": str(raw), "line_range": [2, 2], "sha256": sha256_text(excerpt)})
        review = {"version": 1, "kind": "knowledge-refinement-review", "status": "passed", "source_id": "book-a", "baseline_sha256": baseline["artifact_sha256"], "operations": [
            {"action": "composition", "review_method": "llm", "old_ids": [kid], "reason": "定义和原文示例共同给出可独立复用的恒等对应知识。", "learning_objective": "根据定义识别自变量与函数值相等的对应。", "pages": [
                {"id": kid, "title": "恒等函数的定义与示例", "components": components}]}]}
        plan = refine.RefinementPlan(fx.vault, baseline, review).result()
        refine.apply(fx.vault, plan, fx.root / "refinement-backup")
        return kid, origin, plan

    def test_new_source_uses_numbers_without_changing_kid(self):
        plan = self.fx.plan()
        knowledge = plan.units["k"]
        self.assertEqual(knowledge["id"], "K" + sha256_text("k")[:14])
        self.assertEqual(knowledge["destination"], "Mathmap/知识点/K--000001.md")
        self.assertEqual(knowledge["knowledge_number"], 1)
        plan.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertEqual(self.fx.plan().report()["summary"]["create"], 0)
        self.assertEqual(self.fx.plan().report()["summary"]["update"], 0)

    def test_published_legacy_source_without_ledger_keeps_its_paths(self):
        fx = self.fx
        state = {"version": 1, "files": {}, "owners": {}, "sources": {"book-a": {"label": "教材 A", "inventory_sha256": fx.review["inventory_sha256"]}}}
        path = fx.vault / "Mathmap/.mathmap-linker/import-registry.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(json_bytes(state))
        plan = fx.plan()
        self.assertIn("--K", plan.units["k"]["destination"])
        self.assertNotIn("knowledge_number", plan.units["k"])
        self.assertNotIn("Mathmap/" + LEDGER, plan.outputs)
        plan.apply()
        self.assertEqual(fx.plan().report()["changes"], [])

    def test_number_ledger_changes_after_planning_are_blocked(self):
        plan = self.fx.plan()
        path = self.fx.vault / "Mathmap" / LEDGER
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        with self.assertRaisesRegex(RuntimeError, "规划后目标变化"):
            plan.apply()
        with self.assertRaisesRegex(ValueError, "台账"):
            self.fx.plan()

    def test_refined_source_replays_approved_snapshot_with_zero_mutations(self):
        kid, origin, _ = self.refine_page()
        fx = self.fx
        before = {p.relative_to(fx.vault).as_posix(): p.read_bytes() for p in fx.vault.rglob("*") if p.is_file()}
        plan = fx.plan()
        self.assertTrue(plan.report()["replayed_knowledge_refinement"])
        self.assertEqual(plan.report()["changes"], [])
        plan.apply()
        after = {p.relative_to(fx.vault).as_posix(): p.read_bytes() for p in fx.vault.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(plan.units["k"]["id"], kid)
        self.assertFalse((fx.vault / origin["destination"]).exists())

    def test_refined_source_rejects_changed_old_review_or_manual_edits(self):
        self.refine_page()
        changed = copy.deepcopy(self.fx.review)
        changed["nodes"]["原子层/知识点/K.md"]["reason"] = "另一个切分决定"
        with self.assertRaisesRegex(ValueError, "专项迁移"):
            BookImport(self.fx.vault, self.fx.source, changed)
        record = json.loads((self.fx.vault / "Mathmap/.mathmap-linker/sources/book-a.json").read_bytes())
        page = next(iter(record["knowledge_refinement"]["pages"].values()))
        path = self.fx.vault / page["destination"]
        path.write_text(path.read_text() + "\n手工批注。\n")
        with self.assertRaises(ValueError):
            self.fx.plan()

    def test_refinement_audit_verifies_current_and_raw_source_components(self):
        self.refine_page(raw_context=True)
        result = audit(self.fx.vault, "book-a", source=self.fx.source)
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["summary"]["knowledge_components"], 2)
        raw = self.fx.root / "frozen-raw.md"
        raw.write_text(raw.read_text() + "来源已变化。\n")
        result = audit(self.fx.vault, "book-a", source=self.fx.source)
        self.assertIn("knowledge_component_invalid", {i["kind"] for i in result["errors"]})
        with self.assertRaisesRegex(ValueError, "来源证据"):
            self.fx.plan()


if __name__ == "__main__":
    unittest.main()
