from __future__ import annotations
import copy
import hashlib
import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from canvas_manifest import canonical_node_sha256, validate_active_lesson_manifest
from canvas_audit import audit_single_canvas, run_audit
from canvas_updater import _attach_concepts_to_data, _parse_lesson_structure, batch_attach_concepts, build_full_scope_canvases, build_lesson_canvas_update
from canvas_updater import build_chapter_canvas_update
from canvas_core import VaultIndex
from test_canvas_updater import _build_fixture_vault
import canvas_core as cc


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SafeSourceCanvasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = _build_fixture_vault(Path(self.tmp.name))
        self.mm = self.root / "Mathmap"
        self.lesson = self.mm / "知识串联/人教A/第二章/2.1 节/平行判定.md"
        self.canvas = self.mm / "canvas/四层/人教A/canvas-平行判定.canvas"
        self.kp = {"id": "keep-kp", "type": "text", "text": "[[Mathmap/知识点/平行判定|手绘别名]]",
                   "x": 731, "y": 129, "width": 244, "height": 101, "color": "5", "teacher_note": "保留"}
        self.data = {"nodes": [self.kp], "edges": [], "mathmap": {"level": "四层"}, "teacher_metadata": {"keep": True}}
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))

    def manifest(self):
        return {"schema_version": "curator-active-lessons/v1", "source_id": "rja-1", "system_name": "人教A",
                "lessons": [{"path": self.lesson.relative_to(self.root).as_posix(), "sha256": sha(self.lesson)}],
                "exposition_views": []}

    def test_safe_update_preserves_existing_id_geometry_color_notes_edges_and_root_metadata(self):
        self.data["nodes"].append({"id": "manual-note", "type": "text", "text": "手工批注", "x": -400, "y": 700, "width": 170, "height": 80})
        self.data["edges"].append({"id": "manual-edge", "fromNode": "manual-note", "toNode": "keep-kp", "label": "自定义关系"})
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))
        index = VaultIndex(self.root)
        data, changes = build_lesson_canvas_update(index, self.lesson, self.canvas, preserve_manual_layout=True)
        kept = next(n for n in data["nodes"] if n["id"] == "keep-kp")
        for key in ["id", "x", "y", "width", "height", "color", "teacher_note"]:
            self.assertEqual(kept[key], self.kp[key])
        self.assertIn("手绘别名", kept["text"])
        self.assertIn("![[", kept["text"])
        self.assertIn(self.data["edges"][0], data["edges"])
        self.assertEqual(data["teacher_metadata"], {"keep": True})

    def test_only_proven_generated_pure_concept_boxes_are_migrated(self):
        generated = {"id": "generated", "type": "text", "text": "[[Mathmap/概念或公式/平行斜率公式|公式]]",
                     "mathmap_file": "Mathmap/概念或公式/平行斜率公式.md", "mathmap_atom_id": "C11111111111111",
                     "x": 10, "y": 400, "width": 360, "height": 56}
        manual = {**generated, "id": "manual", "text": generated["text"] + "\n教师批注：使用前先判斜率存在"}
        self.data["nodes"] += [generated, manual]
        index = VaultIndex(self.root)
        data, changes = _attach_concepts_to_data(index, self.canvas, self.data,
            protected_geometry_ids={"keep-kp"}, require_generated_evidence=True)
        self.assertNotIn("generated", {n["id"] for n in data["nodes"]})
        self.assertIn(manual, data["nodes"])
        self.assertTrue(any(c["kind"] == "blocked_unproven_manual_concept" for c in changes))

    def test_safe_batch_blocks_manual_concept_and_rolls_back_every_byte(self):
        manual = {"id": "manual", "type": "text", "text": "[[Mathmap/概念或公式/平行斜率公式|手工公式入口]]",
                  "x": 10, "y": 400, "width": 250, "height": 80}
        self.data["nodes"].append(manual)
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))
        before = self.canvas.read_bytes()
        with self.assertRaises(RuntimeError):
            batch_attach_concepts(self.root, scopes=[self.canvas.relative_to(self.root).as_posix()],
                preserve_manual_layout=True, apply=True, backup_dir=self.root / "backup")
        self.assertEqual(before, self.canvas.read_bytes())

    def test_source_manifest_hash_role_scope_and_duplicate_checks(self):
        index = VaultIndex(self.root)
        for mode in ["hash", "source", "outside", "duplicate", "role"]:
            with self.subTest(mode=mode):
                m = self.manifest()
                if mode == "hash": m["lessons"][0]["sha256"] = "wrong"
                if mode == "source": m["source_id"] = "another-source"
                if mode == "outside": m["lessons"][0]["path"] = "Mathmap/知识点/平行判定.md"
                if mode == "duplicate": m["lessons"].append(copy.deepcopy(m["lessons"][0]))
                if mode == "role":
                    m["lessons"][0]["path"] = "Mathmap/问题袋/思考-平行条件.md"
                with self.assertRaises(ValueError):
                    validate_active_lesson_manifest(index, "人教A", m)

    def test_safe_full_scope_requires_explicit_active_manifest(self):
        with self.assertRaises(ValueError):
            build_full_scope_canvases(self.root, "人教A", preserve_manual_layout=True)

    def manual_reference_fixture(self):
        focus = self.mm / "概念或公式/重点/重点-平行判定.md"
        focus.parent.mkdir(parents=True, exist_ok=True)
        focus.write_text('---\nid: "H11111111111111"\nkind: "focus"\n---\n平行判定。\n')
        node = {"id": "manual-ref", "type": "text", "text":
            "[[Mathmap/概念或公式/平行斜率公式|公式]]  \n[[Mathmap/概念或公式/重点/重点-平行判定|重点]]",
            "mathmap_file": "Mathmap/概念或公式/平行斜率公式.md", "mathmap_atom_id": "C11111111111111",
            "x": 7, "y": 610, "width": 244, "height": 64, "color": "3", "teacher_note": {"keep": True}}
        self.data["nodes"].append(node)
        self.data["edges"].append({"id": "ref-edge", "fromNode": "manual-ref", "toNode": "keep-kp", "label": "人工关系"})
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))
        manifest = self.manifest()
        manifest["manual_reference_nodes"] = [{"canvas_path": self.canvas.relative_to(self.root).as_posix(),
            "node_id": node["id"], "node_sha256": canonical_node_sha256(node), "review_method": "llm",
            "reason": "已审核的人工公式与重点组合参考框；保留全部内容与布局。", "action": "preserve-reference"}]
        return node, manifest

    def test_reviewed_manual_reference_preserves_complete_node_edges_and_root_and_is_idempotent(self):
        node, manifest = self.manual_reference_fixture()
        before = self.canvas.read_bytes()
        index = VaultIndex(self.root)
        validate_active_lesson_manifest(index, "人教A", manifest)
        data, changes = build_lesson_canvas_update(index, self.lesson, self.canvas, preserve_manual_layout=True)
        self.assertEqual(next(n for n in data["nodes"] if n["id"] == node["id"]), node)
        for edge in self.data["edges"]:
            self.assertIn(edge, data["edges"])
        self.assertEqual(data["teacher_metadata"], self.data["teacher_metadata"])
        self.assertFalse(any(c["kind"].startswith("blocked_") for c in changes))
        self.assertEqual(self.canvas.read_bytes(), before)
        again, repeated = _attach_concepts_to_data(index, self.canvas, data,
            protected_geometry_ids={n["id"] for n in data["nodes"]}, require_generated_evidence=True)
        self.assertEqual(data, again)
        self.assertEqual(repeated, [])

    def test_full_scope_and_batch_accept_exact_preservation_proof_and_second_run_writes_nothing(self):
        node, manifest = self.manual_reference_fixture()
        result = build_full_scope_canvases(self.root, "人教A", preserve_manual_layout=True,
            active_lesson_manifest=manifest, apply=True, backup_dir=self.root / "backup")
        self.assertEqual(result["validation_errors"], [])
        self.assertEqual(result["reviewed_manual_reference_count"], 1)
        self.assertIn(node, json.loads(self.canvas.read_text())["nodes"])
        manifest["lessons"][0]["sha256"] = sha(self.lesson)
        again = build_full_scope_canvases(self.root, "人教A", preserve_manual_layout=True, active_lesson_manifest=manifest)
        self.assertEqual(again["canvases_to_write"], 0)
        self.assertEqual(again["lessons_to_update"], 0)
        self.assertFalse(again["index_to_update"])
        batch = batch_attach_concepts(self.root, scopes=[self.canvas.relative_to(self.root).as_posix()],
            preserve_manual_layout=True, active_lesson_manifest=manifest)
        self.assertEqual(batch["canvases_to_update"], 0)

    def test_audit_cli_loads_same_explicit_manifest_and_keeps_canvas_readonly(self):
        node, manifest = self.manual_reference_fixture()
        proof = self.root / "active.json"
        report = self.root / "audit.json"
        proof.write_text(json.dumps(manifest, ensure_ascii=False))
        before = self.canvas.read_bytes()
        result = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/canvas_audit.py"),
            str(self.root), "--scope", self.canvas.relative_to(self.root).as_posix(),
            "--lesson-manifest", str(proof), "--report", str(report)], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("standalone_concept_card_forbidden", json.loads(report.read_text())["issue_summary"])
        self.assertEqual(self.canvas.read_bytes(), before)
    def test_auditor_only_annotates_reviewed_reference_and_default_remains_strict(self):
        node, manifest = self.manual_reference_fixture()
        before = self.canvas.read_bytes()
        index = VaultIndex(self.root)
        plain = audit_single_canvas(index, self.canvas.relative_to(self.mm).as_posix())
        self.assertIn("standalone_concept_card_forbidden", {i["code"] for i in plain["issues"]})
        result = run_audit(self.root, scopes=[self.canvas.relative_to(self.root).as_posix()], active_lesson_manifest=manifest)
        self.assertNotIn("standalone_concept_card_forbidden", result["issue_summary"])
        self.assertEqual(result["reviewed_manual_reference_notes"][0]["nodes"][0]["node_id"], node["id"])
        self.assertEqual(self.canvas.read_bytes(), before)

    def test_reference_proof_drift_in_any_node_field_or_staged_payload_is_blocked(self):
        node, manifest = self.manual_reference_fixture()
        for field, value in [("text", node["text"] + " "), ("height", 65), ("color", "4"), ("teacher_note", {"keep": False}), ("unknown", 1)]:
            with self.subTest(field=field):
                data = copy.deepcopy(self.data)
                next(n for n in data["nodes"] if n["id"] == node["id"])[field] = value
                self.canvas.write_text(json.dumps(data, ensure_ascii=False))
                with self.assertRaises(ValueError):
                    run_audit(self.root, active_lesson_manifest=manifest)
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))
        index = VaultIndex(self.root)
        validate_active_lesson_manifest(index, "人教A", manifest)
        data = copy.deepcopy(self.data)
        next(n for n in data["nodes"] if n["id"] == node["id"])["width"] = 245
        with self.assertRaises(ValueError):
            _attach_concepts_to_data(index, self.canvas, data, require_generated_evidence=True)

    def test_invalid_reference_proofs_fail_closed_even_outside_requested_audit_scope(self):
        node, manifest = self.manual_reference_fixture()
        for mode in ["duplicate", "missing", "action", "review", "reason", "higher", "another-book", "path-alias", "bad-target", "bad-kind", "bad-anchor"]:
            with self.subTest(mode=mode):
                m = copy.deepcopy(manifest)
                entry = m["manual_reference_nodes"][0]
                data = copy.deepcopy(self.data)
                ref = next(n for n in data["nodes"] if n["id"] == node["id"])
                if mode == "duplicate": m["manual_reference_nodes"].append(copy.deepcopy(entry))
                if mode == "missing": entry["node_id"] = "missing"
                if mode == "action": entry["action"] = "delete"
                if mode == "review": entry["review_method"] = "regex"
                if mode == "reason": entry["reason"] = " "
                if mode == "higher": entry["canvas_path"] = entry["canvas_path"].replace("四层", "二层")
                if mode == "another-book": entry["canvas_path"] = entry["canvas_path"].replace("人教A", "其他书")
                if mode == "path-alias": entry["canvas_path"] = "Mathmap/../" + entry["canvas_path"]
                if mode == "bad-target": ref["text"] += "\n[[Mathmap/知识点/平行判定]]"
                if mode == "bad-anchor": ref["text"] += "\n[[Mathmap/概念或公式/平行斜率公式#不存在]]"
                if mode == "bad-kind": ref["text"] += "\n[[Mathmap/概念或公式/无身份]]"; (self.mm / "概念或公式/无身份.md").write_text("无身份。")
                entry["node_sha256"] = canonical_node_sha256(ref)
                self.canvas.write_text(json.dumps(data, ensure_ascii=False))
                with self.assertRaises(ValueError):
                    run_audit(self.root, scopes=["Mathmap/canvas/一层"], active_lesson_manifest=m)

    def test_unreviewed_connected_reference_stays_blocked_and_cannot_borrow_another_node_proof(self):
        node, manifest = self.manual_reference_fixture()
        unknown = {**node, "id": "unknown"}
        self.data["nodes"].append(unknown)
        self.data["edges"].append({"id": "unknown-edge", "fromNode": "unknown", "toNode": "keep-kp"})
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))
        index = VaultIndex(self.root)
        validate_active_lesson_manifest(index, "人教A", manifest)
        data, changes = _attach_concepts_to_data(index, self.canvas, self.data, require_generated_evidence=True)
        self.assertIn(unknown, data["nodes"])
        self.assertIn({"kind": "blocked_unproven_manual_concept", "node_id": "unknown"}, changes)
        report = audit_single_canvas(index, self.canvas.relative_to(self.mm).as_posix())
        issue = next(i for i in report["issues"] if i["code"] == "standalone_concept_card_forbidden")
        self.assertEqual({i["node_id"] for i in issue["items"]}, {"unknown"})

    def test_preservation_uses_actual_link_identity_and_keeps_opaque_legacy_metadata(self):
        node, manifest = self.manual_reference_fixture()
        node["mathmap_atom_id"] = "historical-wrong-metadata"
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))
        manifest["manual_reference_nodes"][0]["node_sha256"] = canonical_node_sha256(node)
        index = VaultIndex(self.root)
        validate_active_lesson_manifest(index, "人教A", manifest)
        data, _ = _attach_concepts_to_data(index, self.canvas, self.data, require_generated_evidence=True)
        self.assertIn(node, data["nodes"])
        wrong = self.mm / "概念或公式/错容器知识点.md"
        wrong.write_text('---\nid: "K22222222222222"\nkind: "knowledge"\n---\n知识讲解。\n')
        node["text"] = "[[Mathmap/概念或公式/错容器知识点]]"
        self.canvas.write_text(json.dumps(self.data, ensure_ascii=False))
        manifest["manual_reference_nodes"][0]["node_sha256"] = canonical_node_sha256(node)
        with self.assertRaises(ValueError):
            validate_active_lesson_manifest(VaultIndex(self.root), "人教A", manifest)

    def test_rebased_v5_chapter_builder_preserves_existing_full_node_edges_and_unknown_root(self):
        canvas = self.mm / "canvas/二层/人教A/canvas-第二章.canvas"
        canvas.parent.mkdir(parents=True, exist_ok=True)
        original = {"nodes": [copy.deepcopy(self.kp)], "edges": [], "mathmap": {"level": "二层"},
            "teacher_metadata": {"unknown": ["keep", 1]}}
        canvas.write_text(json.dumps(original, ensure_ascii=False))
        data, changes = build_chapter_canvas_update(VaultIndex(self.root), title="第二章",
            section_entries=[], extension_entries=[], canvas_abs=canvas)
        self.assertIn(original["nodes"][0], data["nodes"])
        self.assertEqual(data["edges"], original["edges"])
        self.assertEqual(data["teacher_metadata"], original["teacher_metadata"])

    def test_excerpt_maps_to_same_kid_and_is_never_a_new_lesson_canvas(self):
        view = self.lesson.parent / "教学片段.md"
        view.write_text('---\norganizer_role: "source-exposition-view"\nsource_id: "rja-1"\nknowledge_id: "K11111111111111"\n---\n原书教学片段。\n')
        self.lesson.write_text(self.lesson.read_text().replace("![](../../../../知识点/平行判定.md)", "![](教学片段.md)"))
        legacy = self.lesson.parent / "旧完整课时.md"
        legacy.write_text(self.lesson.read_text())
        m = self.manifest()
        m["exposition_views"] = [{"path": view.relative_to(self.root).as_posix(), "sha256": sha(view), "knowledge_id": "K11111111111111"}]
        result = build_full_scope_canvases(self.root, "人教A", preserve_manual_layout=True,
            active_lesson_manifest=m, apply=True, backup_dir=self.root / "backup")
        self.assertEqual(result["active_lesson_count"], 1)
        self.assertEqual(result["exposition_view_count"], 1)
        paths = [p.name for p in (self.mm / "canvas/四层/人教A").glob("*.canvas")]
        self.assertEqual(paths, ["canvas-平行判定.canvas"])
        parsed = _parse_lesson_structure(VaultIndex(self.root), self.lesson)
        self.assertEqual([r["knowledge"] for r in parsed["rows"] if r["knowledge"]], ["知识点/平行判定.md"])
        self.assertNotIn("canvas:", view.read_text())
        self.assertNotIn("canvas-旧完整课时", json.dumps(result, ensure_ascii=False))

    def test_unresolvable_exposition_identity_is_rejected(self):
        view = self.lesson.parent / "教学片段.md"
        view.write_text('---\norganizer_role: "source-exposition-view"\nsource_id: "rja-1"\nknowledge_id: "K-missing"\n---\n片段。\n')
        self.lesson.write_text(self.lesson.read_text().replace("![](../../../../知识点/平行判定.md)", "![](教学片段.md)"))
        with self.assertRaises(ValueError):
            _parse_lesson_structure(VaultIndex(self.root), self.lesson)

    def test_chunk_package_exposition_view_resolves_via_knowledge_local_id(self):
        from canvas_audit import _lesson_has_leading_problem
        (self.mm / "知识点/平行判定.md").write_text('---\nlocal_id: "LK_parallel"\n---\n正文。\n', encoding="utf-8")
        view = self.lesson.parent / "讲解片段" / "讲解-平行判定-01.md"
        view.parent.mkdir(parents=True, exist_ok=True)
        view.write_text(
            '---\nlocal_id: "LX_parallel_1"\norganizer_role: "source-exposition-view"\n'
            'source_id: "rja-1"\nknowledge_local_id: "LK_parallel"\n'
            'knowledge_local_ids: ["LK_parallel"]\n---\n原书教学片段。\n',
            encoding="utf-8",
        )
        post_prob = self.mm / "问题袋/思考-平行判定后置问题.md"
        post_prob.parent.mkdir(parents=True, exist_ok=True)
        post_prob.write_text('---\nlocal_id: "LP_post"\n---\n思考题。\n', encoding="utf-8")
        self.lesson.write_text(
            '---\nlocal_id: "lesson-1"\norganizer_role: "lesson-unit"\nsource_id: "rja-1"\n---\n'
            '![](讲解片段/讲解-平行判定-01.md)\n![](../../../../问题袋/思考-平行判定后置问题.md)\n',
            encoding="utf-8",
        )
        idx = VaultIndex(self.root)
        parsed = _parse_lesson_structure(idx, self.lesson)
        self.assertEqual([r["knowledge"] for r in parsed["rows"] if r["knowledge"]], ["知识点/平行判定.md"])
        self.assertFalse(_lesson_has_leading_problem(idx, self.lesson.relative_to(self.mm).as_posix()))

    def test_source_manifest_never_accepts_an_exposition_as_active_lesson(self):
        self.lesson.write_text(self.lesson.read_text().replace('organizer_role: "lesson-unit"', 'organizer_role: "source-exposition-view"'))
        with self.assertRaises(ValueError):
            validate_active_lesson_manifest(VaultIndex(self.root), "人教A", self.manifest())

    def test_malformed_backslash_label_does_not_stall_global_backlink_scan(self):
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        code = "import sys;sys.path.insert(0," + repr(str(scripts)) + ");from canvas_core import extract_body_links;assert extract_body_links('[' + chr(92)*80 + ' no closing label') == []"
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=2)
        self.assertEqual(result.returncode, 0, result.stderr)


class PrimaryExtensionAndExerciseAuditTests(unittest.TestCase):
    def test_primary_extension_tokens_and_lianyilian_exercise_pass_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mm = root / "Mathmap"
            for rel, content in [
                ("知识点/知识点-乘法分配律.md", "---\nknowledge_id: K1\n---\n内容。\n"),
                ("概念或公式/重点/重点-乘法分配律.md", "---\nknowledge_id: K1\n---\n$(a+b)c=ac+bc$\n"),
                ("问题袋/情景引入-贴瓷砖.md", "---\n---\n问题。\n"),
                ("题型/按章节分类/北师大-小学四年级上册/第五单元/练一练（乘法分配律）.md", "---\n---\n1. 题。\n"),
                ("知识串联/北师大-小学四年级上册/第五单元/乘法分配律（学习单元）.md",
                 "---\ncanvas:\n  - \"[[canvas/四层/北师大-小学四年级上册/canvas-乘法分配律.canvas|canvas-乘法分配律]]\"\n相关练习组织（范围关联）:\n  - \"[[题型/按章节分类/北师大-小学四年级上册/第五单元/练一练（乘法分配律）.md|练一练（乘法分配律）]]\"\n---\n![](../../../问题袋/情景引入-贴瓷砖.md)\n![](../../../知识点/知识点-乘法分配律.md)\n"),
                ("知识串联/北师大-小学四年级上册/第五单元/整理与复习（第五单元）（学习单元）.md", "---\n---\n复习。\n"),
                ("知识串联/北师大-小学四年级上册/第五单元/你知道吗（格子乘法）（学习单元）.md", "---\n---\n拓展。\n"),
                ("知识串联/北师大-小学四年级上册/数学好玩/数学好玩 数图形的学问（学习单元）.md", "---\n---\n好玩。\n"),
                ("知识串联/北师大-小学四年级上册/综合实践/综合实践 编码（学习单元）.md", "---\n---\n实践。\n"),
                ("知识串联/北师大-小学四年级上册/总复习/总复习·数与代数（学习单元）.md", "---\n---\n总复习。\n"),
            ]:
                p = mm / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")

            # L4 canvas
            l4 = mm / "canvas/四层/北师大-小学四年级上册/canvas-乘法分配律.canvas"
            l4.parent.mkdir(parents=True, exist_ok=True)
            l4.write_text(json.dumps({
                "nodes": [
                    {"id": "n1", "type": "text", "text": "[[知识点/知识点-乘法分配律|知识点-乘法分配律]]\n![[概念或公式/重点/重点-乘法分配律|重点-乘法分配律]]", "x": 0, "y": 0, "width": 300, "height": 180},
                    {"id": "n2", "type": "text", "text": "![](../../../问题袋/情景引入-贴瓷砖.md)", "x": -380, "y": 0, "width": 300, "height": 120},
                ],
                "edges": [{"id": "e1", "fromNode": "n2", "fromSide": "right", "toNode": "n1", "toSide": "left"}],
                "mathmap": {"contract": "knowledge-canvas/v1", "level": "四层"},
            }, ensure_ascii=False), encoding="utf-8")

            # L3 canvas with 练一练
            l3 = mm / "canvas/三层/北师大-小学四年级上册/canvas-乘法分配律.canvas"
            l3.parent.mkdir(parents=True, exist_ok=True)
            l3.write_text(json.dumps({
                "nodes": [
                    {"id": "t1", "type": "text", "text": "# 乘法分配律\n[课时详图](../../四层/北师大-小学四年级上册/canvas-乘法分配律.canvas)", "x": 0, "y": -240, "width": 400, "height": 100},
                    {"id": "ex1", "type": "text", "text": "[[题型/按章节分类/北师大-小学四年级上册/第五单元/练一练（乘法分配律）|练一练（乘法分配律）]]", "x": 450, "y": -240, "width": 300, "height": 60},
                    {"id": "p1", "type": "text", "text": "![](../../../问题袋/情景引入-贴瓷砖.md)", "x": -380, "y": 0, "width": 300, "height": 120},
                    {"id": "k1", "type": "text", "text": "[[知识点/知识点-乘法分配律|知识点-乘法分配律]]\n![[概念或公式/重点/重点-乘法分配律|重点-乘法分配律]]", "x": 0, "y": 0, "width": 300, "height": 180},
                ],
                "edges": [{"id": "e1", "fromNode": "p1", "fromSide": "right", "toNode": "k1", "toSide": "left"}],
                "mathmap": {"contract": "knowledge-canvas/v1", "level": "三层"},
            }, ensure_ascii=False), encoding="utf-8")

            # L2 canvas linking to extension units
            l2 = mm / "canvas/二层/北师大-小学四年级上册/canvas-第五单元.canvas"
            l2.parent.mkdir(parents=True, exist_ok=True)
            l2.write_text(json.dumps({
                "nodes": [
                    {"id": "k1", "type": "text", "text": "[[知识点/知识点-乘法分配律|知识点-乘法分配律]]", "x": 0, "y": 0, "width": 300, "height": 120},
                    {"id": "ext1", "type": "text", "text": "[[知识串联/北师大-小学四年级上册/第五单元/整理与复习（第五单元）（学习单元）|整理与复习]]", "x": 380, "y": 0, "width": 300, "height": 120},
                ],
                "edges": [],
                "mathmap": {"contract": "knowledge-canvas/v1", "level": "二层"},
            }, ensure_ascii=False), encoding="utf-8")

            result = run_audit(root)
            self.assertEqual(result["issue_summary"], {})
            self.assertEqual(result["lesson_property_findings_count"], 0)

    def test_canvas_updater_builds_l3_and_l4_for_flattened_single_lesson_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mm = root / "Mathmap"
            for rel, content in [
                ("知识点/知识点-两位数乘两位数笔算.md", "---\nknowledge_id: K1\n---\n内容。\n"),
                ("概念或公式/重点/重点-两位数乘两位数笔算.md", "---\nknowledge_id: K1\n---\n笔算方法。\n"),
                ("问题袋/情景引入-队列表演.md", "---\n---\n问题。\n"),
                ("题型/按章节分类/北师大-小学四年级上册/第三单元 整数乘法（二）/练一练（队列表演（二））.md", "---\n---\n1. 题。\n"),
                ("组织层/北师大-小学四年级上册.md", "# 北师大-小学四年级上册\n## 第三单元 整数乘法（二）\n### 队列表演（二）\n- [[知识串联/北师大-小学四年级上册/第三单元 整数乘法（二）/队列表演（二）（学习单元）.md|队列表演（二）（学习单元）]]\n"),
                ("知识串联/北师大-小学四年级上册/第三单元 整数乘法（二）/队列表演（二）（学习单元）.md",
                 "---\norganizer_role: \"lesson-unit\"\nsource_id: \"bsd-primary-4a\"\nknowledge_id: \"K1\"\nknowledge_ids: [\"K1\"]\n所属组织:\n  - \"[[组织层/北师大-小学四年级上册.md#队列表演（二）]]\"\n相关练习组织（范围关联）:\n  - \"[[题型/按章节分类/北师大-小学四年级上册/第三单元 整数乘法（二）/练一练（队列表演（二））.md|练一练（队列表演（二））]]\"\n---\n![](../../../问题袋/情景引入-队列表演.md)\n![](../../../知识点/知识点-两位数乘两位数笔算.md)\n"),
            ]:
                p = mm / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")

            res = build_full_scope_canvases(root, "北师大-小学四年级上册", apply=True, backup_dir=root / "backup")
            self.assertEqual(res["validation_errors"], [])
            self.assertTrue((mm / "canvas/三层/北师大-小学四年级上册/canvas-队列表演（二）.canvas").is_file())
            self.assertTrue((mm / "canvas/四层/北师大-小学四年级上册/canvas-队列表演（二）（学习单元）.canvas").is_file())
            audit = run_audit(root)
            self.assertEqual(audit["issue_summary"], {})
            self.assertEqual(audit["lesson_property_findings_count"], 0)


if __name__ == "__main__":
    unittest.main()
