from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from integrate_sources import build_integration_plan, integration_report
from source_inventory import prepare_source


class MultiSourceIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.vault = self.root / "vault"
        self.vault.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def write(self, root, relative, content):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def source(self, sid, label):
        root = self.root / sid
        self.write(root, "知识点/集合.md", f"{label} 对集合的完整讲解。\n\n![图](../images/图%201.png)\n")
        self.write(root, "知识点/元素.md", f"{label} 对元素的讲解。\n")
        self.write(root, "题型/判断.md", "# 判断集合\n\n![[../习题/Q1|例题]]\n")
        self.write(root, "习题/Q1.md", "判断下列对象是否构成集合。\n\n![[../answers/Q1A1]]\n")
        self.write(root, "answers/Q1A1.md", f"{label} 的解析。\n")
        self.write(root, "情境/引入.md", f"{label} 引出集合的问题。\n")
        self.write(root, "组织层/第一章/第一章.md", "# 第一章\n\n[[../../知识点/集合#定义|集合]]\n\n![题型](../../题型/判断.md)\n")
        self.write(root, "images/图 1.png", "image fixture")
        source = prepare_source(root, sid, label)["sources"][0]
        for node in source["nodes"]:
            if node["kind"] == "unclassified":
                node["kind"] = "material"
            if node["kind"] in {"knowledge", "problem_type"}:
                node["canonical_id"] = node["title"]
        source["review"]["status"] = "passed"
        source["relations"] = [
            {"from": "知识点/元素.md", "to": "知识点/集合.md", "type": "prerequisite", "evidence": "集合的定义使用元素"},
            {"from": "情境/引入.md", "to": "知识点/集合.md", "type": "motivates", "evidence": "原文引入问题"},
            {"from": "知识点/集合.md", "to": "题型/判断.md", "type": "has_type", "evidence": "识别集合的应用题型"},
            {"from": "习题/Q1.md", "to": "知识点/集合.md", "type": "practices", "evidence": "原文练习目标"},
            {"from": "习题/Q1.md", "to": "answers/Q1A1.md", "type": "has_answer", "evidence": "原题解析链接"},
            {"from": "组织层/第一章/第一章.md", "to": "知识点/集合.md", "type": "contains", "evidence": "原文目录"},
        ]
        return source

    def plan(self, sources, **extra):
        return build_integration_plan(self.vault, {"version": 1, "sources": sources, **extra})

    def entity(self, plan, kind, key):
        return self.vault / plan.integration_catalog["entities"][kind + ":" + key]["destination"]

    def test_two_sources_share_entities_and_preserve_all_organizations_and_content(self):
        sources = [self.source("rja", "人教 A"), self.source("rjb", "人教 B")]
        plan = self.plan(sources)
        self.assertEqual(plan.audit_errors, [])
        self.assertFalse((self.vault / "mathmap").exists())
        self.assertTrue(all(v["unaccounted"] == 0 for v in plan.integration_coverage.values()))
        integration_report(plan, apply=True)
        text = self.entity(plan, "knowledge", "集合").read_text()
        for label in ("人教 A", "人教 B"):
            self.assertIn("## 来源：" + label, text)
        for heading in ("先修知识", "引入情境与问题", "后续题型", "后续习题", "所属组织"):
            self.assertIn("## " + heading, text)
        self.assertEqual(len(list((self.vault / "mathmap/知识点").glob("*.md"))), 2)
        self.assertEqual(len(list((self.vault / "mathmap/题型").glob("*.md"))), 1)
        for sid, label in (("rja", "人教 A"), ("rjb", "人教 B")):
            original = self.vault / f"mathmap/来源/{sid}/知识点/集合.md"
            self.assertIn(label + " 对集合的完整讲解", original.read_text())
            self.assertTrue((self.vault / f"mathmap/资源/{sid}/images/图 1.png").is_file())
            org = self.vault / f"mathmap/组织/{sid}/组织层/第一章/第一章.md"
            self.assertIn(self.entity(plan, "knowledge", "集合").relative_to(self.vault).as_posix() + "#定义", org.read_text())
        rerun = self.plan(sources)
        self.assertEqual(rerun.audit_errors, [])
        self.assertEqual(rerun.changes, {})

    def test_incremental_import_keeps_old_source_and_updates_both_endpoints(self):
        first = self.source("rja", "人教 A")
        integration_report(self.plan([first]), apply=True)
        second = self.source("teacher", "李老师")
        edges = [{"from": "rja:习题/Q1.md", "to": "teacher:知识点/集合.md",
                  "type": "practices", "evidence": "老师把教材习题放入自己的知识路径"}]
        plan = self.plan([second], relations=edges)
        self.assertEqual(plan.audit_errors, [])
        integration_report(plan, apply=True)
        self.assertEqual(set(plan.integration_catalog["sources"]), {"rja", "teacher"})
        old_question = self.vault / "mathmap/习题/rja/习题/Q1.md"
        self.assertIn("跨来源审阅", old_question.read_text())
        self.assertIn("李老师", self.entity(plan, "knowledge", "集合").read_text())

    def test_homonymous_knowledge_stays_distinct_when_reviewed_as_distinct(self):
        a, b = self.source("a", "A"), self.source("b", "B")
        for node in b["nodes"]:
            if node["kind"] == "knowledge":
                node["canonical_id"] = "不同含义:" + node["canonical_id"]
        plan = self.plan([a, b])
        self.assertEqual(plan.audit_errors, [])
        self.assertEqual(len(plan.integration_catalog["entities"]), 5)

    def test_pending_and_stale_review_block_all_content_writes(self):
        source = self.source("a", "A")
        source["review"]["status"] = "pending"
        self.write(Path(source["root"]), "知识点/集合.md", "审核后发生变化")
        plan = self.plan([source])
        self.assertEqual({e["kind"] for e in plan.audit_errors}, {"semantic_review_required", "stale_source_inventory"})
        with self.assertRaises(RuntimeError):
            integration_report(plan, apply=True)
        self.assertFalse((self.vault / "mathmap").exists())

    def test_unaccounted_note_and_missing_link_are_reported(self):
        source = self.source("a", "A")
        source["nodes"] = [n for n in source["nodes"] if n["file"] != "情境/引入.md"]
        source["relations"] = [e for e in source["relations"] if e["type"] != "motivates"]
        plan = self.plan([source])
        self.assertEqual(plan.integration_coverage["a"]["unaccounted"], 1)
        self.assertIn("unaccounted_markdown", {e["kind"] for e in plan.audit_errors})
        self.write(Path(source["root"]), "题型/判断.md", "![[不存在的题目]]")
        plan = self.plan([source])
        self.assertIn("unresolved_source_link", {e["kind"] for e in plan.audit_errors})

    def test_prerequisite_cycle_and_unknown_endpoint_are_blocked(self):
        source = self.source("a", "A")
        source["relations"].append({"from": "知识点/集合.md", "to": "知识点/元素.md",
            "type": "prerequisite", "evidence": "错误的环"})
        plan = self.plan([source], relations=[{"from": "missing", "to": "a:知识点/集合.md", "type": "practices", "evidence": "bad"}])
        self.assertEqual({e["kind"] for e in plan.audit_errors}, {"relation_cycle", "unknown_relation_endpoint"})

    def test_formulas_and_code_are_not_rewritten_as_links(self):
        source = self.source("a", "A")
        path = Path(source["root"]) / "知识点/元素.md"
        text = r"区间 $\left[0,1\right](k \in \mathbf{Z})$" + '\n```md\n[[not-a-note]]\n[text](not-a-note.md)\n```\n'
        path.write_text(text)
        fresh = prepare_source(Path(source["root"]), "a", "A")["sources"][0]
        source["files"], source["review"]["input_sha256"] = fresh["files"], fresh["review"]["input_sha256"]
        plan = self.plan([source])
        self.assertEqual(plan.audit_errors, [])
        proposed = plan.changes["mathmap/来源/a/知识点/元素.md"].content.decode()
        self.assertTrue(proposed.startswith(text))

    def test_published_identity_change_requires_migration(self):
        source = self.source("a", "A")
        integration_report(self.plan([source]), apply=True)
        for node in source["nodes"]:
            if node["kind"] == "knowledge":
                node["canonical_id"] += ":changed"
        plan = self.plan([source])
        self.assertIn("identity_change_requires_migration", {e["kind"] for e in plan.audit_errors})
        with self.assertRaises(RuntimeError):
            integration_report(plan, apply=True)

    def test_reference_images_and_markdown_link_titles_are_preserved(self):
        source = self.source("a", "A")
        path = Path(source["root"]) / "知识点/集合.md"
        path.write_text('![图][picture]\n\n[picture]: ../images/图%201.png "图示"\n\n[题目](../习题/Q1.md "练习")\n')
        fresh = prepare_source(Path(source["root"]), "a", "A")["sources"][0]
        source["files"], source["review"]["input_sha256"] = fresh["files"], fresh["review"]["input_sha256"]
        plan = self.plan([source])
        self.assertEqual(plan.audit_errors, [])
        text = plan.changes["mathmap/来源/a/知识点/集合.md"].content.decode()
        self.assertIn('[picture]: mathmap/', text)
        self.assertIn('"图示"', text)
        self.assertIn('Q1.md "练习")', text)

    def test_manual_edit_and_edit_after_planning_are_preserved(self):
        source = self.source("a", "A")
        initial = self.plan([source])
        integration_report(initial, apply=True)
        shared = self.entity(initial, "knowledge", "集合")
        shared.write_text(shared.read_text() + "\n手工批注\n")
        plan = self.plan([self.source("b", "B")])
        self.assertTrue(plan.conflicts)
        with self.assertRaises(RuntimeError):
            integration_report(plan, apply=True)
        self.assertIn("手工批注", shared.read_text())

    def test_apply_rechecks_new_destination_after_planning(self):
        plan = self.plan([self.source("a", "A")])
        destination = self.entity(plan, "knowledge", "集合")
        destination.parent.mkdir(parents=True)
        destination.write_text("规划后新建的手工笔记")
        with self.assertRaises(RuntimeError):
            integration_report(plan, apply=True)
        self.assertEqual(destination.read_text(), "规划后新建的手工笔记")

    def test_native_book_graph_adapter_preserves_concepts_atoms_and_relations(self):
        root = self.root / "native"
        self.write(root, "原子层/知识点/K.md", "集合是确定对象的全体。")
        self.write(root, "原子层/情景引入/S.md", "研究班级学生组成的问题。")
        self.write(root, "组织层/章.md", "![知识点](native/原子层/知识点/K.md)")
        graph = {"nodes": [
            {"key": "k", "title": "集合讲解", "layer": "atom", "category": "knowledge", "filename": "原子层/知识点/K.md"},
            {"key": "s", "title": "引入", "layer": "atom", "category": "scenario", "filename": "原子层/情景引入/S.md"},
            {"key": "o", "title": "第一章", "layer": "organizer", "filename": "组织层/章.md", "children": ["s", "k"]}],
            "concepts": [{"key": "c", "preferred_label": "集合", "definition": "集合定义"}],
            "atom_concept_links": [{"atom_key": "k", "concept_key": "c", "role": "explains"},
                                   {"atom_key": "s", "concept_key": "c", "role": "motivates"}]}
        self.write(root, "book-graph.json", json.dumps(graph, ensure_ascii=False))
        source = prepare_source(root, "native", "原生教材")["sources"][0]
        self.assertEqual(source["review"]["status"], "pending")
        source["review"]["status"] = "passed"
        plan = self.plan([source])
        self.assertEqual(plan.audit_errors, [])
        integration_report(plan, apply=True)
        concept = self.entity(plan, "knowledge", "native:c").read_text()
        self.assertIn("K.md", concept)
        self.assertIn("引入情境与问题", concept)
        self.assertIn("所属组织", concept)


if __name__ == "__main__":
    unittest.main()
