from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from import_book_graph import BookImport, body
from mathmap_registry import sha256_bytes, sha256_text
from source_inventory import inventory_digest
from audit_book_import import audit


class SixFolderImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.vault, self.source = self.root / "vault", self.root / "book"
        self.vault.mkdir()
        self.source.mkdir()
        self.write("原子层/知识点/K.md", "定义：f(x)=x。\n\n![图](../../资源/a.png)")
        self.write("原子层/概念/C.md", "定义：f(x)=x。")
        self.write("原子层/情景引入/P.md", "温度随时间变化，会得到怎样的函数？")
        self.write("原子层/例题/W.md", "求 f(2)。\n\n解：f(2)=2。\n\n![图](../../资源/a.png)")
        self.write("原子层/习题/E.md", "求 f(3)。")
        self.write("原子层/习题/M.md", "")
        self.write("组织层/书/书.md", "旧的混合组织入口")
        self.write("资源/a.png", "asset fixture")
        nodes = [{"key": "root", "title": "书", "layer": "organizer", "filename": "组织层/书/书.md",
                  "children": ["k", "p", "w", "m", "e"], "parent_key": None}]
        for key, category, filename in [("k", "knowledge", "知识点/K.md"), ("c", "concept", "概念/C.md"),
                ("p", "scenario", "情景引入/P.md"), ("w", "worked-example", "例题/W.md"),
                ("e", "exercise", "习题/E.md"), ("m", "exercise", "习题/M.md")]:
            nodes.append({"key": key, "title": key.upper(), "layer": "atom", "category": category,
                "filename": "原子层/" + filename, "parent_key": "root", "source_range": [len(nodes), len(nodes)]})
        self.write("book-graph.json", json.dumps({"nodes": nodes, "derived_indexes": []}))
        self.review = {"status": "passed", "source_id": "book-a", "source_label": "教材 A",
                       "system_name": "教材A", "atom_contract": "legacy/v1", "nodes": {}}
        for n in nodes[1:]:
            filename = n["filename"]
            text = body((self.source / filename).read_text())
            decision = {"sha256": sha256_bytes((self.source / filename).read_bytes()), "reason": "测试审核"}
            if n["key"] == "c":
                decision["alias_to"] = "k"
            elif n["key"] == "m":
                decision["marker"] = "question"
            elif n["key"] == "w":
                cut = text.index("解：")
                decision["pieces"] = [{"start": 0, "end": cut, "group": "q", "kind": "question", "title": "例题"},
                    {"start": cut, "end": len(text), "group": "a", "kind": "answer", "title": "例题解析", "question": "q"}]
            else:
                kind = {"k": "knowledge", "p": "problem", "e": "question"}[n["key"]]
                decision["pieces"] = [{"start": 0, "end": len(text), "group": n["key"], "kind": kind, "title": n["title"]}]
            self.review["nodes"][filename] = decision
        raw_problem = body((self.source / "原子层/情景引入/P.md").read_text())
        self.review["problem_organization"] = {"status":"passed", "origin":"editorial-inference",
            "editorial_authorization":{"kind":"explicit-user-request", "request":"测试场景：用户另行要求为示例问题编写分类。"},
            "system_id":"thinking-test", "system_name":"思想方法体系", "nodes":[
                {"id":"methods", "parent":None, "title":"方法策略归类", "core":"根据变量关系选择研究路径。"},
                {"id":"model", "parent":"methods", "title":"抽象建模", "core":"把变化情境转成函数对应。",
                 "recognize":["存在两个相关的变化量。"], "moves":["明确输入输出与变量关系。"],
                 "limits":["模型依赖范围和假设。"]}],
            "memberships":[{"group":"p", "node":"model", "prompt":"温度怎样随时间变化？",
                "rationale":"确定时间与温度的对应，再选择函数。", "evidence":[{
                    "file":"原子层/情景引入/P.md", "start":0, "end":len(raw_problem),
                    "sha256":sha256_text(raw_problem), "quote":raw_problem}]}]}
        self.seal()

    def tearDown(self):
        self.temp.cleanup()

    def write(self, filename, text):
        path = self.source / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def seal(self):
        files = {p.relative_to(self.source).as_posix(): sha256_bytes(p.read_bytes())
                 for p in self.source.rglob("*") if p.is_file()}
        self.review["inventory_sha256"] = inventory_digest(files)

    def plan(self):
        return BookImport(self.vault, self.source, self.review).finalize()

    def test_extensionless_wiki_note_links_follow_reviewed_alias(self):
        filename = "原子层/知识点/K.md"
        text = (self.source / filename).read_text() + "\n\n参考 [[C]]。"
        self.write(filename, text)
        self.review["nodes"][filename]["sha256"] = sha256_bytes(text.encode())
        self.review["nodes"][filename]["pieces"][0]["end"] = len(body(text))
        self.seal()
        plan = self.plan()
        self.assertFalse(plan.errors)
        rendered = plan.outputs[plan.units["k"]["destination"]].decode()
        self.assertNotIn("[[C]]", rendered)
        self.assertIn("[C](", rendered)

    def test_extensionless_wiki_note_links_reject_ambiguous_basename(self):
        plan = self.plan()
        plan.inputs["other/C.md"] = b"other"
        plan.short_inputs["C.md"].append("other/C.md")
        with self.assertRaisesRegex(ValueError, "无法解析来源链接"):
            plan._resolve("C", "原子层/知识点/K.md")
        self.assertEqual(plan._resolve("../概念/C", "原子层/知识点/K.md")[0],
                         "原子层/概念/C.md")

    def test_reviewed_learning_objective_and_question_figure_projection(self):
        self.review["nodes"]["原子层/知识点/K.md"]["pieces"][0]["learning_objective"] = "理解函数的定义。"
        filename = "原子层/例题/W.md"
        text = body((self.source / filename).read_text())
        self.review["derived_knowledge"] = [{"file": filename, "start": text.index("![图]"),
            "end": len(text), "group": "q", "kind": "question", "title": "例题"}]
        plan = self.plan()
        self.assertFalse(plan.errors)
        knowledge = plan.outputs[plan.units["k"]["destination"]].decode()
        self.assertIn('learning_objective: "理解函数的定义。"', knowledge)
        question = plan.outputs[plan.units["q"]["destination"]].decode()
        self.assertIn("题目补充材料（来源原文）", question)
        self.assertIn("![图](attachments/", question)
        self.assertTrue(any(path.startswith("Mathmap/习题/attachments/") for path in plan.assets))
        self.assertTrue(any(path.startswith("Mathmap/习题/解析/attachments/") for path in plan.assets))

    def test_reviewed_link_resolution_requires_target_hash(self):
        plan = self.plan()
        target = "原子层/概念/C.md"
        plan.inputs["other/C.md"] = b"other"
        plan.short_inputs["C.md"].append("other/C.md")
        plan.review["link_resolutions"] = {"原子层/知识点/K.md": {"C": {
            "target": target, "sha256": sha256_bytes(plan.inputs[target]),
            "reason": "显式定义出处", "evidence": {"defined_in_file": "原子层/知识点/K.md"}}}}
        self.assertEqual(plan._resolve("C", "原子层/知识点/K.md")[0], target)
        plan.review["link_resolutions"]["原子层/知识点/K.md"]["C"]["sha256"] = "stale"
        with self.assertRaisesRegex(ValueError, "链接消歧"):
            plan._resolve("C", "原子层/知识点/K.md")

    def test_alias_does_not_duplicate_excerpt_when_definition_adds_wiki_markup(self):
        filename = "原子层/知识点/K.md"
        text = "定义：[[C|f(x)]]=x。\n\n![图](../../资源/a.png)"
        self.write(filename, text)
        self.review["nodes"][filename]["sha256"] = sha256_bytes(text.encode())
        self.review["nodes"][filename]["pieces"][0]["end"] = len(body(text))
        self.seal()
        plan = self.plan()
        self.assertEqual(len(plan.units["k"]["pieces"]), 1)
        self.assertIn("原子层/概念/C.md", plan.units["k"]["sources"])

    def test_reviewed_organization_order_may_only_reorder_existing_members(self):
        self.review["organization_orders"] = {"root": {"knowledge": {
            "groups": ["k"], "reason": "来源顺序复核", "evidence": {"file": "组织层/书/书.md"}}}}
        plan = self.plan()
        self.assertEqual(plan.view_members[("root", "knowledge")][0][0], plan.units["k"]["destination"])
        self.review["organization_orders"]["root"]["knowledge"]["groups"] = ["q"]
        with self.assertRaisesRegex(ValueError, "不能添加或移除"):
            self.plan()

    def test_fourth_pair_preserves_source_order_assets_backlinks_and_identity(self):
        graph_path = self.source / "book-graph.json"
        graph = json.loads(graph_path.read_text())
        filename = "原子层/概念/C.md"
        self.write(filename, "单个概念的定义。\n\n![图](../../资源/a.png)")
        text = body((self.source / filename).read_text())
        self.review["nodes"][filename] = {
            "sha256": sha256_bytes((self.source / filename).read_bytes()), "reason": "独立概念审核",
            "pieces": [{"start": 0, "end": len(text), "group": "c", "kind": "concept_formula", "title": "单个概念"}]}
        formula_file = "原子层/公式/F.md"
        self.write(formula_file, "$$f(x)=x$$")
        graph["nodes"].append({"key": "f", "title": "公式", "layer": "atom", "category": "formula",
            "filename": formula_file, "parent_key": "root", "source_range": [10, 10]})
        # Explicit source child order takes precedence over atom traversal order.
        graph["nodes"][0]["children"] = ["f", "c"] + graph["nodes"][0]["children"]
        graph_path.write_text(json.dumps(graph))
        text = body((self.source / formula_file).read_text())
        self.review["nodes"][formula_file] = {
            "sha256": sha256_bytes((self.source / formula_file).read_bytes()), "reason": "独立公式审核",
            "pieces": [{"start": 0, "end": len(text), "group": "f", "kind": "concept_formula", "title": "单个公式"}]}
        self.review["relations"] = [
            {"from": "c", "to": "f", "type": "prerequisite", "evidence": "公式使用此概念"},
            {"from": "k", "to": "c", "type": "references", "evidence": "完整讲解引用概念"}]
        summary_file = "组织层/书/书.md"
        self.write(summary_file, "本来源的概念与公式总结。")
        summary_body = body((self.source / summary_file).read_text())
        self.review["formula_organization"] = {"status": "passed", "origin": "source",
            "organizers": ["root"], "source_evidence": [{"file": summary_file,
            "start": 0, "end": len(summary_body), "sha256": sha256_text(summary_body)}]}
        self.seal()
        plan = self.plan()
        self.assertFalse(plan.errors)
        for group in ("c", "f"):
            unit = plan.units[group]
            self.assertTrue(unit["id"].startswith("C"))
            self.assertEqual(Path(unit["destination"]).parent.as_posix(), "Mathmap/概念或公式")
            rendered = plan.outputs[unit["destination"]].decode()
            self.assertIn("## 教材 A", rendered)
            self.assertNotIn("## 所属组织", rendered)
            self.assertNotIn("source:", rendered)
            self.assertNotIn("source_id:", rendered)
            self.assertIn('来源: ["教材 A"]', rendered)
        summary = plan.outputs[plan.views[("root", "concept_formula")]].decode()
        self.assertLess(summary.index("单个公式"), summary.index("单个概念"))
        self.assertNotIn("引用本原子", plan.outputs[plan.units["c"]["destination"]].decode())
        self.assertIn("本来源的概念与公式总结", summary)
        self.assertTrue(any("/概念或公式/attachments/" in p for p in plan.assets))
        ids = {g: plan.units[g]["id"] for g in ("c", "f")}
        plan.apply()
        self.assertTrue(audit(self.vault, "book-a", source=self.source)["passed"])
        again = self.plan()
        self.assertEqual(again.report()["changes"], [])
        self.assertEqual({g: again.units[g]["id"] for g in ids}, ids)

    def independent_concept(self, with_summary=False):
        filename = "原子层/概念/C.md"
        text = body((self.source / filename).read_text())
        self.review["nodes"][filename] = {"sha256": sha256_bytes((self.source / filename).read_bytes()),
            "reason": "独立概念复核", "pieces": [{"start": 0, "end": len(text), "group": "c",
            "kind": "concept_formula", "title": "概念"}]}
        self.review["relations"] = [{"from": "k", "to": "c", "type": "references", "evidence": "定义出处"}]
        if with_summary:
            filename = "组织层/书/书.md"
            self.write(filename, "来源实际提供的概念总结。")
            text = body((self.source / filename).read_text())
            self.review["formula_organization"] = {"status": "passed", "origin": "source",
                "organizers": ["root"], "source_evidence": [{"file": filename, "start": 0,
                "end": len(text), "sha256": sha256_text(text)}]}
        self.seal()

    def test_concept_wording_does_not_imply_a_formula_summary(self):
        self.independent_concept()
        plan = self.plan()
        self.assertNotIn(("root", "concept_formula"), plan.views)
        self.assertFalse(any(p.startswith("Mathmap/公式总结/") for p in plan.outputs))
        rendered = plan.outputs[plan.units["c"]["destination"]].decode()
        self.assertEqual(set(line.partition(":")[0] for line in rendered.split("---", 2)[1].strip().splitlines()),
                         {"id", "kind", "title", "来源"})
        self.assertIn('来源: ["教材 A"]', rendered)
        self.assertIn("## 教材 A", rendered)
        self.assertIn("定义：f(x)=x。", rendered)
        self.assertNotIn("引用本原子", rendered)
        self.assertNotIn("所属组织", rendered)
        plan.apply()
        self.assertTrue(audit(self.vault, "book-a", source=self.source)["passed"])

    def test_formula_summary_requires_source_evidence(self):
        self.independent_concept()
        self.review["formula_organization"] = {"status": "passed", "origin": "source", "organizers": ["root"]}
        with self.assertRaisesRegex(ValueError, "原文证据"):
            self.plan()

    def test_reviewed_formula_withdrawal_backs_up_and_keeps_concept_identity(self):
        self.independent_concept(with_summary=True)
        first = self.plan()
        first.apply()
        concept = first.units["c"]["destination"]
        original = (self.vault / concept).read_bytes()
        state_file = self.vault / "Mathmap/.mathmap-linker/import-registry.json"
        state = json.loads(state_file.read_bytes())
        withdrawn = {p: h for p, h in state["files"].items() if p.startswith("Mathmap/公式总结/")}
        self.review["formula_organization"] = {"status": "not-in-source", "reason": "用户指出原页不是独立总结。"}
        self.review["withdraw_formula_projections"] = {"authorization": "explicit-user-request",
            "request": "撤回本来源误建总结。", "registry_sha256": sha256_bytes(state_file.read_bytes()), "files": withdrawn}
        second = self.plan()
        self.assertEqual(set(second.retirements), set(withdrawn))
        result = second.apply()
        self.assertFalse((self.vault / "Mathmap/公式总结/教材A").exists())
        self.assertEqual((self.vault / concept).read_bytes(), original)
        for path in withdrawn:
            self.assertTrue((Path(result["backup"]) / Path(path).relative_to("Mathmap")).is_file())
        self.assertTrue(audit(self.vault, "book-a", source=self.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])

    def test_formula_withdrawal_refuses_manually_edited_summary(self):
        self.independent_concept(with_summary=True)
        self.plan().apply()
        state_file = self.vault / "Mathmap/.mathmap-linker/import-registry.json"
        state = json.loads(state_file.read_bytes())
        withdrawn = {p: h for p, h in state["files"].items() if p.startswith("Mathmap/公式总结/")}
        page = self.vault / next(iter(withdrawn))
        page.write_text(page.read_text() + "\n用户批注\n")
        self.review["formula_organization"] = {"status": "not-in-source", "reason": "不是独立总结。"}
        self.review["withdraw_formula_projections"] = {"authorization": "explicit-user-request",
            "request": "撤回本来源误建总结。", "registry_sha256": sha256_bytes(state_file.read_bytes()), "files": withdrawn}
        plan = self.plan()
        self.assertTrue(plan.conflicts)
        with self.assertRaisesRegex(RuntimeError, "冲突"):
            plan.apply()
        self.assertIn("用户批注", page.read_text())

    def test_absent_fourth_category_creates_only_empty_content_folders(self):
        plan = self.plan()
        self.assertFalse(any("/概念或公式/" in p or "/公式总结/" in p for p in plan.outputs))
        plan.apply()
        for name in ("概念或公式", "公式总结"):
            folder = self.vault / "Mathmap" / name
            self.assertTrue(folder.is_dir())
            self.assertEqual(list(folder.iterdir()), [])

    def test_successful_import_hands_off_version_bound_wiki_changes(self):
        review_file = self.root / "review.json"
        review_file.write_text(json.dumps(self.review))
        handoff = self.root / "changes.json"
        cli = Path(__file__).resolve().parents[1] / "scripts/import_book_graph.py"
        subprocess.run([sys.executable, "-B", str(cli), str(self.vault), str(self.source),
                        str(review_file), "--apply", "--change-set-out", str(handoff)],
                       check=True, capture_output=True, text=True)
        data = json.loads(handoff.read_text())
        self.assertEqual(data["schema_version"], "import-change-set/v1")
        self.assertIn("book-a", data["source_ids"])
        self.assertTrue(any(c["category"] == "atom" for c in data["changes"]))
        wiki = Path(__file__).resolve().parents[1] / "skills/mathmap-wiki/scripts/mathmap_wiki.py"
        packet = self.root / "wiki-review.json"
        subprocess.run([sys.executable, "-B", str(wiki), "prepare", str(self.vault / "Mathmap"),
                        "--output", str(self.vault / "Mathmap-Wiki"), "--change-set", str(handoff),
                        "--report", str(packet)], check=True, capture_output=True)
        self.assertEqual(json.loads(packet.read_text())["input_digest"], data["after_digest"])

    def test_import_preserves_partition_assets_source_order_and_is_idempotent(self):
        plan = self.plan()
        self.assertEqual(plan.errors, [])
        self.assertEqual(plan.conflicts, [])
        plan.apply()
        question, answer = plan.units["q"], plan.units["a"]
        self.assertEqual(Path(question["destination"]).parent, Path("Mathmap/习题"))
        self.assertEqual(Path(answer["destination"]).parent, Path("Mathmap/习题/解析"))
        self.assertIn("f(2)=2", (self.vault / answer["destination"]).read_text())
        self.assertNotIn("f(2)=2", body((self.vault / question["destination"]).read_text()))
        self.assertTrue(any("/解析/attachments/" in path for path in plan.assets))
        self.assertTrue(any("/知识点/attachments/" in path for path in plan.assets))
        with zipfile.ZipFile(self.vault / "Mathmap/.mathmap-linker/source-archives/book-a.zip") as archive:
            self.assertEqual(archive.read("原子层/例题/W.md"), (self.source / "原子层/例题/W.md").read_bytes())
        for kind in ["knowledge", "question", "problem"]:
            self.assertIn(("root", kind), plan.views)
        self.assertEqual(self.plan().report()["changes"], [])
        self.assertTrue(audit(self.vault, "book-a", source=self.source)["passed"])

    def test_source_stays_in_properties_and_motivating_problem_is_embedded_first(self):
        from urllib.parse import unquote
        plan=self.plan()
        k=plan.units["k"]["destination"]
        text=plan.outputs[k].decode()
        self.assertIn('source: "教材 A"',text.split('---',2)[1])
        for u in plan.units.values():
            self.assertNotIn('> 来源：',body(plan.outputs[u['destination']].decode()))
        content=body(text)
        self.assertLess(content.index('## 情境引入与思考'),content.index('定义：f(x)=x'))
        self.assertEqual(content.count('## 情境引入与思考'),1)
        embed=content.split('## 情境引入与思考',1)[1].strip().splitlines()[0]
        self.assertTrue(embed.startswith('![]('))
        relative=unquote(embed[4:-1])
        self.assertEqual((self.vault/Path(k).parent/relative).resolve(),(self.vault/plan.units['p']['destination']).resolve())
        problem=plan.outputs[plan.units['p']['destination']].decode()
        self.assertNotIn('![](',problem)

    def test_note_embed_cycles_are_rejected(self):
        filename='原子层/情景引入/P.md'
        self.write(filename,'这个变化与函数有什么关系？\n\n![](../知识点/K.md)')
        text=body((self.source/filename).read_text())
        self.review['nodes'][filename]['sha256']=sha256_bytes((self.source/filename).read_bytes())
        self.review['nodes'][filename]['pieces'][0]['end']=len(text)
        self.review['problem_organization']={'status':'not-in-source','reason':'仅导入具体问题。'}
        self.seal()
        plan=self.plan()
        self.assertIn('note_embed_cycle',{e['kind'] for e in plan.errors})
        with self.assertRaises(RuntimeError):plan.apply()

    def test_reviewed_manual_presentation_merge_preserves_edit_and_rejects_later_changes(self):
        plan=self.plan();plan.apply()
        path=plan.units['k']['destination'];file=self.vault/path
        baseline=plan.outputs[path]
        file.write_bytes(baseline+'\n手工批注\n'.encode())
        self.review['presentation_overrides']={path:{'reason':'保留已审核的手工批注。',
            'generated_sha256':sha256_bytes(baseline),'current_sha256':sha256_bytes(file.read_bytes()),
            'registered_sha256':sha256_bytes(baseline),'replacements':[{'old':'# K\n','new':'# K\n\n手工批注\n'}]}}
        merge=self.plan();self.assertEqual(merge.conflicts,[]);merge.apply()
        self.assertIn('手工批注',file.read_text())
        self.assertEqual(self.plan().report()['changes'],[])
        file.write_text(file.read_text()+'\n后来新写的内容')
        self.assertTrue(self.plan().conflicts)

    def test_partition_gap_is_rejected(self):
        part = self.review["nodes"]["原子层/例题/W.md"]["pieces"][1]
        part["start"] += 1
        with self.assertRaisesRegex(ValueError, "遗漏或重叠"):
            self.plan()

    def test_source_change_after_review_is_rejected(self):
        self.write("原子层/习题/E.md", "改动后的题目")
        with self.assertRaisesRegex(ValueError, "快照已变化"):
            self.plan()

    def test_manual_edit_and_planning_race_are_protected(self):
        plan = self.plan()
        plan.apply()
        path = self.vault / plan.units["k"]["destination"]
        path.write_text(path.read_text() + "\n手工批注")
        changed = self.plan()
        self.assertTrue(changed.conflicts)
        with self.assertRaises(RuntimeError):
            changed.apply()
        path2 = self.vault / plan.units["e"]["destination"]
        fresh = self.plan()
        path2.write_text("规划后的新内容")
        fresh.conflicts = []
        with self.assertRaisesRegex(RuntimeError, "规划后目标变化"):
            fresh.apply()
        self.assertEqual(path2.read_text(), "规划后的新内容")

    def test_source_change_after_planning_is_rejected(self):
        plan = self.plan()
        self.write("原子层/习题/E.md", "规划后改变的题目")
        with self.assertRaisesRegex(RuntimeError, "规划后来源变化"):
            plan.apply()
        self.assertFalse((self.vault / "Mathmap/习题").exists())

    def test_added_source_file_after_planning_is_rejected(self):
        plan = self.plan()
        self.write("新增.md", "规划后新增的来源正文")
        with self.assertRaisesRegex(RuntimeError, "新增或移除了文件"):
            plan.apply()

    def test_duplicate_display_titles_are_stable_across_python_processes(self):
        self.review["nodes"]["原子层/习题/E.md"]["pieces"][0]["title"] = "同名题目"
        self.review["nodes"]["原子层/例题/W.md"]["pieces"][0]["title"] = "同名题目"
        review_file = self.root / "review.json"
        review_file.write_text(json.dumps(self.review))
        cli = Path(__file__).resolve().parents[1] / "scripts/import_book_graph.py"
        base = [sys.executable, "-B", str(cli), str(self.vault), str(self.source), str(review_file)]
        subprocess.run(base + ["--apply"], env=dict(os.environ, PYTHONHASHSEED="1"), check=True, capture_output=True)
        for seed in ["2", "42"]:
            result = subprocess.run(base, env=dict(os.environ, PYTHONHASHSEED=seed), check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout)["changes"], [])

    def test_published_audit_detects_tampered_attachment(self):
        plan = self.plan()
        plan.apply()
        path = self.vault / next(iter(plan.assets))
        path.write_bytes(b"changed")
        report = audit(self.vault, "book-a", source=self.source)
        self.assertFalse(report["passed"])
        self.assertIn("asset_hash", {e["kind"] for e in report["errors"]})

    def test_thought_organization_is_distinct_from_chapter_navigation_and_bidirectional(self):
        plan = self.plan()
        context = plan.views[("root", "problem")]
        self.assertIn("/知识串联/教材A/教材问题顺序/", context)
        page = plan.taxonomy.path("model")
        self.assertIn("/问题归类/思想方法体系/方法策略归类/", page)
        self.assertIn("温度怎样随时间变化", plan.outputs[page].decode())
        problem = plan.outputs[plan.units["p"]["destination"]].decode()
        self.assertIn("thought_categories", problem)
        self.assertIn("抽象建模", problem)

    def test_missing_source_assessment_requires_review_without_generating_categories(self):
        del self.review["problem_organization"]
        with self.assertRaisesRegex(ValueError,"审核来源是否实际提供"):
            self.plan()

    def test_partial_source_coverage_does_not_force_new_categories_but_stale_evidence_is_rejected(self):
        self.review["nodes"]["原子层/习题/E.md"]["pieces"][0]["kind"] = "problem"
        plan = self.plan()
        self.assertEqual(plan.errors, [])
        self.assertNotIn("e",plan.taxonomy.by_problem)
        self.review["problem_organization"]["memberships"][0]["evidence"][0]["sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "思想归类证据哈希变化"):
            self.plan()

    def test_absent_source_classification_is_valid_and_creates_no_taxonomy(self):
        self.review["problem_organization"]={"status":"not-in-source","reason":"来源只有具体问题和章节，没有思想分类。"}
        plan=self.plan()
        self.assertEqual(plan.errors,[])
        self.assertEqual(plan.taxonomy.nodes,{})
        self.assertFalse(any(p.startswith("Mathmap/问题归类/") for p in plan.outputs))
        plan.apply()
        self.assertTrue(audit(self.vault,"book-a",source=self.source)["passed"])

    def test_editorial_inference_requires_separate_explicit_request(self):
        del self.review["problem_organization"]["editorial_authorization"]
        with self.assertRaisesRegex(ValueError,"另行明确的用户请求"):
            self.plan()

    def test_withdraw_editorial_pages_preserves_problem_and_backups(self):
        published=self.plan();published.apply()
        problem=self.vault/published.units["p"]["destination"]
        self.review["problem_organization"]={"status":"not-in-source","reason":"用户指出来源没有分类，撤回自行编写内容。"}
        plan=self.plan()
        self.assertEqual(len(plan.retirements),3)
        result=plan.apply()
        self.assertTrue(problem.exists())
        self.assertNotIn("thought_categories",problem.read_text())
        self.assertNotIn("思想、方法与模型归类",problem.read_text())
        for path in result["withdrawals"]:
            self.assertFalse((self.vault/path).exists())
            self.assertTrue((Path(result["backup"])/Path(path).relative_to("Mathmap")).is_file())
        self.assertEqual(self.plan().report()["changes"],[])
        self.assertEqual(self.plan().report()["withdrawals"],[])
        self.assertTrue(audit(self.vault,"book-a",source=self.source)["passed"])

    def install_legacy_problem_projection(self):
        plan = self.plan()
        plan.apply()
        original = plan.views[("root", "problem")]
        legacy = "Mathmap/问题归类/教材A/教材A.md"
        old = self.vault / legacy
        old.parent.mkdir(parents=True, exist_ok=True)
        (self.vault/original).rename(old)
        state_path = self.vault/plan.state_path
        state = json.loads(state_path.read_text())
        for field in ["files", "owners"]:
            state[field][legacy] = state[field].pop(original)
        state_path.write_text(json.dumps(state))
        return old, original

    def test_legacy_chapter_projection_is_backed_up_and_migrated_without_atom_changes(self):
        old, new = self.install_legacy_problem_projection()
        original = old.read_bytes()
        plan = self.plan()
        self.assertEqual(plan.retirements, {old.relative_to(self.vault).as_posix():new})
        result = plan.apply()
        self.assertFalse(old.exists())
        self.assertEqual((Path(result["backup"])/old.relative_to(self.vault/"Mathmap")).read_bytes(), original)
        self.assertTrue((self.vault/new).is_file())
        self.assertEqual(self.plan().report()["changes"], [])
        self.assertTrue(audit(self.vault, "book-a", source=self.source)["passed"])

    def test_legacy_manual_edits_block_migration(self):
        old, new = self.install_legacy_problem_projection()
        old.write_text(old.read_text()+"\n手工组织批注")
        plan = self.plan()
        self.assertTrue(plan.conflicts)
        with self.assertRaises(RuntimeError):
            plan.apply()
        self.assertIn("手工组织批注", old.read_text())
        self.assertFalse((self.vault/new).exists())

    def test_cross_file_formula_continuation_keeps_following_image_resolvable(self):
        w, c = "原子层/例题/W.md", "原子层/概念/C.md"
        self.write(w, "求 f(2)。\n\n解：$$\nx =")
        self.write(c, "2\n$$\n\n![续图](../../资源/a.png)")
        graph = json.loads((self.source / "book-graph.json").read_text())
        next(n for n in graph["nodes"] if n["key"] == "c")["source_range"] = [99, 99]
        self.write("book-graph.json", json.dumps(graph))
        text = body((self.source / w).read_text())
        cut = text.index("解：")
        self.review["nodes"][w].update(sha256=sha256_bytes((self.source / w).read_bytes()), pieces=[
            {"start": 0, "end": cut, "group": "q", "kind": "question", "title": "例题"},
            {"start": cut, "end": len(text), "group": "a", "kind": "answer", "title": "解析", "question": "q"}])
        self.review["nodes"][c] = {"sha256": sha256_bytes((self.source / c).read_bytes()), "reason": "解析跨文件续接", "pieces":[
            {"start": 0, "end": len(body((self.source / c).read_text())), "group": "a", "kind": "answer", "title": "解析", "question": "q"}]}
        self.review["boundary_changes"] = {}
        for filename in (w, c):
            content = body((self.source / filename).read_text())
            self.review["boundary_changes"][filename] = {
                "sha256": sha256_bytes((self.source / filename).read_bytes()), "review_method": "llm", "reason": "用户要求修复跨文件中断的同一解析。",
                "evidence": [{"start": 0, "end": len(content), "sha256": sha256_text(content)}],
            }
        self.seal()
        plan = self.plan()
        self.assertEqual(plan.errors, [])
        rendered = plan.outputs[plan.units["a"]["destination"]].decode()
        self.assertIn("x =\n\n2\n$$", rendered)
        self.assertIn("![续图](attachments/", rendered)

    def test_verified_corrections_preserve_original_archive_and_reject_stale_ranges(self):
        filename = "原子层/知识点/K.md"
        raw = body((self.source / filename).read_text())
        start = raw.index("f(x)=x")
        self.review["corrections"] = [{"file": filename, "start": start, "end": start+6,
            "sha256": sha256_text(raw[start:start+6]), "replacement": "f(x) = x", "reason": "核实排版",
            "evidence": {"source_page": 1}}]
        plan = self.plan()
        self.assertIn("f(x) = x", plan.outputs[plan.units["k"]["destination"]].decode())
        plan.apply()
        with zipfile.ZipFile(self.vault / "Mathmap/.mathmap-linker/source-archives/book-a.zip") as archive:
            self.assertEqual(archive.read(filename), (self.source / filename).read_bytes())
        self.review["corrections"][0]["sha256"] = "stale"
        with self.assertRaisesRegex(ValueError, "呈现修订缺少原文绑定"):
            self.plan()


if __name__ == "__main__":
    unittest.main()
