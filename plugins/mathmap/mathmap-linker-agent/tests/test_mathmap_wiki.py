import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/mathmap-wiki/scripts/mathmap_wiki.py'
spec = importlib.util.spec_from_file_location('mathmap_wiki', SCRIPT)
wiki = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wiki)


class WikiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)/'Mathmap'; self.root.mkdir()
        self.out = Path(self.temp.name)/'Mathmap-Wiki'
        for name in wiki.FOLDERS: (self.root/name).mkdir()
        self.note('知识点/甲.md', 'K1', '函数', '定义在集合 A 上的函数。', 'book-a')
        self.note('知识点/乙.md', 'K2', '映射', '定义在集合 A 上的映射，强调对应法则。', 'book-b')

    def tearDown(self): self.temp.cleanup()

    def note(self, path, identifier, title, text, source='book-a', **extra):
        p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True)
        props={'id':identifier,'title':title,'source_id':source,'source':source,**extra}
        p.write_text('---\n'+'\n'.join(k+': '+json.dumps(v,ensure_ascii=False) for k,v in props.items())+'\n---\n\n'+text+'\n')
        return p

    def review(self):
        d=wiki.warehouse(self.root)
        return {'status':'passed','input_digest':d['input_digest'],'identities':[], 'pages':[], 'relations':[], 'pending':[]}

    def evidence(self, *ids):
        d=wiki.warehouse(self.root)
        return [{'atom_id':i,'sha256':d['atoms'][i]['sha256']} for i in ids]

    def test_reviewed_fusion_keeps_complete_source_variants(self):
        review=self.review()
        review['identities']=[{'entity_id':'K1','members':['K1','K2'],'title':'函数与映射','reason':'审核相同定义范围','evidence':self.evidence('K1','K2')}]
        review['pages']=[{'entity_id':'K1','markdown':'# 函数与映射\n\n综合解释，保留范围差异。','reason':'对照两种表述','evidence':self.evidence('K1','K2')}]
        plan=wiki.WikiPlan(self.root,self.out,review);plan.apply()
        graph,pages,_=wiki.published(self.out)
        self.assertEqual(len(graph['nodes']),1)
        self.assertEqual(len(pages['K1']['contributions']),2)
        self.assertEqual(graph['aliases']['K2'],'K1')
        self.assertIn('强调对应法则',pages['K1']['contributions'][1]['markdown'])
        self.assertEqual(graph['nodes'][0]['origin'],'editorial')

    def test_homonyms_do_not_merge_by_title(self):
        self.note('知识点/乙.md','K2','函数','另一种定义和不同条件','book-b')
        graph,_,_=wiki.compile_graph(wiki.warehouse(self.root))
        self.assertEqual(len(graph['nodes']),2)

    def test_fourth_pair_is_exported_with_typed_atoms_and_organization_changes(self):
        self.note('概念或公式/定义.md', 'C1', '函数定义', '[完整讲解](../知识点/甲.md)', source_node_keys=['c'])
        self.note('公式总结/教材/公式.md', 'O1', '公式总结', '[函数定义](../../概念或公式/定义.md)',
                  node_type='organizer', view='concept_formula', source_children=['c'],
                  source_organizer_key='formula-root')
        data=wiki.warehouse(self.root)
        self.assertEqual(data['atoms']['C1']['kind'],'concept_formula')
        self.assertEqual(data['atoms']['O1']['kind'],'organizer')
        categories={c['path']:c['category'] for c in wiki.changeset(data)['changes']}
        self.assertEqual(categories['概念或公式/定义.md'],'atom')
        self.assertEqual(categories['公式总结/教材/公式.md'],'organization')
        review=self.review()
        review['relations']=[{'from':'K1','to':'C1','type':'prerequisite','origin':'source',
                             'reason':'完整知识到独立定义','evidence':self.evidence('K1','C1')}]
        plan=wiki.WikiPlan(self.root,self.out,review)
        self.assertTrue(any(e['type']=='contains' and e['source']=='O1' and e['target']=='C1' for e in plan.graph['edges']))
        plan.apply()
        graph,pages,_=wiki.published(self.out)
        self.assertIn('C1',pages)
        self.assertTrue(wiki.audit_graph(graph,pages)['passed'])
        self.assertEqual(wiki.WikiPlan(self.root,self.out,review).report()['changes'],[])

    def test_neutral_concept_recovers_multiple_sources_from_hidden_provenance(self):
        path=self.root/'概念或公式/定义.md'
        path.write_text('---\nid: "C1"\nkind: "concept_formula"\ntitle: "定义"\n---\n\n# 定义\n\n## 教材A\n\n第一种说法。\n\n## 教材B\n\n第二种说法。\n')
        record_dir=self.root/'.mathmap-linker/sources';record_dir.mkdir(parents=True)
        for source in ('book-a','book-b'):
            record={'source_id':source,'source':source,'units':{'c':{'id':'C1','kind':'concept_formula',
                'destination':'Mathmap/概念或公式/定义.md','pieces':[{'node_key':'c'}]}}}
            (record_dir/f'{source}.json').write_text(json.dumps(record))
        data=wiki.warehouse(self.root)
        atom=data['atoms']['C1']
        self.assertEqual(atom['source_ids'],['book-a','book-b'])
        self.assertNotIn('source_id',atom['properties'])
        self.assertNotIn('user-notes',data['sources'])
        self.assertEqual(atom['source_node_keys']['book-a'],['c'])

    def test_changed_question_condition_blocks_merge(self):
        self.note('习题/甲.md','Q1','题目','求 x+1=2 的解')
        self.note('习题/乙.md','Q2','题目','求 x+1=3 的解','book-b')
        review=self.review();review['identities']=[{'entity_id':'Q1','members':['Q1','Q2'],'reason':'错误合并','evidence':self.evidence('Q1','Q2')}]
        with self.assertRaisesRegex(ValueError,'习题不能合并'): wiki.WikiPlan(self.root,self.out,review)

    def test_cannot_silently_absorb_unreviewed_target(self):
        review=self.review();review['identities']=[{'entity_id':'K1','members':['K2'],'reason':'不完整','evidence':self.evidence('K2')}]
        with self.assertRaisesRegex(ValueError,'本身'): wiki.WikiPlan(self.root,self.out,review)

    def test_semantic_cycles_block_but_references_may_cycle(self):
        review=self.review();review['relations']=[{'from':a,'to':b,'type':'prerequisite','origin':'editorial','reason':'测试','evidence':self.evidence(a,b)} for a,b in [('K1','K2'),('K2','K1')]]
        with self.assertRaisesRegex(ValueError,'cycle'): wiki.WikiPlan(self.root,self.out,review)
        for r in review['relations']:r['type']='references'
        self.assertTrue(wiki.WikiPlan(self.root,self.out,review).audit['passed'])

    def test_stale_evidence_and_review_block(self):
        review=self.review();review['pages']=[{'entity_id':'K1','markdown':'综合','reason':'理由','evidence':self.evidence('K1')}]
        (self.root/'知识点/甲.md').write_text((self.root/'知识点/甲.md').read_text()+'变更')
        with self.assertRaisesRegex(ValueError,'过期'): wiki.WikiPlan(self.root,self.out,review)

    def test_idempotence_is_zero_changes_and_same_version(self):
        plan=wiki.WikiPlan(self.root,self.out);plan.apply()
        again=wiki.WikiPlan(self.root,self.out)
        self.assertEqual(again.version,plan.version)
        self.assertEqual(again.report()['changes'],[])

    def test_plan_source_race_blocks_all_outputs(self):
        plan=wiki.WikiPlan(self.root,self.out)
        self.note('知识点/丙.md','K3','新知识','新定义')
        with self.assertRaisesRegex(ValueError,'规划后资料变化'):plan.apply()
        self.assertFalse((self.out/'current.json').exists())

    def test_manual_generated_page_is_preserved_and_conflicts(self):
        plan=wiki.WikiPlan(self.root,self.out);plan.apply()
        page=self.out/f'versions/{plan.version}/wiki/{wiki.sid("K1")}.md'
        page.write_text(page.read_text()+'我的批注')
        self.note('知识点/丙.md','K3','新知识','新定义')
        next_plan=wiki.WikiPlan(self.root,self.out)
        self.assertTrue(next_plan.conflicts)
        with self.assertRaisesRegex(ValueError,'手工修改冲突'):next_plan.apply()
        self.assertIn('我的批注',page.read_text())

    def test_asset_and_link_rewriting_preserves_math_literals(self):
        (self.root/'知识点/attachments').mkdir()
        (self.root/'知识点/attachments/a.png').write_bytes(b'original-image')
        self.note('知识点/甲.md','K1','函数','函数 [映射](乙.md) ![](attachments/a.png)\n\n`[literal](missing.md)`\n\n$[x](y)$')
        plan=wiki.WikiPlan(self.root,self.out);plan.apply()
        g,pages,_=wiki.published(self.out)
        self.assertIn('#node=K2',pages['K1']['markdown'])
        self.assertIn('$[x](y)$',pages['K1']['markdown'])
        self.assertEqual(len(g['assets']),1)
        self.assertTrue(wiki.audit_graph(g,pages)['passed'])

    def test_pending_does_not_activate(self):
        review=self.review();review['pending']=[{'reason':'证据不足'}]
        plan=wiki.WikiPlan(self.root,self.out,review)
        with self.assertRaisesRegex(ValueError,'待审'):plan.apply()
        self.assertFalse((self.out/'current.json').exists())

    def test_incremental_version_keeps_old_and_updates_both_endpoints(self):
        first=wiki.WikiPlan(self.root,self.out);first.apply()
        review=self.review();review['relations']=[{'from':'K1','to':'K2','type':'analogous','origin':'editorial','reason':'对照定义','evidence':self.evidence('K1','K2')}]
        second=wiki.WikiPlan(self.root,self.out,review);second.apply()
        self.assertNotEqual(first.version,second.version)
        self.assertTrue((self.out/f'versions/{first.version}/graph.json').is_file())
        self.assertEqual(second.graph['edges'][0]['source'],'K1')
        self.assertEqual(second.graph['edges'][0]['target'],'K2')

    def test_interrupted_publish_never_activates(self):
        wiki.WikiPlan(self.root,self.out).apply()
        called=[]
        def transport(method,path,**kwargs):
            called.append(path)
            raise ConnectionError('断网')
        with self.assertRaises(ConnectionError):wiki.publish(self.out,transport=transport)
        self.assertFalse(any('/rpc/' in p for p in called))

    def test_publish_verifies_objects_then_activates_once(self):
        wiki.WikiPlan(self.root,self.out).apply();objects={};calls=[]
        def transport(method,path,**kwargs):
            calls.append(path)
            if '/rpc/' in path:return {'changed':True}
            key=path.split('/wiki-base/')[1]
            if method=='POST':objects[key]=kwargs['raw'];return b''
            return objects[key]
        result=wiki.publish(self.out,transport=transport)
        self.assertTrue(result['published'])
        self.assertEqual(sum('/rpc/' in p for p in calls),1)
        self.assertIn('/rpc/',calls[-1])

    def test_parallel_publish_rejects_corrupt_object_without_activation(self):
        wiki.WikiPlan(self.root,self.out).apply();calls=[]
        def transport(method,path,**kwargs):
            calls.append(path)
            if '/rpc/' in path: self.fail('Corrupt staging must never activate')
            return b'corrupted remote bytes' if method=='GET' else b''
        with self.assertRaisesRegex(ValueError,'哈希不一致'):
            wiki.publish(self.out,transport=transport,workers=4)
        self.assertFalse(any('/rpc/' in path for path in calls))

    def test_publish_retries_lost_upload_response_without_overwriting(self):
        from unittest.mock import patch
        from http.client import IncompleteRead
        from urllib.error import HTTPError
        from io import BytesIO
        wiki.WikiPlan(self.root,self.out).apply();objects={};rpc=[];lost=[False]
        def request(req,timeout):
            path=req.full_url.split('https://example.supabase.co')[1]
            if '/rpc/' in path:
                rpc.append(path);return BytesIO(b'{"changed":true}')
            key=path.split('/wiki-base/')[1]
            if req.method=='POST':
                if key in objects:raise HTTPError(req.full_url,400,'Duplicate',{},None)
                objects[key]=req.data
                if not lost[0]:lost[0]=True;raise IncompleteRead(b'',1)
                return BytesIO(b'{}')
            return BytesIO(objects[key])
        with patch.dict('os.environ',{'SUPABASE_URL':'https://example.supabase.co','SUPABASE_SECRET_KEY':'sb_secret_fixture'}),patch.object(wiki,'urlopen',request),patch('time.sleep'):
            result=wiki.publish(self.out,workers=1)
        self.assertTrue(lost[0]);self.assertTrue(result['published']);self.assertEqual(len(rpc),1)

    def test_export_is_version_bound_and_repeatable(self):
        plan=wiki.WikiPlan(self.root,self.out);plan.apply()
        target=Path(self.temp.name)/'web'
        wiki.export_web(self.out,target);wiki.export_web(self.out,target)
        pointer=json.loads((target/'current.json').read_text())
        self.assertIn(plan.version,pointer['graph'])

    def test_canvas_is_knowledge_only_and_keeps_positions(self):
        self.note('习题/甲.md','Q1','题目','具体习题')
        plan=wiki.WikiPlan(self.root,self.out)
        c=wiki.canvas(plan.graph)
        self.assertEqual(len(c['nodes']),2)
        c['nodes'][0]['x']=987
        self.assertEqual(wiki.canvas(plan.graph,c)['nodes'][0]['x'],987)

    def test_editorial_topic_and_prior_synthesis_survive_incremental_review(self):
        review=self.review()
        review['entities']=[{'id':'W-functions','kind':'organizer','title':'函数思想','markdown':'# 函数思想\n\n[函数](#node=K1) 与 [映射](#node=K2) 的对照。','reason':'跨来源专题','evidence':self.evidence('K1','K2')}]
        first=wiki.WikiPlan(self.root,self.out,review);first.apply()
        second_review=self.review()
        second_review['relations']=[{'from':'W-functions','to':'K1','type':'contains','origin':'editorial','reason':'主题包含','evidence':self.evidence('K1')}]
        second=wiki.WikiPlan(self.root,self.out,second_review);second.apply()
        self.assertIn('W-functions',second.pages)
        self.assertEqual(second.pages['W-functions']['origin'],'editorial')
        self.assertEqual(len(second.pages['W-functions']['contributions']),2)

    def test_local_markdown_links_point_to_notes_not_web_fragments(self):
        self.note('知识点/甲.md','K1','函数','请看 [映射](乙.md)。')
        plan=wiki.WikiPlan(self.root,self.out);plan.apply()
        content=(self.out/f'versions/{plan.version}/wiki/{wiki.sid("K1")}.md').read_text()
        self.assertIn(wiki.sid('K2')+'.md',content)
        self.assertNotIn('#node=',content)

    def test_tampered_snapshot_is_detected_by_content_digest(self):
        plan=wiki.WikiPlan(self.root,self.out)
        plan.pages['K1']['markdown']='未经审核的改动'
        self.assertIn('snapshot_digest',wiki.audit_graph(plan.graph,plan.pages)['errors'])

    def test_local_control_record_is_not_published_as_a_broken_resource(self):
        folder=self.root/'.mathmap-linker/sources';folder.mkdir(parents=True)
        (folder/'meta.json').write_text('{}')
        self.note('知识点/甲.md','K1','函数','[审核记录](../.mathmap-linker/sources/meta.json)')
        plan=wiki.WikiPlan(self.root,self.out)
        self.assertIn('#local-source',plan.pages['K1']['markdown'])
        self.assertNotIn('../.mathmap-linker',plan.pages['K1']['markdown'])

    def test_canvas_carries_manual_nodes_and_connections(self):
        plan=wiki.WikiPlan(self.root,self.out);original=wiki.canvas(plan.graph)
        original['nodes'].append({'id':'my-note','type':'text','text':'个人批注','x':20,'y':30,'width':100,'height':100})
        original['edges'].append({'id':'my-edge','fromNode':'my-note','toNode':original['nodes'][0]['id']})
        updated=wiki.canvas(plan.graph,original)
        self.assertTrue(any(n['id']=='my-note' for n in updated['nodes']))
        self.assertTrue(any(e['id']=='my-edge' for e in updated['edges']))

    def test_question_identity_ignores_generated_titles_and_source_navigation(self):
        self.note('题型/A.md','OA','来源 A','教材 A 组织')
        self.note('题型/B.md','OB','来源 B','教材 B 组织','book-b')
        self.note('习题/解析/B.md','AB','解答','x=1。','book-b')
        self.note('习题/甲.md','Q1','教材 A 的习题','# 教材 A 的习题\n\n求 x+1=2 的解。\n\n## 解析\n\n无来源答案。\n\n## 所属组织\n\n[来源 A](../题型/A.md)','book-a',kind='question')
        self.note('习题/乙.md','Q2','教材 B 的例题','# 教材 B 的例题\n\n求 x+1=2 的解。\n\n## 解析\n\n[解答](解析/B.md)\n\n## 所属组织\n\n[来源 B](../题型/B.md)','book-b',kind='question')
        review=self.review();review['identities']=[{'entity_id':'Q1','members':['Q1','Q2'],'reason':'题干完全相同，保留出处差异','evidence':self.evidence('Q1','Q2')}]
        plan=wiki.WikiPlan(self.root,self.out,review)
        self.assertEqual(plan.graph['aliases']['Q2'],'Q1')
        self.assertEqual(len(plan.pages['Q1']['contributions']),2)

    def test_unresolved_note_reference_blocks_graph_compilation(self):
        self.note('知识点/甲.md','K1','函数','[尚不存在的知识](不存在.md)')
        with self.assertRaisesRegex(ValueError,'本地链接缺失'):wiki.WikiPlan(self.root,self.out)


if __name__=='__main__':unittest.main()
