from __future__ import annotations

import copy
import json
import unittest
from unittest import mock
from pathlib import Path

import test_atom_contract_v2 as fixtures
from import_book_graph import BookImport, body
from subject_profiles import subject_identity
from mathmap_registry import sha256_bytes, sha256_text
from source_inventory import inventory_digest
from audit_book_import import audit
from generate_organization_layer import compile_layer
import refine_knowledge as refine
import knowledge_contributions as contributions


class ExerciseTreeTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.AtomContractTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.old = self.fx.plan()
        self.old.apply()
        self.vault = self.fx.fx.vault
        self.source = self.fx.fx.root / "exercises"
        self.source.mkdir()
        files = {"书.md": "# 题型书\n\n![[方法/方法.md]]",
                 "方法/方法.md": "## 函数代入求值\n\n函数 f(x)=x 的值通过代入自变量求得。\n\n![[例题/Q1.md]]",
                 "方法/例题/Q1.md": "求 f(5)。\n\n![[answers/Q1A1.md]]",
                 "方法/例题/answers/Q1A1.md": "解：f(5)=5。"}
        for f,t in files.items():
            p = self.source / f; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(t)
        nodes = []
        for key, filename, parent, children, role in [
                ("root", "书.md", None, ["root-text", "method"], "book"),
                ("method", "方法/方法.md", "root", ["method-text", "q", "a"], "section")]:
            nodes.append({"key":key,"filename":filename,"layer":"organizer","title":key,"parent_key":parent,
                          "children":children,"role":role,"review_candidate":key=="method",
                          "order_evidence":{"file":filename,"sha256":sha256_bytes(files[filename].encode()),"reason":"来源嵌入顺序。"}})
        for i,(key,f,parent) in enumerate([("root-text","书.md","root"),("method-text","方法/方法.md","method"),
                                          ("q","方法/例题/Q1.md","method"),("a","方法/例题/answers/Q1A1.md","method")]):
            nodes.append({"key":key,"filename":f,"layer":"atom","title":key,"parent_key":parent,"source_range":[i,i]})
        text = body(files["方法/方法.md"])
        start, end = text.index("函数 f"), text.index("![[")
        self.ev = {"file":"方法/方法.md","start":start,"end":end,"sha256":sha256_text(text[start:end])}
        old = self.old.units["k"]
        binding = {"id":old["id"],"destination":old["destination"],
                   "sha256":sha256_bytes((self.vault/old["destination"]).read_bytes()),
                   "reason":"比较了同一恒等函数的对象和条件。","evidence":[self.ev]}
        self.review = {"status":"passed","source_id":"types-a","source_label":"教师题型 A","system_name":"教师题型A",
            "source_format":"exercise-tree","source_structure":{"status":"passed","reason":"来源组织顺序。","graph":{"nodes":nodes}},
            "nodes":{},"knowledge_bindings":{"same":binding},"relations":[],
            "question_type_review":{"method":{"kind":"type","reason":"独立代入求值题型。","evidence":[self.ev]}},
            "question_type_links":[{"organizer":"method","primary":"same","related":[],"reason":"通过函数定义代入求值。",
                                    "evidence":[self.ev],"content_groups":["same"]}],
            "exercise_organization":{}, "problem_organization":{"status":"not-in-source","reason":"没有探究分类。"}}
        for axis in ["chapter","question_type"]:
            self.review["exercise_organization"][axis] = {"status":"passed","reason":"来源题组。","evidence":[self.ev],
                "organizers":["root","method"],"memberships":{"question":["method"]}}
        for f,raw in files.items():
            t=body(raw); parts=[]
            if f=="方法/方法.md":
                parts=[{"start":0,"end":start,"kind":"navigation"},
                       {"start":start,"end":end,"kind":"knowledge","group":"same","title":old["title"]},
                       {"start":end,"end":len(t),"kind":"navigation"}]
            elif f=="方法/例题/Q1.md":
                cut=t.index("![[")
                parts=[{"start":0,"end":cut,"kind":"question","group":"question","title":"例1"},
                       {"start":cut,"end":len(t),"kind":"navigation"}]
            elif f.endswith("Q1A1.md"):
                parts=[{"start":0,"end":len(t),"kind":"answer","group":"answer","title":"解析","question":"question"}]
            else:
                parts=[{"start":0,"end":len(t),"kind":"navigation"}]
            self.review["nodes"][f]={"sha256":sha256_bytes(raw.encode()),"reason":"逐段分离正文与导航。","pieces":parts}
        self.review["inventory_sha256"]=inventory_digest({f:sha256_bytes(t.encode()) for f,t in files.items()})

    def plan(self):
        return BookImport(self.vault,self.source,self.review).finalize()

    def test_shared_identity_folding_old_reimport_and_all_views(self):
        plan=self.plan()
        self.assertFalse(plan.errors,plan.errors)
        self.assertFalse(plan.conflicts,plan.conflicts)
        self.assertFalse([p for p in plan.outputs if "知识串联" in p], [p for p in plan.outputs if "知识串联" in p])
        self.assertEqual(plan.units["same"]["id"],self.old.units["k"]["id"])
        old_path=self.old.units["k"]["destination"]
        text=plan.outputs[old_path].decode()
        self.assertIn("> [!example]- method",text)
        self.assertIn("教师题型 A",text)
        self.assertIn(self.old.outputs[old_path].decode().rstrip(),text)
        plan.apply()
        self.assertTrue(audit(self.vault,"types-a",source=self.source)["passed"])
        self.assertTrue(audit(self.vault,"book-a",source=self.fx.fx.source)["passed"])
        self.assertFalse(self.plan().report()["changes"])
        self.assertFalse(self.fx.plan().report()["changes"])
        nav=compile_layer(self.vault/"Mathmap")
        self.assertIn(Path("组织层/教师题型A.md"),nav)
        self.assertEqual(list((self.vault / "Mathmap").rglob("*.canvas")), [])

    def test_missing_type_binding_blocks_apply(self):
        self.review["question_type_links"]=[]
        with self.assertRaisesRegex(ValueError,"每个确认题型"):
            self.plan()

    def test_physics_exercise_uses_physics_ids_and_produces_no_canvas(self):
        self.review.update(subject_profile=subject_identity("physics"), subject_code="080")
        with self.assertRaisesRegex(ValueError, "学科.*不一致"):
            self.plan()
        (self.vault / ".mathmap-vault.json").write_text('{"subject":"physics"}')
        plan = self.plan()
        self.assertFalse(plan.errors or plan.conflicts, (plan.errors, plan.conflicts))
        self.assertTrue(plan.units["question"]["id"].startswith("Q080"))
        self.assertEqual(plan.units["answer"]["id"], "A" + plan.units["question"]["id"][1:] + "-01")
        plan.apply()
        self.assertFalse(list(self.vault.rglob("*.canvas")))

    def test_question_bearing_type_cannot_be_downgraded_to_navigation(self):
        for node in self.review['source_structure']['graph']['nodes']:
            if node['key'] == 'method':
                node['role'] = 'type'
        self.review['question_type_review']['method']['kind'] = 'navigation'
        self.review['question_type_links'] = []
        with self.assertRaisesRegex(ValueError, '不能以导航跳过知识挂载'):
            self.plan()

    def test_navigation_section_in_exercise_tree_embeds_questions(self):
        self.review['question_type_review']['method']['kind'] = 'navigation'
        self.review['question_type_links'] = []
        plan = self.plan()
        self.assertFalse(plan.errors or plan.conflicts, (plan.errors, plan.conflicts))
        qid = plan.units['question']['id']
        for view_key in (('method', 'question'), ('method', 'question_type')):
            rendered = body(plan.outputs[plan.views[view_key]].decode())
            self.assertIn(f"![](../../../../%E4%B9%A0%E9%A2%98/{qid}.md)", rendered)
            self.assertNotIn(f"- [{plan.units['question']['title']}]", rendered)

    def test_type_topic_migration_withdraws_source_chapters(self):
        first=self.plan(); first.apply()
        self.assertIn('Mathmap/题型/按题型分类/综合训练/来源说明/教师题型A/来源与整理说明.md', first.outputs)
        old_type={p for p in first.outputs if '/题型/按题型分类/' in p and '/来源说明/' not in p}
        old_chapter={p for p in first.outputs if '/题型/按章节分类/' in p}
        self.review['exercise_organization']['chapter']={
            'status':'not-in-source','reason':'原书分组是题型而非教材章节。',
            'organizers':[],'memberships':{}}
        self.review['question_type_projection']={
            'name':'函数','flatten_roles':['volume'],'strip_chapter_numbers':True,
            'collapse_single_file_leaves':True,'reason':'统一数学主题。'}
        self.review['classification_migration']={
            'authorization':'explicit-user-request','request':'撤回来源章节并归入统一题型主题。'}
        migrated=self.plan(); report=migrated.report()
        self.assertFalse(report['errors'] or report['conflicts'],report)
        self.assertTrue(old_type | old_chapter <= set(migrated.retirements))
        self.assertIn('Mathmap/题型/按题型分类/函数/函数.md',migrated.outputs)
        self.assertIn('Mathmap/题型/按题型分类/函数/方法.md',migrated.outputs)
        self.assertNotIn('Mathmap/题型/按题型分类/函数/方法/方法.md',migrated.outputs)
        question=migrated.outputs[migrated.units['question']['destination']].decode()
        self.assertIn('chapter_classifications: []',question)
        migrated.apply()
        self.assertTrue(audit(self.vault,'types-a',source=self.source)['passed'])
        self.assertFalse(self.plan().report()['changes'])

    def test_single_file_leaf_with_different_filename_is_flat(self):
        old = self.source/'方法/方法.md'
        new = self.source/'方法/训练.md'
        old.rename(new)
        self.review = json.loads(json.dumps(self.review, ensure_ascii=False).replace('方法/方法.md', '方法/训练.md'))
        self.review['inventory_sha256'] = inventory_digest({
            p.relative_to(self.source).as_posix(): sha256_bytes(p.read_bytes())
            for p in self.source.rglob('*') if p.is_file()})
        self.review['question_type_projection'] = {
            'name':'函数','flatten_roles':[],'collapse_single_file_leaves':True,
            'reason':'单文件叶子不保留空目录。'}
        plan=self.plan()
        self.assertFalse(plan.errors or plan.conflicts)
        self.assertIn('Mathmap/题型/按题型分类/函数/训练.md',plan.outputs)
        self.assertNotIn('Mathmap/题型/按题型分类/函数/方法/训练.md',plan.outputs)
        plan.apply()
        self.assertTrue(audit(self.vault,'types-a',source=self.source)['passed'])

    def test_new_question_with_existing_stem_is_blocked(self):
        first = self.plan(); first.apply()
        second = self.plan()
        old = second.units['question']['destination']
        new = 'Mathmap/习题/Q070999999999.md'
        second.units['question']['destination'] = new
        second.outputs[new] = second.outputs[old]
        second.errors = []
        second._audit_new_question_identities()
        self.assertTrue(any(error['kind'] == 'duplicate_question_stem' and
                            error['path'] == new for error in second.errors))

    def test_shared_base_link_projection_keeps_original_review_bytes(self):
        self.plan().apply()
        path=self.old.units['k']['destination']
        data=contributions.load(self.vault,'Mathmap')
        page=data['pages'][path]
        original=page['base']
        start=original.index('函数')
        page['base_patches']=[{'start':start,'end':start+2,
            'sha256':sha256_text(original[start:start+2]),
            'replacement':'映射','reason':'审阅过的展示路径修补。'}]
        rendered=contributions.render(page)
        page['rendered_sha256']=sha256_bytes(rendered)
        (self.vault/path).write_bytes(rendered)
        statepath=self.vault/'Mathmap/.mathmap-linker/import-registry.json'
        state=json.loads(statepath.read_text());state['files'][path]=sha256_bytes(rendered)
        contribpath=self.vault/'Mathmap/.mathmap-linker/knowledge-contributions.json'
        contribpath.write_text(json.dumps(data,ensure_ascii=False))
        state['files']['Mathmap/.mathmap-linker/knowledge-contributions.json']=sha256_bytes(contribpath.read_bytes())
        statepath.write_text(json.dumps(state,ensure_ascii=False))
        self.assertEqual(contributions.verified_base(self.vault,'Mathmap',path,rendered),original.encode())
        self.assertFalse(self.fx.plan().report()['changes'])
        with self.assertRaisesRegex(ValueError,'范围无效|原文哈希'):
            page['base_patches'][0]['sha256']='0'*64
            contributions.render(page)

    def use_new_method(self):
        binding=self.review['knowledge_bindings'].pop('same')
        self.review['external_knowledge']={'base':binding}
        for part in self.review['nodes']['方法/方法.md']['pieces']:
            if part['kind']=='knowledge':part['title']='函数的代入求值'
        self.review['relations']=[{'from':'same','to':'base','type':'references','evidence':[self.ev]}]
        self.review['question_type_links'][0]['related']=['base']

    def test_new_method_uses_existing_foundation_without_per_question_inference(self):
        self.use_new_method()
        plan=self.plan()
        self.assertNotEqual(plan.units['same']['id'],plan.units['base']['id'])
        question=plan.outputs[plan.units['question']['destination']].decode()
        self.assertIn('knowledge_points: []',question)
        plan.apply()
        checked=audit(self.vault,'types-a',source=self.source)
        self.assertTrue(checked['passed'],checked['errors'])
        self.assertFalse(self.plan().report()['changes'])
        self.assertFalse(self.fx.plan().report()['changes'])

    def test_new_method_cannot_form_an_isolated_source_island(self):
        self.use_new_method();self.review['relations']=[]
        with self.assertRaisesRegex(ValueError,'尚未接入现有知识网络'):
            self.plan()

    def test_failed_shared_write_rolls_back_created_atoms_and_registry(self):
        plan=self.plan()
        baseline={p.relative_to(self.vault).as_posix():p.read_bytes() for p in self.vault.rglob('*') if p.is_file() and 'backups' not in p.parts}
        import import_book_graph as importer
        original=importer._atomic_write_bytes
        target=(self.vault/self.old.units['k']['destination']).resolve()
        failed=False
        def fail(path,data):
            nonlocal failed
            if Path(path)==target and not failed:
                failed=True;raise OSError('injected shared write failure')
            return original(path,data)
        with mock.patch.object(importer,'_atomic_write_bytes',side_effect=fail):
            with self.assertRaisesRegex(OSError,'injected'):
                plan.apply()
        after={p.relative_to(self.vault).as_posix():p.read_bytes() for p in self.vault.rglob('*') if p.is_file() and 'backups' not in p.parts}
        self.assertEqual(baseline,after)

    def test_substantive_source_cannot_be_discarded_as_navigation(self):
        self.review["nodes"]["方法/方法.md"]["pieces"]=[{"start":0,"end":len(body((self.source/"方法/方法.md").read_text())),"kind":"navigation"}]
        with self.assertRaisesRegex(ValueError,"实质正文"):
            self.plan()

    def test_inline_answer_heading_is_not_discardable_navigation(self):
        from exercise_source import navigation_only
        self.assertFalse(navigation_only('## 解析 显然选 D。'))

    def test_stale_source_evidence_and_external_target_are_rejected(self):
        self.review["question_type_links"][0]["evidence"]=[dict(self.ev,sha256="0"*64)]
        with self.assertRaisesRegex(ValueError,"范围已过期"):
            self.plan()
        self.review["question_type_links"][0]["evidence"]=[self.ev]
        p=self.vault/self.old.units["k"]["destination"]
        p.write_text(p.read_text()+"\n手工注释\n")
        with self.assertRaisesRegex(ValueError,"手工修改"):
            self.plan()

    def test_post_plan_race_and_tampered_managed_block(self):
        plan=self.plan()
        p=self.vault/self.old.units["k"]["destination"]
        raw=p.read_bytes();p.write_bytes(raw+b"\nmanual\n")
        with self.assertRaisesRegex(RuntimeError,"知识贡献依赖变化|目标变化"):
            plan.apply()
        p.write_bytes(raw)
        self.plan().apply()
        p.write_text(p.read_text().replace("[!example]-", "[!example]+"))
        with self.assertRaisesRegex(ValueError,"手工修改"):
            self.plan()

    def test_original_refinement_snapshot_replays_after_shared_contribution(self):
        baseline=refine.prepare(self.vault,"book-a")
        kid=next(iter(baseline["pages"]))
        review={"version":1,"kind":"knowledge-refinement-review","status":"passed","source_id":"book-a",
                "baseline_sha256":baseline["artifact_sha256"],"operations":[{"action":"keep","old_ids":[kid],
                    "reason":"保留完整函数定义。","learning_objective":"理解函数定义。"}]}
        refined=refine.RefinementPlan(self.vault,baseline,review).result()
        refine.apply(self.vault,refined,self.fx.fx.root/"old-refinement-backup")
        self.review["knowledge_bindings"]["same"]["sha256"]=sha256_bytes((self.vault/self.old.units["k"]["destination"]).read_bytes())
        self.plan().apply()
        checked=audit(self.vault,"book-a",source=self.fx.fx.source)
        self.assertTrue(checked["passed"],checked["errors"])
        self.assertFalse(self.fx.plan().report()["changes"])


if __name__=="__main__":
    unittest.main()
