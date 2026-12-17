from __future__ import annotations

import copy
import importlib.util
import json
import re
import unittest
from pathlib import Path
from urllib.parse import unquote

import test_six_folder_import as fixtures
from import_book_graph import BookImport, body
from audit_book_import import audit
from atom_contract import (VERSION, LEGACY, EXERCISE_LEDGER, empty_exercise_ledger,
    reserve_exercise_id, validate_exercise_ledger, source_property)
from mathmap_registry import sha256_bytes
import refine_knowledge as refine
from plan_atom_contract_migration import preview
from generate_organization_layer import compile_layer, note_properties


class AtomContractTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.fx.independent_concept()
        self.fx.review.pop("atom_contract")  # New sources default to v2.
        self.fx.review["nodes"]["原子层/知识点/K.md"]["pieces"][0]["title"] = "函数的定义"
        self.fx.review["nodes"]["原子层/情景引入/P.md"]["pieces"][0]["title"] = "思考-温度与时间的关系"
        self.fx.review["exercise_organization"] = {
            "chapter": {"status": "passed", "reason": "来源的章节题组。", "evidence": {"file": "组织层/书/书.md"},
                "organizers": ["root"], "memberships": {"q": ["root"], "e": ["root"]}},
            "question_type": {"status": "not-in-source", "reason": "本来源没有按题型归类。"}}

    def plan(self):
        return self.fx.plan()

    def test_new_default_is_source_independent_and_content_named(self):
        plan = self.plan()
        self.assertEqual(plan.atom_contract, VERSION)
        for unit in plan.units.values():
            rendered = plan.outputs[unit["destination"]].decode()
            front = rendered.split("---", 2)[1]
            keys = [line.partition(":")[0] for line in front.strip().splitlines()]
            self.assertFalse(any(source_property(k) for k in keys))
            if unit["kind"] == "concept_formula":
                self.assertIn('来源: ["教材 A"]', front)
                self.assertNotIn("教材 A", body(rendered))
                self.assertNotRegex(body(rendered), r"(?m)^#")
            elif unit["kind"] == "knowledge":
                self.assertNotIn("教材 A", body(rendered))
                self.assertNotRegex(body(rendered), r"(?m)^# ")
            elif unit["kind"] in {"question", "problem"}:
                self.assertIn('来源: ["教材 A"]', front)
                self.assertNotIn("教材 A", body(rendered))
                if unit["kind"] == "problem":
                    self.assertNotRegex(body(rendered), r"(?m)^#")
            else:
                self.assertIn("教材 A", body(rendered))
        for group, name in (("k", "函数的定义.md"), ("p", "思考-温度与时间的关系.md"), ("c", "概念.md")):
            self.assertEqual(Path(plan.units[group]["destination"]).name, name)
        self.assertRegex(plan.units["q"]["id"], r"^Q070\d{9}$")
        self.assertRegex(plan.units["a"]["id"], r"^A070\d{9}$")
        self.assertEqual(Path(plan.units["a"]["destination"]).name, plan.units["a"]["id"] + ".md")

    def test_question_stem_is_followed_by_embedded_answers_and_knowledge(self):
        plan = self.plan()
        question = plan.outputs[plan.units["q"]["destination"]].decode()
        visible = body(question)
        self.assertTrue(visible.startswith("求 f(2)。"))
        self.assertNotIn("title:", question)
        self.assertNotRegex(visible, r"(?m)^#")
        self.assertNotIn("所属组织", visible)
        self.assertNotIn("## 相关知识点", visible)
        self.assertNotRegex(visible, r"(?m)^>\s*来源：")
        self.assertIn("![](", visible)
        self.assertIn("解析/" + plan.units["a"]["id"] + ".md", unquote(visible))
        self.assertIn('question_type_classifications: []', question)
        self.assertIn('chapter_classifications: ["book-a:root:question"]', question)
        self.assertIn('相关知识点: ["[[Mathmap/知识点/函数的定义.md]]"]', question)
        self.assertIn('来源: ["教材 A"]', question)

    def test_answer_atom_is_collapsible_with_source_title_and_no_trailing_metadata(self):
        filename = "原子层/例题/W.md"
        custom_answer = (
            "> [!faq]- 答案与解析\n"
            ">\n"
            "> > [!success]- **【答案】** BC\n"
            ">\n"
            "> > [!note]- **【解析】**\n"
            "> > 如图所示建立直角坐标系。\n"
        )
        text = "求 f(2)。\n\n" + custom_answer
        self.fx.write(filename, text)
        cut = body(text).index("> [!faq]- 答案与解析")
        decision = self.fx.review["nodes"][filename]
        decision["sha256"] = sha256_bytes(text.encode())
        decision["pieces"][0]["end"] = cut
        decision["pieces"][1]["start"] = cut
        decision["pieces"][1]["end"] = len(body(text))
        self.fx.seal()
        plan = self.plan()
        answer = plan.outputs[plan.units["a"]["destination"]].decode()
        visible = body(answer)
        self.assertTrue(visible.startswith("> [!faq]- 教材 A\n"))
        self.assertIn("> > [!success]- **【答案】** BC", visible)
        self.assertIn("> > [!note]- **【解析】**", visible)
        self.assertNotIn("答案与解析", visible)
        self.assertNotIn("对应题目：", visible)
        self.assertNotRegex(visible, r"(?m)^>\s*来源：")
        plan.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])

    def test_problem_uses_only_reviewed_introduced_knowledge_in_properties(self):
        self.fx.review["relations"].append({"from": "p", "to": "k", "type": "motivates",
            "evidence": "情境中的变量关系用于引出函数的定义。"})
        plan = self.plan()
        problem = plan.outputs[plan.units["p"]["destination"]].decode()
        expected = f'[[{plan.units["k"]["destination"]}]]'
        self.assertIn('引出知识点: ' + json.dumps([expected], ensure_ascii=False), problem)
        for heading in ("本节相关知识（范围关联）", "所属组织", "引出的知识", "思想、方法与模型归类"):
            self.assertNotIn("## " + heading, body(problem))
        self.assertNotIn("thought_categories:", problem)
        self.assertIn("温度随时间变化，会得到怎样的函数？", body(problem))
        self.assertIn('来源: ["教材 A"]', problem)
        self.assertNotIn("教材 A", body(problem))
        self.assertNotIn("# ", body(problem))
        plan.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])
        org_files = compile_layer(self.fx.vault / "Mathmap")
        self.assertEqual(set(org_files), {Path("组织层/索引.md"), Path("组织层/教材A.md")})
        book_nav = org_files[Path("组织层/教材A.md")].decode()
        self.assertIn("## 全书入口", book_nav)
        self.assertIn("../%E9%A2%98%E5%9E%8B/%E6%8C%89%E7%AB%A0%E8%8A%82%E5%88%86%E7%B1%BB/", book_nav)

    def test_problem_scope_association_does_not_become_introduced_knowledge(self):
        plan = self.plan()
        problem = plan.outputs[plan.units["p"]["destination"]].decode()
        self.assertIn('引出知识点: []', problem)
        self.assertNotIn("## 本节相关知识（范围关联）", body(problem))
        self.assertNotIn("## 所属组织", body(problem))
        plan.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])

    def test_problem_property_audit_rejects_scope_only_link(self):
        plan = self.plan()
        plan.apply()
        destination = plan.units["p"]["destination"]
        path = self.fx.vault / destination
        text = path.read_text().replace('引出知识点: []', '引出知识点: ' +
            json.dumps([f'[[{plan.units["k"]["destination"]}]]'], ensure_ascii=False))
        path.write_text(text)
        registry = self.fx.vault / "Mathmap/.mathmap-linker/import-registry.json"
        state = json.loads(registry.read_bytes())
        state["files"][destination] = sha256_bytes(path.read_bytes())
        registry.write_text(json.dumps(state))
        result = audit(self.fx.vault, "book-a", source=self.fx.source)
        self.assertIn("problem_introduced_knowledge_property", {e["kind"] for e in result["errors"]})

    def test_one_question_has_multiple_independent_answer_ids(self):
        filename = "原子层/例题/W.md"
        text = (self.fx.source / filename).read_text() + "\n\n另解：代入相同的对应关系也得到2。"
        self.fx.write(filename, text)
        cut = body(text).index("另解：")
        decision = self.fx.review["nodes"][filename]
        decision["sha256"] = sha256_bytes(text.encode())
        decision["pieces"][1]["end"] = cut
        decision["pieces"].append({"start": cut, "end": len(body(text)), "group": "a2", "kind": "answer", "title": "第二解", "question": "q"})
        self.fx.seal()
        plan = self.plan()
        self.assertNotEqual(plan.units["a"]["id"], plan.units["a2"]["id"])
        rendered = plan.outputs[plan.units["q"]["destination"]].decode()
        self.assertEqual(body(rendered).count("![]("), 2)
        plan.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])
        org_files = compile_layer(self.fx.vault / "Mathmap")
        self.assertEqual(set(org_files), {Path("组织层/索引.md"), Path("组织层/教材A.md")})
        book_nav = org_files[Path("组织层/教材A.md")].decode()
        self.assertIn("## 全书入口", book_nav)
        self.assertIn("../%E9%A2%98%E5%9E%8B/%E6%8C%89%E7%AB%A0%E8%8A%82%E5%88%86%E7%B1%BB/", book_nav)

    def test_two_classification_axes_are_independent_and_empty_is_explicit(self):
        plan = self.plan()
        self.assertIn("/题型/按章节分类/", plan.views[("root", "question")])
        self.assertNotIn(("root", "question_type"), plan.views)
        plan.apply()
        for dimension in ("按章节分类", "按题型分类"):
            self.assertTrue((self.fx.vault / "Mathmap/题型" / dimension).is_dir())
        self.assertFalse(list((self.fx.vault / "Mathmap/题型/按题型分类").rglob("*.md")))
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])

    def test_type_only_source_keeps_empty_chapter_property(self):
        axes = self.fx.review["exercise_organization"]
        axes["question_type"] = axes["chapter"]
        axes["chapter"] = {"status": "not-in-source", "reason": "来源只有题型分类。"}
        plan = self.plan()
        self.assertNotIn(("root", "question"), plan.views)
        self.assertIn("/题型/按题型分类/", plan.views[("root", "question_type")])
        question = plan.outputs[plan.units["q"]["destination"]].decode()
        self.assertIn("chapter_classifications: []", question)
        self.assertIn('question_type_classifications: ["book-a:root:question_type"]', question)

    def test_both_classifications_can_reference_the_same_question(self):
        self.fx.review["exercise_organization"]["question_type"] = copy.deepcopy(self.fx.review["exercise_organization"]["chapter"])
        plan = self.plan()
        q = plan.units["q"]
        e = plan.units["e"]
        self.assertTrue(q["chapter_classifications"])
        self.assertTrue(q["question_type_classifications"])
        for view in ("question", "question_type"):
            self.assertIn((q["destination"], q["title"]), plan.view_members[("root", view)])
            page_body = body(plan.outputs[plan.views[("root", view)]].decode())
            self.assertIn(f"![](../../../%E4%B9%A0%E9%A2%98/{q['id']}.md)", page_body)
            self.assertIn(f"![](../../../%E4%B9%A0%E9%A2%98/{e['id']}.md)", page_body)
            self.assertNotIn(f"- [{q['title']}]", page_body)

    def test_type_view_keeps_child_links_as_bullets_and_embeds_questions(self):
        filename = "组织层/书/集合题组.md"
        self.fx.write(filename, "来源中的集合题组。")
        graph_path = self.fx.source / "book-graph.json"
        graph = json.loads(graph_path.read_text())
        graph["nodes"][0]["children"].append("leaf")
        graph["nodes"].append({"key": "leaf", "title": "集合题组", "layer": "organizer",
            "filename": filename, "children": [], "parent_key": "root"})
        graph_path.write_text(json.dumps(graph))
        axis = self.fx.review["exercise_organization"]["chapter"]
        axis["organizers"] = ["root", "leaf"]
        axis["memberships"] = {"q": ["leaf"], "e": ["root"]}
        self.fx.seal()
        plan = self.plan()
        root_view = body(plan.outputs[plan.views[("root", "question")]].decode())
        self.assertIn("- [集合题组](", root_view)
        self.assertIn(f"\n\n![](../../../%E4%B9%A0%E9%A2%98/{plan.units['e']['id']}.md)", root_view)
        self.assertNotIn(f"- [{plan.units['e']['title']}]", root_view)
        leaf_view = body(plan.outputs[plan.views[("leaf", "question")]].decode())
        self.assertIn(f"![](../../../%E4%B9%A0%E9%A2%98/{plan.units['q']['id']}.md)", leaf_view)
        plan.outputs[plan.views[("leaf", "question")]] = leaf_view.replace("![](", "- [例题](").encode()
        plan.errors = []
        plan._audit()
        self.assertIn("question_not_embedded_in_type", {err["kind"] for err in plan.errors})

    def test_reviewed_leaf_is_reachable_without_inventing_ancestor_membership(self):
        filename = "组织层/书/集合题组.md"
        self.fx.write(filename, "来源中的集合题组。")
        graph_path = self.fx.source / "book-graph.json"
        graph = json.loads(graph_path.read_text())
        graph["nodes"][0]["children"].append("leaf")
        graph["nodes"].append({"key": "leaf", "title": "集合题组", "layer": "organizer",
            "filename": filename, "children": [], "parent_key": "root"})
        graph_path.write_text(json.dumps(graph))
        axis = self.fx.review["exercise_organization"]["chapter"]
        axis["organizers"] = ["leaf"]
        axis["memberships"] = {"q": ["leaf"], "e": ["leaf"]}
        self.fx.seal()
        plan = self.plan()
        self.assertIn(("root", "question"), plan.views)
        self.assertIn((plan.views[("leaf", "question")], "集合题组"), plan.view_members[("root", "question")])
        self.assertEqual(plan.units["q"]["chapter_classifications"], ["book-a:leaf:question"])

    def test_missing_axis_or_unreviewed_question_membership_is_blocked(self):
        axes = self.fx.review["exercise_organization"]
        del axes["question_type"]
        with self.assertRaisesRegex(ValueError, "分别审核"):
            self.plan()
        axes["question_type"] = {"status": "not-in-source", "reason": "未提供。"}
        del axes["chapter"]["memberships"]["e"]
        with self.assertRaisesRegex(ValueError, "逐题显式"):
            self.plan()

    def test_source_order_and_reviewed_owner_repairs_survive_projection(self):
        filename = "组织层/书/函数讲解.md"
        self.fx.write(filename, "来源中的函数讲解组织。")
        graph_path = self.fx.source / "book-graph.json"
        graph = json.loads(graph_path.read_text())
        graph["nodes"][0]["children"] = ["e", "w", "leaf", "k", "p", "m"]
        graph["nodes"].append({"key": "leaf", "title": "函数讲解", "layer": "organizer",
            "filename": filename, "children": [], "parent_key": "root"})
        graph_path.write_text(json.dumps(graph))
        self.fx.review["nodes"]["原子层/知识点/K.md"]["pieces"][0]["owner"] = "leaf"
        self.fx.seal()
        plan = self.plan()
        self.assertEqual([p for p, _ in plan.view_members[("root", "question")]],
            [plan.units[g]["destination"] for g in ("e", "q")])
        knowledge = (plan.units["k"]["destination"], plan.units["k"]["title"])
        self.assertEqual(plan.view_members[("leaf", "knowledge")], [knowledge])
        self.assertNotIn(knowledge, plan.view_members[("root", "knowledge")])
        plan.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])
        org_files = compile_layer(self.fx.vault / "Mathmap")
        self.assertEqual(set(org_files), {Path("组织层/索引.md"), Path("组织层/教材A.md")})
        book_nav = org_files[Path("组织层/教材A.md")].decode()
        self.assertIn("## 全书入口", book_nav)
        self.assertIn("../%E9%A2%98%E5%9E%8B/%E6%8C%89%E7%AB%A0%E8%8A%82%E5%88%86%E7%B1%BB/", book_nav)

    def test_source_summary_presence_is_reviewed_independently_of_concepts(self):
        absent = self.plan()
        self.assertNotIn(("root", "concept_formula"), absent.views)
        self.fx.independent_concept(with_summary=True)
        present = self.plan()
        self.assertEqual(absent.units["c"]["id"], present.units["c"]["id"])
        summary = present.outputs[present.views[("root", "concept_formula")]].decode()
        self.assertIn("来源实际提供的概念总结", summary)
        present.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])

    def test_source_summary_can_project_exact_block_without_expanding_navigation(self):
        # The source organization links a worked example split into Q/A. A
        # summary projection must not expand that whole teaching navigation.
        self.fx.write("组织层/书/书.md", "[例题](../../原子层/例题/W.md)")
        self.fx.seal()
        filename = "原子层/知识点/K.md"
        excerpt = body((self.fx.source / filename).read_text()).split("\n\n")[0]
        span = {"file": filename, "start": 0, "end": len(excerpt), "sha256": refine.sha(excerpt)}
        self.fx.review["formula_organization"] = {"status": "passed", "origin": "source", "organizers": ["root"],
            "source_evidence": [span], "summary_spans": {"root": [span]}}
        plan = self.plan()
        summary = plan.outputs[plan.views[("root", "concept_formula")]].decode()
        self.assertIn(excerpt, summary)
        self.assertNotIn("[例题]", summary)
        plan.apply()
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])
        org_files = compile_layer(self.fx.vault / "Mathmap")
        self.assertEqual(set(org_files), {Path("组织层/索引.md"), Path("组织层/教材A.md")})
        book_nav = org_files[Path("组织层/教材A.md")].decode()
        self.assertIn("## 全书入口", book_nav)
        self.assertIn("../%E9%A2%98%E5%9E%8B/%E6%8C%89%E7%AB%A0%E8%8A%82%E5%88%86%E7%B1%BB/", book_nav)

    def test_source_summary_projection_rejects_unbound_or_empty_spans(self):
        filename = "原子层/知识点/K.md"
        excerpt = body((self.fx.source / filename).read_text()).split("\n\n")[0]
        span = {"file": filename, "start": 0, "end": len(excerpt), "sha256": refine.sha(excerpt)}
        for spans in ([], [dict(span, sha256="stale")], [dict(span, end=1)], [dict(span, start=[])], [None]):
            with self.subTest(spans=spans):
                self.fx.review["formula_organization"] = {"status": "passed", "origin": "source", "organizers": ["root"],
                    "source_evidence": [span], "summary_spans": {"root": spans}}
                with self.assertRaisesRegex(ValueError, "总结原文投影"):
                    self.plan()

    def test_source_coordinates_are_rejected_without_stripping_math_numbers(self):
        piece = self.fx.review["nodes"]["原子层/情景引入/P.md"]["pieces"][0]
        piece["title"] = "1.1 集合的概念·引例与思考"
        with self.assertRaisesRegex(ValueError, "按内容重新命名"):
            self.plan()
        piece["title"] = "思考-集合的含义"
        self.fx.review["nodes"]["原子层/知识点/K.md"]["pieces"][0]["title"] = "函数 y=1.1^x"
        plan = self.plan()
        self.assertEqual(Path(plan.units["p"]["destination"]).name, "思考-集合的含义.md")
        self.assertIn("1.1^x", plan.units["k"]["title"])

    def test_numbering_plan_does_not_consume_ids_and_detects_ledger_races(self):
        first = self.plan()
        self.assertFalse((self.fx.vault / "Mathmap" / EXERCISE_LEDGER).exists())
        second = self.plan()
        self.assertEqual(first.units["q"]["id"], second.units["q"]["id"])
        first.apply()
        again = self.plan()
        ledger = self.fx.vault / "Mathmap" / EXERCISE_LEDGER
        ledger.write_text("{}")
        with self.assertRaisesRegex(RuntimeError, "规划后目标变化"):
            again.apply()
        with self.assertRaisesRegex(ValueError, "台账"):
            self.plan()

    def test_new_number_cannot_claim_an_unregistered_existing_question(self):
        first = self.plan()
        destination = first.units["q"]["destination"]
        path = self.fx.vault / destination
        path.parent.mkdir(parents=True)
        path.write_bytes(first.outputs[destination])
        with self.assertRaisesRegex(ValueError, "未登记"):
            self.plan()
        self.assertEqual(path.read_bytes(), first.outputs[destination])

    def test_retired_ids_are_not_reused_and_answer_prefix_is_independent(self):
        ledger = empty_exercise_ledger()
        q = reserve_exercise_id(ledger, "question", "q")
        a = reserve_exercise_id(ledger, "answer", "a")
        self.assertEqual(q, "Q070000000001")
        self.assertEqual(a, "A070000000001")
        ledger["assignments"]["answer:a"]["status"] = "retired"
        self.assertEqual(reserve_exercise_id(ledger, "answer", "b"), "A070000000002")
        validate_exercise_ledger(ledger)
        with self.assertRaisesRegex(ValueError, "复活"):
            reserve_exercise_id(ledger, "answer", "a")
        ledger["subjects"]["070"]["next_answer"] = 1
        with self.assertRaisesRegex(ValueError, "回退"):
            validate_exercise_ledger(ledger)

    def test_subject_code_is_three_ascii_digits(self):
        for code in ("70", "０７０", 70):
            self.fx.review["subject_code"] = code
            with self.assertRaisesRegex(ValueError, "学科码"):
                self.plan()

    def test_concept_source_property_audit_checks_registered_content(self):
        plan = self.plan()
        plan.apply()
        destination = plan.units["c"]["destination"]
        path = self.fx.vault / destination
        original = path.read_text()
        source_line = '来源: ["教材 A"]\n'
        self.assertIn(source_line, original)
        registry = self.fx.vault / "Mathmap/.mathmap-linker/import-registry.json"
        for value in (None, "教材 A", [], ["其他教材"], ["教材 A", "教材 A"], ["教材 A", 3], ["教材 A", ""]):
            with self.subTest(value=value):
                replacement = "" if value is None else "来源: " + json.dumps(value, ensure_ascii=False) + "\n"
                path.write_text(original.replace(source_line, replacement, 1))
                state = json.loads(registry.read_bytes())
                state["files"][destination] = sha256_bytes(path.read_bytes())
                registry.write_text(json.dumps(state))
                result = audit(self.fx.vault, "book-a", source=self.fx.source)
                self.assertIn("concept_missing_source_property", {e["kind"] for e in result["errors"]})

    def test_older_concept_record_remains_auditable_without_source_property(self):
        plan = self.plan()
        plan.apply()
        destination = plan.units["c"]["destination"]
        path = self.fx.vault / destination
        path.write_text(path.read_text().replace('来源: ["教材 A"]\n', "", 1))
        record_path = self.fx.vault / "Mathmap/.mathmap-linker/sources/book-a.json"
        record = json.loads(record_path.read_bytes())
        self.assertEqual(record.pop("concept_source_property"), "来源/v1")
        record_path.write_text(json.dumps(record))
        registry = self.fx.vault / "Mathmap/.mathmap-linker/import-registry.json"
        state = json.loads(registry.read_bytes())
        for target in (path, record_path):
            state["files"][target.relative_to(self.fx.vault).as_posix()] = sha256_bytes(target.read_bytes())
        registry.write_text(json.dumps(state))
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])

    def test_audit_rejects_source_property_even_when_file_hash_is_registered(self):
        plan = self.plan()
        plan.apply()
        destination = plan.units["q"]["destination"]
        path = self.fx.vault / destination
        text = path.read_text().replace('kind: "question"', 'kind: "question"\nsource: "单一教材"')
        path.write_text(text)
        registry = self.fx.vault / "Mathmap/.mathmap-linker/import-registry.json"
        state = json.loads(registry.read_bytes())
        state["files"][destination] = sha256_bytes(path.read_bytes())
        registry.write_text(json.dumps(state))
        result = audit(self.fx.vault, "book-a", source=self.fx.source)
        self.assertIn("atom_source_bound_property", {e["kind"] for e in result["errors"]})

    def test_migration_preview_is_hash_bound_and_does_not_consume_ids(self):
        self.fx.review["atom_contract"] = LEGACY
        self.fx.review["nodes"]["原子层/情景引入/P.md"]["pieces"][0]["title"] = "1.1 集合的概念·引例与思考"
        original = self.plan()
        original.apply()
        before = {p.relative_to(self.fx.vault).as_posix(): p.read_bytes() for p in self.fx.vault.rglob("*") if p.is_file()}
        result = preview(self.fx.vault, "book-a")
        self.assertFalse(result["allocations_reserved"])
        self.assertTrue(result["pending"])
        self.assertTrue(any(r["proposed_id"].startswith("Q070") for r in result["changes"]))
        self.assertEqual(before, {p.relative_to(self.fx.vault).as_posix(): p.read_bytes() for p in self.fx.vault.rglob("*") if p.is_file()})
        with self.assertRaisesRegex(ValueError, "绑定当前来源记录"):
            preview(self.fx.vault, "book-a", names_review={"record_sha256": "stale", "names": {"P": {"title": "思考-集合的含义"}}})

    def test_configured_subject_is_preserved_in_import_and_migration_preview(self):
        self.fx.review["subject_code"] = "042"  # Generic configuration, not a book-specific rule.
        plan = self.plan()
        plan.apply()
        before = {p.relative_to(self.fx.vault).as_posix(): p.read_bytes()
                  for p in self.fx.vault.rglob("*") if p.is_file()}
        result = preview(self.fx.vault, "book-a")
        self.assertEqual(result["subject_code"], "042")
        for row in result["changes"]:
            if row["kind"] in {"question", "answer"}:
                self.assertEqual(row["id"], row["proposed_id"])
                self.assertEqual(row["proposed_id"][1:4], "042")
        self.assertEqual(before, {p.relative_to(self.fx.vault).as_posix(): p.read_bytes()
                                 for p in self.fx.vault.rglob("*") if p.is_file()})
        self.assertTrue(audit(self.fx.vault, "book-a", source=self.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])

    def test_legacy_published_source_is_not_silently_renamed_or_renumbered(self):
        self.fx.review["atom_contract"] = LEGACY
        first = self.plan()
        first.apply()
        self.fx.review["atom_contract"] = VERSION
        with self.assertRaisesRegex(ValueError, "单独.*迁移"):
            self.plan()
        self.assertTrue((self.fx.vault / first.units["q"]["destination"]).is_file())

    def test_refinement_keeps_content_filenames_and_neutral_properties(self):
        self.fx.review["relations"].append({"from": "p", "to": "k", "type": "motivates",
            "evidence": "情境引出函数定义。"})
        self.plan().apply()
        problem = next((self.fx.vault / "Mathmap/问题袋").glob("*.md"))
        problem_body = body(problem.read_text())
        baseline = refine.prepare(self.fx.vault, "book-a")
        kid = next(iter(baseline["pages"]))
        review = {"version": 1, "kind": "knowledge-refinement-review", "status": "passed", "source_id": "book-a",
            "baseline_sha256": baseline["artifact_sha256"], "operations": [{"action": "keep", "old_ids": [kid],
            "review_method": "llm", "reason": "保留独立完整的恒等对应定义。", "learning_objective": "理解恒等函数。", "recommended_title": "恒等函数"}]}
        result = refine.RefinementPlan(self.fx.vault, baseline, review).result()
        page = next(w for w in result["writes"] if w["path"].endswith("/恒等函数.md"))
        self.assertNotIn("source_", page["content"].split("---", 2)[1])
        self.assertNotRegex(body(page["content"]), r"(?m)^# ")
        self.assertNotIn("## 教材 A", body(page["content"]))
        refine.apply(self.fx.vault, result, self.fx.root / "refinement-backup")
        self.assertEqual(note_properties(problem)["引出知识点"], ["[[Mathmap/知识点/恒等函数.md]]"])
        self.assertEqual(body(problem.read_text()), problem_body)
        checked = audit(self.fx.vault, "book-a", source=self.fx.source)
        self.assertTrue(checked["passed"], checked["errors"])
        self.assertFalse(self.plan().report()["changes"])

    def test_problem_property_follows_reviewed_knowledge_split(self):
        filename = "原子层/知识点/K.md"
        text = "定义：f(x)=x。\n\n函数图像由点(x,f(x))组成。\n\n![图](../../资源/a.png)"
        self.fx.write(filename, text)
        decision = self.fx.review["nodes"][filename]
        decision["sha256"] = sha256_bytes(text.encode())
        decision["pieces"][0]["end"] = len(body(text))
        self.fx.review["relations"].append({"from": "p", "to": "k", "type": "motivates",
            "evidence": "情境引出对应关系及图像。"})
        self.fx.seal()
        self.plan().apply()
        baseline = refine.prepare(self.fx.vault, "book-a")
        kid, page = next(iter(baseline["pages"].items()))
        content = page["teaching_content"]
        cut = content.index("函数图像由")
        pieces = [{"type": "current", "id": kid, "range": [a, b], "sha256": refine.sha(content[a:b])}
                  for a, b in ((0, cut), (cut, len(content)))]
        review = {"version": 1, "kind": "knowledge-refinement-review", "status": "passed", "source_id": "book-a",
            "baseline_sha256": baseline["artifact_sha256"], "operations": [{"action": "split", "old_ids": [kid],
            "review_method": "llm", "reason": "分别保存完整定义与图像说明。", "learning_objective": "理解函数定义和图像。", "pages": [
                {"id": kid, "title": "函数的定义", "components": [pieces[0]]},
                {"id": "new:function-graph", "title": "函数的图像", "components": [pieces[1]], "source_order": [3, 1]}]}]}
        result = refine.RefinementPlan(self.fx.vault, baseline, review).result()
        refine.apply(self.fx.vault, result, self.fx.root / "split-backup")
        problem = next((self.fx.vault / "Mathmap/问题袋").glob("*.md"))
        self.assertEqual(note_properties(problem)["引出知识点"],
            ["[[Mathmap/知识点/函数的定义.md]]", "[[Mathmap/知识点/函数的图像.md]]"])
        checked = audit(self.fx.vault, "book-a", source=self.fx.source)
        self.assertTrue(checked["passed"], checked["errors"])
        self.assertFalse(self.plan().report()["changes"])

    def test_wiki_recovers_all_neutral_atom_provenance_without_source_properties(self):
        plan = self.plan()
        plan.apply()
        path = Path(__file__).resolve().parents[1] / "skills/mathmap-wiki/scripts/mathmap_wiki.py"
        spec = importlib.util.spec_from_file_location("atom_v2_wiki", path)
        wiki = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wiki)
        data = wiki.warehouse(self.fx.vault / "Mathmap")
        for unit in plan.units.values():
            self.assertEqual(data["atoms"][unit["id"]]["source_ids"], ["book-a"])
        self.assertNotIn("user-notes", data["sources"])


if __name__ == "__main__":
    unittest.main()
