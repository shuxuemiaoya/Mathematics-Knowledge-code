import hashlib,json,tempfile,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from fuse_master_canvas import fuse_master_canvas,audit_master_canvas,identifier
class TestNestedIncrementalFusion(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.v=Path(self.tmp.name);m=self.v/'Mathmap';(m/'知识点').mkdir(parents=True);(m/'知识串联/测试/章节/节').mkdir(parents=True);(m/'.mathmap-linker').mkdir();self.sp=m/'.mathmap-linker/miaomathmap-fusion-spec.json';self.master=m/'canvas/miaomathmap.canvas';self.add('旧甲',1);self.add('旧乙',2)
  self.spec={'disciplines':[{'id':'math','title':'数学','topics':[{'id':'old','title':'原有主题','explicit_kps':['旧甲','旧乙'],'subtopics':[{'title':'原有子题','explicit_kps':['旧甲','旧乙']}]}]}]};self.save();fuse_master_canvas(self.v,apply=True);self.old=json.loads(self.master.read_text());self.old['nodes'][0]['manual_note']='用户批注';self.master.write_text(json.dumps(self.old,ensure_ascii=False));self.baseline=hashlib.sha256(self.master.read_bytes()).hexdigest();self.add('新甲',3);self.add('新乙',4)
  self.spec['disciplines'][0]['topics'].append({'id':'new','title':'新数学主题','explicit_kps':['新甲','新乙'],'subtopics':[{'title':'新子题','explicit_kps':['新甲','新乙']}]});self.spec['nested_incremental']={'baseline_sha256':self.baseline,'knowledge_points':['知识点/知识点-新甲.md','知识点/知识点-新乙.md'],'discipline_group_ids':{'math':identifier('miaomathmap:v3:disc:math')}};self.save()
 def tearDown(self):self.tmp.cleanup()
 def save(self):self.sp.write_text(json.dumps(self.spec,ensure_ascii=False))
 def add(self,title,n):
  m=self.v/'Mathmap';(m/f'知识点/知识点-{title}.md').write_text(f'---\nid: K{n}\ntitle: {title}\n---\n正文\n');p=m/'知识串联/测试/章节/节/课时.md';p.write_text((p.read_text() if p.exists() else '')+f'![](../../../../知识点/知识点-{title}.md)\n')
 def test_preserves_all_old_objects_and_three_level_nesting(self):
  fuse_master_canvas(self.v,apply=True);new=json.loads(self.master.read_text());byid={n['id']:n for n in new['nodes']};self.assertTrue(all(byid[n['id']]==n for n in self.old['nodes']));edges={e['id']:e for e in new['edges']};self.assertTrue(all(edges[e['id']]==e for e in self.old['edges']))
  cards=[n for n in new['nodes'] if n.get('mathmap_file','').endswith(('新甲.md','新乙.md'))];groups=[n for n in new['nodes'] if n['type']=='group'];self.assertEqual(len(cards),2)
  for c in cards:self.assertEqual(len([g for g in groups if g['x']<=c['x'] and g['y']<=c['y'] and g['x']+g['width']>=c['x']+c['width'] and g['y']+g['height']>=c['y']+c['height']]),3)
  self.assertTrue(audit_master_canvas(self.v)['gate_passed']);self.assertEqual(fuse_master_canvas(self.v)['status'],'no_changes')
 def test_changed_baseline_blocks(self):
  self.master.write_bytes(self.master.read_bytes()+b' ')
  with self.assertRaisesRegex(ValueError,'baseline'):fuse_master_canvas(self.v,apply=True)
 def test_incomplete_or_duplicate_whitelist_blocks(self):
  for points in [['知识点/知识点-新甲.md'],['知识点/知识点-新甲.md']*2]:
   self.spec['nested_incremental']['knowledge_points']=points;self.save()
   with self.assertRaisesRegex(ValueError,'whitelist'):fuse_master_canvas(self.v)
 def test_wrong_discipline_binding_blocks(self):
  self.spec['nested_incremental']['discipline_group_ids']['math']='absent';self.save()
  with self.assertRaisesRegex(ValueError,'parent is missing'):fuse_master_canvas(self.v)
 def test_mixed_existing_and_new_topic_blocks(self):
  self.spec['disciplines'][0]['topics'][0]['explicit_kps'].append('新甲');self.save()
  with self.assertRaisesRegex(ValueError,'separate mathematical topic'):fuse_master_canvas(self.v)
 def test_default_incremental_mode_unchanged(self):
  del self.spec['nested_incremental'];self.save();fuse_master_canvas(self.v,apply=True);new=json.loads(self.master.read_text());self.assertEqual(sum(n['type']=='group' for n in self.old['nodes']),sum(n['type']=='group' for n in new['nodes']))

 def test_semantic_policy_rejects_fabricated_closure_without_writes(self):
  self.spec['nested_incremental']['semantic_edges_only']=True;self.save();before=self.master.read_bytes()
  with self.assertRaisesRegex(ValueError,'Reviewed semantic edges'):fuse_master_canvas(self.v,apply=True)
  self.assertEqual(before,self.master.read_bytes())
 def test_reviewed_edges_connect_new_cards_without_touching_old_edges(self):
  self.spec['nested_incremental']['semantic_edges_only']=True;self.spec['logic_edges']=[{'from_kp':'知识点/知识点-新甲.md','to_kp':'知识点/知识点-新乙.md','label':'推导'}];self.save();fuse_master_canvas(self.v,apply=True);new=json.loads(self.master.read_text());oldnodes={n['id'] for n in self.old['nodes']};oldedges={e['id'] for e in self.old['edges']}
  self.assertTrue(all(e['fromNode'] not in oldnodes or e['toNode'] not in oldnodes for e in new['edges'] if e['id'] not in oldedges));self.assertEqual(fuse_master_canvas(self.v)['status'],'no_changes')
