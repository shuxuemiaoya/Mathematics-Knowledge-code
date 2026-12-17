from __future__ import annotations
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

MATHMAP_PLUGINS = Path(__file__).resolve().parents[2]
for p in (
    MATHMAP_PLUGINS / "mathmap-pipeline-orchestrator/scripts",
    MATHMAP_PLUGINS / "book-llmwiki-chunks-agent/scripts",
    MATHMAP_PLUGINS / "mathmap-linker-agent/scripts",
    MATHMAP_PLUGINS / "mathmap-curator-agent/scripts",
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from quality_gate import evaluate_gate3_final, validate_layout_spec


class FinalGateScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Path(self.tmp.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.content = self.stack.enter_context(patch("content_audit.run_content_audit", return_value={"summary": {}}))
        self.links = self.stack.enter_context(patch("link_audit.run_link_audit",
            return_value={"broken_link_count": 0, "broken_anchor_count": 0}))
        self.stack.enter_context(patch("backlink_sync.run_backlink_sync", return_value={"files_to_update": 0}))
        self.schema = self.stack.enter_context(patch("schema_audit.audit_vault_schema", return_value={"summary": {}}))
        self.canvas = self.stack.enter_context(patch("canvas_audit.run_audit", return_value={"gate_passed": True}))

    def canvas_file(self, level, system):
        rel = f"canvas/一层/canvas-{system}.canvas" if level == "一层" else f"canvas/{level}/{system}/canvas-test.canvas"
        path = self.vault / "Mathmap" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"nodes": [], "edges": []}')

    def test_other_textbooks_do_not_supply_missing_levels_or_expand_canvas_scope(self):
        for level in ["一层", "二层", "三层", "四层"]:
            self.canvas_file(level, "Other")
        self.canvas_file("一层", "Wanted")
        result = evaluate_gate3_final(self.vault, system_name="Wanted")
        self.assertFalse(result["passed"])
        self.assertEqual(result["canvas_count"], 1)
        self.assertTrue(any(b["code"] == "missing_textbook_canvas_levels" for b in result["blocking_issues"]))
        self.assertTrue(all("Other" not in scope for scope in self.canvas.call_args.kwargs["scopes"]))

    def test_active_scope_and_manual_review_manifest_are_explicitly_forwarded(self):
        for level in ["一层", "二层", "三层", "四层"]:
            self.canvas_file(level, "Wanted")
        self.canvas_file("四层", "Other")
        scopes = ["Mathmap/知识点/知识点-a.md", "Mathmap/知识串联/Wanted"]
        manifest = {"source_id": "wanted", "manual_reference_nodes": []}
        result = evaluate_gate3_final(self.vault, system_name="Wanted", scopes=scopes,
            active_lesson_manifest=manifest)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["canvas_count"], 4)
        self.assertEqual(self.content.call_args.kwargs["scopes"], scopes)
        self.assertEqual(self.canvas.call_args.kwargs["active_lesson_manifest"], manifest)

    def test_exercise_only_scope_is_not_failed_by_other_books_canvases(self):
        self.canvas_file("一层", "Other")
        result = evaluate_gate3_final(self.vault, system_name="Wanted",
            scope="Mathmap/题型/按章节分类/Wanted", expect_canvas=False)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["canvas_count"], 0)
        self.canvas.assert_not_called()

    def test_current_source_handoff_cannot_pass_final_gate_without_master(self):
        for level in ["一层", "二层", "三层", "四层"]:
            self.canvas_file(level, "Wanted")
        mm = self.vault / "Mathmap"
        state = mm / ".mathmap-linker"
        (state / "sources").mkdir(parents=True)
        rel = "canvas/一层/canvas-Wanted.canvas"
        source = {"source_id": "wanted", "system_name": "Wanted", "source_format": "book-chunks-v2",
                  "body_immutability_policy": "preserve-chunks-verbatim/v1", "source_canvas_files": [rel], "units": {}}
        (state / "sources/wanted.json").write_text(json.dumps(source))
        registry = {"sources": {"wanted": {"maps": [f"Mathmap/{rel}"]}},
                    "files": {f"Mathmap/{rel}": hashlib.sha256((mm / rel).read_bytes()).hexdigest()}}
        (state / "source-canvas-registry.json").write_text(json.dumps(registry))
        result = evaluate_gate3_final(self.vault, system_name="Wanted")
        self.assertFalse(result["passed"])
        self.assertIn("missing_master_canvas", {b["code"] for b in result["blocking_issues"]})
        (mm / "canvas/miaomathmap.canvas").write_text('{"nodes":[],"edges":[]}')
        with patch("fuse_master_canvas.audit_master_canvas", return_value={"gate_passed": True}):
            self.assertTrue(evaluate_gate3_final(self.vault, system_name="Wanted")["passed"])
            (mm / rel).write_text('{"nodes":[{"id":"drift"}],"edges":[]}')
            result = evaluate_gate3_final(self.vault, system_name="Wanted")
            self.assertIn("source_canvas_hash_mismatch", {b["code"] for b in result["blocking_issues"]})

    def test_broken_anchors_and_pending_static_properties_are_hard_blockers(self):
        for kind in ["anchor", "properties"]:
            with self.subTest(kind=kind):
                self.links.return_value = {"broken_link_count": 0, "broken_anchor_count": int(kind == "anchor")}
                self.schema.return_value = {"summary": {"property_files_to_update": int(kind == "properties")}}
                result = evaluate_gate3_final(self.vault, system_name="Wanted", expect_canvas=False)
                self.assertFalse(result["passed"])
                expected = "broken_anchors" if kind == "anchor" else "static_properties_non_compliant"
                self.assertTrue(any(b["code"] == expected for b in result["blocking_issues"]))

    def test_only_exact_reviewed_or_baseline_git_deletions_are_accepted(self):
        (self.vault / ".git").mkdir()
        output = " D Mathmap/知识点/旧页.md\0 D Mathmap/其他.md\0"
        with patch("quality_gate.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=output, stderr="")):
            result = evaluate_gate3_final(self.vault, system_name="Wanted", expect_canvas=False,
                planned_deletions=["Mathmap/知识点/旧页.md"])
            self.assertFalse(result["passed"])
            self.assertEqual(result["unexpected_git_deletions"], ["Mathmap/其他.md"])
            result = evaluate_gate3_final(self.vault, system_name="Wanted", expect_canvas=False,
                planned_deletions=["Mathmap/知识点/旧页.md"], baseline_deleted=["Mathmap/其他.md"])
            self.assertTrue(result["passed"], result)

    def test_conflicting_scope_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_gate3_final(self.vault, system_name="Wanted", scope="a", scopes=["b"])

    def test_layout_accepts_current_chapter_section_maps_and_rejects_malformed_overrides(self):
        current = {"chapter_specs": {"第一章": {"sections": {
            "1.1 节": {"core_kps": ["知识点/知识点-向量.md"],
                       "aliases": {"知识点/知识点-向量.md": "向量表示"}}
        }, "themes": [], "edges": []}}}
        self.assertTrue(validate_layout_spec(current)["valid"])
        self.assertTrue(validate_layout_spec({"chapter_specs": {"第一章": {"sections": ["1.1 节"]}}})["valid"])
        current["chapter_specs"]["第一章"]["sections"]["1.1 节"]["aliases"] = ["wrong"]
        self.assertFalse(validate_layout_spec(current)["valid"])

    def test_git_rename_requires_review_of_original_path_but_copy_does_not(self):
        (self.vault / ".git").mkdir()
        output = "R  Mathmap/知识点/新页.md\0Mathmap/概念或公式/旧页.md\0C  Mathmap/复制.md\0Mathmap/原页.md\0"
        with patch("quality_gate.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=output, stderr="")):
            result = evaluate_gate3_final(self.vault, system_name="Wanted", expect_canvas=False)
            self.assertEqual(result["unexpected_git_deletions"], ["Mathmap/概念或公式/旧页.md"])
            result = evaluate_gate3_final(self.vault, system_name="Wanted", expect_canvas=False,
                planned_deletions=["Mathmap/概念或公式/旧页.md"])
            self.assertTrue(result["passed"], result)
