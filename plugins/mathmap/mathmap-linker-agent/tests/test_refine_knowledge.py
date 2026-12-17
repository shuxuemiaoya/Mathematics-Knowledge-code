from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import refine_knowledge as refine
import test_six_folder_import as fixtures


class KnowledgeRefinementTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SixFolderImportTests("runTest")
        self.fixture.setUp()
        graph_path = self.fixture.source / "book-graph.json"
        graph = json.loads(graph_path.read_text())
        self.raw = self.fixture.root / "raw.md"
        self.raw.write_text("## 完整函数说明\n定义中的变量属于实数。\n![](raw-image.png)\n")
        (self.fixture.root / "raw-image.png").write_bytes(b"raw image bytes")
        graph.update(source_markdown=str(self.raw), source_markdown_sha256=refine.sha(self.raw.read_bytes()))
        graph_path.write_text(json.dumps(graph))
        self.fixture.write("book-profile.json", json.dumps({"source": {"sha256": "a" * 64}}))
        self.fixture.write("原子层/知识点/K.md", "定义：f(x)=x。\n\n函数图像由自变量x和相应函数值f(x)确定的点(x,f(x))组成。\n\n![图](../../资源/a.png)")
        knowledge = self.fixture.source / "原子层/知识点/K.md"
        decision = self.fixture.review["nodes"]["原子层/知识点/K.md"]
        decision["sha256"] = refine.sha(knowledge.read_bytes())
        decision["pieces"][0]["end"] = len(refine.body(knowledge.read_text()))
        self.fixture.seal()
        self.importer = self.fixture.plan()
        self.importer.apply()
        self.vault = self.fixture.vault
        self.baseline = refine.prepare(self.vault, "book-a")
        self.kid = next(iter(self.baseline["pages"]))
        self.page = self.baseline["pages"][self.kid]

    def tearDown(self):
        self.fixture.tearDown()

    def review(self, operations=None):
        operations = operations or [{"action": "keep", "old_ids": [self.kid], "reason": "完整定义已核验，保留原文与来源。", "learning_objective": "掌握函数的定义"}]
        for operation in operations:
            operation.setdefault("review_method", "llm")
        return {"version": 1, "kind": "knowledge-refinement-review", "status": "passed", "source_id": "book-a", "baseline_sha256": self.baseline["artifact_sha256"], "operations": operations}

    def compose(self, components, **extra):
        page = {"id": self.kid, "title": "函数的完整定义", "components": components, **extra}
        return self.review([{"action": "composition", "old_ids": [self.kid], "reason": "补齐解释所需的完整变量范围与配图。", "learning_objective": "说明变量与函数的关系", "pages": [page]}])

    def files(self):
        return {p.relative_to(self.vault).as_posix(): p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}

    def test_dry_run_does_not_consume_numbers_and_keep_preserves_identity(self):
        before = self.files()
        review = self.review()
        review["operations"][0]["recommended_title"] = "函数的定义"
        plan = refine.RefinementPlan(self.vault, self.baseline, review).result()
        self.assertEqual(before, self.files())
        self.assertEqual(plan, refine.RefinementPlan(self.vault, self.baseline, review).result())
        entry = next(w for w in plan["writes"] if w["path"].endswith("函数的定义--000001.md"))
        self.assertIn(f'id: "{self.kid}"', entry["content"])
        self.assertIn("knowledge_number: 1", entry["content"])
        self.assertIn("source_spans:", entry["content"])
        record_before = json.loads(before["Mathmap/.mathmap-linker/sources/book-a.json"])
        refine.apply(self.vault, plan, self.fixture.root / "backup")
        record_after = json.loads((self.vault / "Mathmap/.mathmap-linker/sources/book-a.json").read_text())
        for key in ("coverage", "input_inventory", "review"):
            self.assertEqual(record_before[key], record_after[key])
        self.assertEqual(before["Mathmap/.mathmap-linker/source-archives/book-a.zip"], (self.vault / "Mathmap/.mathmap-linker/source-archives/book-a.zip").read_bytes())
        self.assertEqual(refine.replay_knowledge_overlay(record_after, self.baseline["origin_inventory_sha256"])["pages"][self.kid]["destination"], entry["path"])

    def test_raw_composition_tracks_images_removes_scope_motivations_and_preserves_corrections(self):
        current = {"type": "current", "id": self.kid, "sha256": self.page["teaching_sha256"]}
        raw_text = "\n".join(self.raw.read_text().splitlines()[0:3])
        context = {"type": "raw", "file": str(self.raw), "line_range": [1, 3], "sha256": refine.sha(raw_text)}
        review = self.compose([context, current], motivations=[], corrections=[{"old": "定义中的变量属于实数。", "new": "定义中的变量属于实数集。", "sha256": refine.sha("定义中的变量属于实数。"), "reason": "对照教材确认变量集合范围的表述。", "evidence": {"pdf_sha256": "a" * 64, "pages": [1]}}])
        plan = refine.RefinementPlan(self.vault, self.baseline, review).result()
        entry = next(w for w in plan["writes"] if w["path"].endswith("函数的完整定义--000001.md"))
        self.assertIn("完整函数说明", entry["content"])
        self.assertNotIn("## 完整函数说明", entry["content"])
        self.assertIn("实数集", entry["content"])
        self.assertNotIn("## 情境引入与思考", entry["content"])
        record = json.loads(next(w["content"] for w in plan["writes"] if w["path"].endswith("sources/book-a.json")))
        new_image = next(w for w in plan["writes"] if "attachments" in w["path"])
        self.assertEqual(record["assets"][new_image["path"]]["used_by"], [self.kid])
        self.assertEqual(record["assets"][new_image["path"]]["sha256"], new_image["after_sha256"])
        # CLI planning persists sorted JSON. Reloading changes object-key
        # order but must preserve the exact rendered bytes and apply digest.
        persisted = json.loads(refine.packed(plan))
        refine.apply(self.vault, persisted, self.fixture.root / "json-backup")
        self.assertEqual((self.vault / entry["path"]).read_text(), entry["content"])

    def test_exact_markdown_wiki_reference_html_and_canvas_targets_preserve_anchors(self):
        old = self.page["destination"]
        reference = self.vault / "Mathmap/manual.md"
        relative = old.removeprefix("Mathmap/")
        reference.write_text(f'# 手工笔记\n\n保留这段手工说明。\n\n[知识]({relative}#定义)\n[函数 $f(x)$]({relative}#定义)\n[[{old.removesuffix(".md")}#定义|别名]]\n[x]: {relative}#定义 "title"\n<a href="{relative}#定义">定义</a>\n`{relative}`\n')
        canvas = self.vault / "Mathmap/map.canvas"
        canvas.write_text(json.dumps({"nodes": [{"id": "n", "type": "file", "file": old, "x": 17, "y": 23}], "edges": []}))
        self.baseline = refine.prepare(self.vault, "book-a")
        review = self.review()
        review["operations"][0]["title"] = "函数定义"
        plan = refine.RefinementPlan(self.vault, self.baseline, review).result()
        text = next(w["content"] for w in plan["writes"] if w["path"] == "Mathmap/manual.md")
        self.assertIn("保留这段手工说明", text)
        self.assertEqual(text.count("#定义"), 5)
        self.assertIn("[函数 $f(x)$](", text)
        self.assertNotIn(f"[函数 $f(x)$]({relative}", text)
        self.assertIn(f'`{relative}`', text)
        self.assertIn("|别名]]", text)
        rewritten = json.loads(next(w["content"] for w in plan["writes"] if w["path"] == "Mathmap/map.canvas"))
        self.assertEqual((rewritten["nodes"][0]["x"], rewritten["nodes"][0]["y"]), (17, 23))

    def test_split_keeps_primary_id_and_new_number_without_source_coverage_changes(self):
        text = self.page["teaching_content"]
        image_at = text.index("函数图像由")
        first = {"type": "current", "id": self.kid, "range": [0, image_at], "sha256": refine.sha(text[:image_at])}
        second = {"type": "current", "id": self.kid, "range": [image_at, len(text)], "sha256": refine.sha(text[image_at:])}
        review = self.review([{"action": "split", "old_ids": [self.kid], "reason": "两个可独立复用的知识主题经过审核拆分。", "learning_objective": "分辨定义与图像", "pages": [{"id": self.kid, "title": "函数定义", "components": [first]}, {"id": "new:function-picture", "title": "函数图像", "components": [second], "source_order": [3, 1]}]}])
        plan = refine.RefinementPlan(self.vault, self.baseline, review).result()
        self.assertEqual(plan["summary"]["new_pages"], 2)
        self.assertTrue(any(w["path"].endswith("函数定义--000001.md") for w in plan["writes"]))
        self.assertTrue(any(w["path"].endswith("函数图像--000002.md") for w in plan["writes"]))
        record = json.loads(next(w["content"] for w in plan["writes"] if w["path"].endswith("sources/book-a.json")))
        self.assertEqual(len(record["knowledge_refinement"]["group_mapping"][self.page["group"]]), 2)

    def test_reviewed_image_only_body_and_broken_tex_are_still_blocked(self):
        text = self.page["teaching_content"]
        start = text.index("![")
        end = text.index(")", start) + 1
        image = {"type": "current", "id": self.kid, "range": [start, end], "sha256": refine.sha(text[start:end])}
        with self.assertRaisesRegex(ValueError, "knowledge-media-caption-fragment"):
            refine.RefinementPlan(self.vault, self.baseline, self.compose([image]))
        self.assertEqual(refine.teaching_issues("计算："), ["knowledge-label-only-fragment"])
        self.assertEqual(refine.teaching_issues("结论是 $\\frac{a}{b$。"), ["knowledge-unclosed-tex-group"])
        self.assertEqual(refine.teaching_issues("对所有实数a，a+0=a。"), [])

    def test_boundary_and_title_changes_need_model_review(self):
        review = self.compose([{"type": "current", "id": self.kid, "sha256": self.page["teaching_sha256"]}])
        review["operations"][0].pop("review_method")
        with self.assertRaisesRegex(ValueError, "llm review"):
            refine.RefinementPlan(self.vault, self.baseline, review)
        renamed = self.review()
        renamed["operations"][0].update(title="函数定义")
        renamed["operations"][0].pop("review_method")
        with self.assertRaisesRegex(ValueError, "llm review"):
            refine.RefinementPlan(self.vault, self.baseline, renamed)

    def test_stale_source_and_forged_out_of_scope_plan_are_blocked(self):
        plan = refine.RefinementPlan(self.vault, self.baseline, self.review()).result()
        bad = copy.deepcopy(plan)
        bad["writes"][0]["path"] = "outside.md"
        bad = refine.seal(bad)
        with self.assertRaisesRegex(ValueError, "escapes"):
            refine.apply(self.vault, bad, self.fixture.root / "bad-backup")
        knowledge = self.vault / self.page["destination"]
        knowledge.write_text(knowledge.read_text() + "\n手工新笔记\n")
        with self.assertRaisesRegex(ValueError, "stale"):
            refine.apply(self.vault, plan, self.fixture.root / "stale-backup")

    def test_new_projection_is_in_source_navigation_mapping_and_next_prepare(self):
        excerpt = self.raw.read_text().splitlines()[1]
        review = self.review()
        review["operations"].append({
            "action": "new", "review_method": "llm", "old_ids": [], "reason": "来源中有独立明确的变量范围说明，补入知识导航。",
            "learning_objective": "识别这里使用的变量范围", "pages": [{
                "id": "new:variable-domain", "template_id": self.kid,
                "title": "变量范围", "source_order": [4, 0], "motivations": [],
                "components": [{"type": "raw", "file": str(self.raw), "line_range": [2, 2], "sha256": refine.sha(excerpt)}],
            }],
        })
        plan = refine.RefinementPlan(self.vault, self.baseline, review).result()
        refine.apply(self.vault, json.loads(refine.packed(plan)), self.fixture.root / "new-backup")
        record = json.loads((self.vault / "Mathmap/.mathmap-linker/sources/book-a.json").read_text())
        unit = next(u for u in record["units"].values() if u.get("title") == "变量范围")
        navigation = (self.vault / self.importer.views[("root", "knowledge")]).read_text()
        self.assertIn("[变量范围]", navigation)
        self.assertTrue(any(unit["destination"] in targets for targets in record["source_node_targets"].values()))
        self.assertEqual(unit["pieces"], [])
        self.assertEqual(len(refine.prepare(self.vault, "book-a")["pages"]), 2)

    def test_mid_commit_failure_restores_original_files_and_ledger(self):
        review = self.review()
        review["operations"][0]["title"] = "函数定义"
        plan = refine.RefinementPlan(self.vault, self.baseline, review).result()
        before = self.files()
        original_replace = refine.os.replace
        calls = 0
        def fail_second(a, b):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated write failure")
            return original_replace(a, b)
        with patch.object(refine.os, "replace", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "simulated"):
                refine.apply(self.vault, plan, self.fixture.root / "rollback-backup")
        self.assertEqual(before, self.files())


if __name__ == "__main__":
    unittest.main()
