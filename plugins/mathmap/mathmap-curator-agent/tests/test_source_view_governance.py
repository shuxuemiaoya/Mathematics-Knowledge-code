import hashlib,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import curator_core as cc
import schema_audit as sa
import content_audit as ca

def write(p,t):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(t,encoding='utf-8')
def md(props,body):return '---\n'+'\n'.join(k+': '+json.dumps(v,ensure_ascii=False) for k,v in props.items())+'\n---\n\n'+body+'\n'
class SourceViewGovernance(unittest.TestCase):
 def fixture(self,v,view_override=None):
  mm=v/'Mathmap';write(mm/'知识点/知识点-甲.md',md({'id':'Ka','kind':'knowledge','title':'甲','knowledge_number':1,'learning_objective':'理解甲'},'甲的定义。'));write(mm/'知识点/知识点-乙.md',md({'id':'Kb','kind':'knowledge','title':'乙','knowledge_number':2,'learning_objective':'理解乙'},'乙的定义。'))
  props={'id':'LX1','source_id':'book1','organizer_role':'source-exposition-view','knowledge_id':'Kb','knowledge_ids':['Kb']};props.update(view_override or {});write(mm/'知识串联/测试/片段.md',md(props,'乙的原文片段。'))
  props={'id':'L1','source_id':'book1','organizer_role':'lesson-unit','knowledge_id':'Ka','knowledge_ids':['Ka','Kb'],'title':'甲乙'};body='![](../../知识点/知识点-甲.md)\n\n![](片段.md)\n\n![](片段.md)';text=md(props,body);write(mm/'知识串联/测试/课时.md',text);idx=cc.VaultIndex(v);idx.load_atom_ids();return idx,props,body
 def test_embedded_views_preserve_parent_order_and_unique_ids(self):
  with tempfile.TemporaryDirectory() as td:
   idx,props,body=self.fixture(Path(td));self.assertEqual(sa._derive_lesson_knowledge_ids(idx,'知识串联/测试/课时.md',props,body),['Ka','Kb'])
 def test_cross_source_view_blocks_destructive_plan(self):
  with tempfile.TemporaryDirectory() as td:
   v=Path(td);self.fixture(v,{'source_id':'other'});_,anoms,_=sa.plan_property_updates(cc.VaultIndex(v),scopes=['知识串联/测试/课时.md']);self.assertTrue(any(a['type']=='invalid_source_exposition_view_binding' for a in anoms))
 def test_unknown_or_inconsistent_parent_blocks(self):
  for override in ({'knowledge_id':'Kmissing','knowledge_ids':['Kmissing']},{'knowledge_ids':['Ka','Kb']}):
   with self.subTest(override=override),tempfile.TemporaryDirectory() as td:
    idx,props,body=self.fixture(Path(td),override)
    with self.assertRaises(ValueError):sa._derive_lesson_knowledge_ids(idx,'知识串联/测试/课时.md',props,body)
 def intro(self,v,authorized=True,drift=False):
  rel='知识串联/测试/导引.md';props={'id':'L0','source_id':'book1','organizer_role':'lesson-unit','source_organizer_key':'intro','knowledge_ids':[],'title':'导引'};text=md(props,'教材导读，无数学知识点。');write(v/'Mathmap'/rel,text)
  if authorized:write(v/'Mathmap/.mathmap-linker/sources/book1.json',json.dumps({'source_id':'book1','source_format':'book-chunks-v2','active_lessons':[{'path':'Mathmap/'+rel,'sha256':hashlib.sha256(('drift' if drift else text).encode()).hexdigest()}],'local_to_global_paths':{rel:'Mathmap/'+rel},'lessons':[{'path':rel,'lesson_key':'intro','knowledge_local_ids':[]}]}))
  return cc.VaultIndex(v),rel
 def test_hash_bound_declared_empty_intro_has_no_fake_K(self):
  with tempfile.TemporaryDirectory() as td:
   idx,rel=self.intro(Path(td));plans,anoms,_=sa.plan_property_updates(idx,scopes=[rel]);self.assertFalse([a for a in anoms if a.get('field')=='knowledge_id']);self.assertFalse([p for p in plans if 'knowledge_id' in p.add_or_update])
 def test_unregistered_or_drifted_empty_lesson_stays_blocked(self):
  for auth,drift in [(False,False),(True,True)]:
   with self.subTest(auth=auth,drift=drift),tempfile.TemporaryDirectory() as td:
    idx,rel=self.intro(Path(td),auth,drift);_,anoms,_=sa.plan_property_updates(idx,scopes=[rel]);self.assertTrue(any(a.get('field')=='knowledge_id' for a in anoms))
 def problem_issues(self,body,name='思考-测试.md'):
  with tempfile.TemporaryDirectory() as td:
   v=Path(td);rel='问题袋/'+name;write(v/'Mathmap'/rel,md({'id':'P1','kind':'problem','title':'测试','来源':['教材'],'引出知识点':[]},body));return ca._audit_simple_atom(cc.VaultIndex(v),rel,'问题袋')
 def test_typed_first_source_activity_heading_is_retained(self):
  for label in ('思考','探究','观察'):
   with self.subTest(label=label):self.assertEqual(self.problem_issues('## '+label+'\n\n计算并说明理由。',label+'-测试.md'),[])
 def test_activity_heading_after_original_question_context_is_retained(self):
  self.assertEqual(self.problem_issues('原书问题情境。\n\n## 思考\n\n说明理由。'),[])
 def test_wrong_prefix_source_wrapper_or_extra_H2_stays_blocked(self):
  for body in ('## 探究\n\n问题。','## 教材\n\n问题。','## 思考\n\n问题。\n\n## 来源\n\n文字。'):
   with self.subTest(body=body):self.assertTrue(any('single_source_atom_has_h2_heading' in x['issues'] for x in self.problem_issues(body)))
 def test_bare_activity_and_empty_heading_stay_blocked(self):
  self.assertTrue(self.problem_issues('思考\n\n问题。'));self.assertTrue(self.problem_issues('## 思考'))
if __name__=='__main__':unittest.main()
