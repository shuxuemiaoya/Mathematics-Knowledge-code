"""Source-scoped draft compiler. Review decisions remain separate from execution."""
from pathlib import Path
import sys,json,re,hashlib,collections
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import body,json_bytes
from atom_contract import validate_content_title
from source_inventory import inventory_digest
V=Path('/Users/oven/Documents/ovenmathmap');OUT=Path(__file__).parent
BOOKS=[('rja-required-2','【人教版】高中必修 第二册数学电子课本'),('rja-selective-1','【人教版】高中选择性必修 第一册数学电子课本'),('rja-selective-2','【人教版】高中选择性必修 第二册数学电子课本'),('rja-selective-3','【人教版】高中选择性必修 第三册数学电子课本')]

def draft(sid,name):
 source=V/'高中/课本'/name;g=json.loads((source/'book-graph.json').read_text());nodes={n['key']:n for n in g['nodes']};atoms=sorted((n for n in nodes.values() if n['layer']=='atom'),key=lambda n:(n['source_range'][0],n['key']));texts={n['key']:body((source/n['filename']).read_text()) for n in atoms};inv=json.loads((OUT/sid/'input-inventory.json').read_text());decisions=json.loads((OUT/sid/'decisions.json').read_text()) if (OUT/sid/'decisions.json').exists() else {}
 groups={n['key']:f'{sid}:{decisions.get(n["key"],{}).get("group",n["key"])}' for n in atoms};review={'version':1,'status':'review_required','source_id':sid,'source_label':name.removeprefix('【人教版】').replace('数学电子课本','')+'·人教A版数学','system_name':{'rja-required-2':'人教A-必修第二册','rja-selective-1':'人教A-选择性必修第一册','rja-selective-2':'人教A-选择性必修第二册','rja-selective-3':'人教A-选择性必修第三册'}[sid],'atom_contract':'source-independent/v2','subject_code':'070','inventory_sha256':inventory_digest(inv),'nodes':{},'derived_knowledge':[],'relations':[],'problem_organization':{'status':'not-in-source','reason':'来源保留教材章节及具体情境活动，未提供独立思想、策略、模型的问题归类体系；不自行补造。'},'formula_organization':{'status':'not-in-source','reason':'章节小结与知识结构保留为教材导读；未见独立公式或概念总结组织，不按章节镜像。'}}
 issues=[];rows=[]
 for n in atoms:
  key=n['key'];text=texts[key];cat=n['category'];decision=decisions.get(key,{})
  title=decision.get('title',re.sub(r'^\s*(?:\d+\.)+\d*\s*','',n['title']).replace('·核心概念',''))
  owner=n['parent_key'];kind={'knowledge':'knowledge','worked-example':'question','exercise':'question','scenario':'problem','concept':'concept_formula','formula':'concept_formula'}[cat]
  if cat=='scenario' and n.get('scenario_role') in {'book-introduction','chapter-introduction','section-introduction'}:kind='guide'
  kind=decision.get('kind',kind)
  record={'sha256':inv[n['filename']],'reason':decision.get('reason','当前来源正文按教学角色保留；待本次边界、上下文与命名审核确认。')}
  if not text or text in {'思考','探究','练习'}:
   record['marker']='knowledge' if kind in {'knowledge','concept_formula','guide'} else 'question'
  elif decision.get('alias_to'):
   record['alias_to']=groups[decision['alias_to']]
  else:
   pieces=[{'start':0,'end':len(text),'group':groups[key],'kind':kind,'title':title}]
   if kind=='knowledge':pieces[0]['learning_objective']=decision.get('learning_objective',f'理解{title}，掌握其对象、条件与推理结论。')
   if kind=='question' and cat=='worked-example':
    candidates=list(re.finditer(r'(?m)^(?:分析[：:]|解[：: \u3000]|证明[：:]|解法[一二三四1234][：: \u3000]|作法[一二三四1234]?[：:]|画法[：:])',text))
    cut=decision.get('answer_start',candidates[0].start() if candidates else None)
    if cut is None:issues.append({'key':key,'issue':'answer-boundary','title':title,'body':text})
    elif not 0<cut<len(text):issues.append({'key':key,'issue':'invalid-answer-boundary'})
    else:
     pieces[0]['end']=cut
     starts=[cut]+decision.get('other_answers',[])
     for i,(a,b) in enumerate(zip(starts,starts[1:]+[len(text)])):
      pieces.append({'start':a,'end':b,'group':groups[key]+f':answer:{i+1}','kind':'answer','title':title+'解析','question':groups[key]})
   if 'pieces' in decision:pieces=[dict(p,group=groups.get(p['group'],p['group']),question=groups.get(p['question'],p['question'])) if 'question' in p else dict(p,group=groups.get(p['group'],p['group'])) for p in decision['pieces']]
   for p in pieces:
    try:validate_content_title(p['kind'],p['title'])
    except ValueError as e:issues.append({'key':key,'issue':'content-name','title':p['title'],'detail':str(e),'body':text[:250]})
   record['pieces']=pieces
  review['nodes'][n['filename']]=record
  rows.append({'key':key,'kind':kind,'title':title,'source_range':n['source_range'],'length':len(text),'marker':record.get('marker'),'alias_to':record.get('alias_to'),'first':text[:95],'last':text[-65:]})
 # Source authors provide chapter exercise sets. Do not infer a semantic type axis.
 memberships={}
 for n in atoms:
  for p in review['nodes'][n['filename']].get('pieces',[]):
   if p['kind']=='question':memberships[p['group']]=[p.get('owner',n['parent_key'])]
 organizers=sorted(set(k for v in memberships.values() for k in v))
 review['exercise_organization']={'chapter':{'status':'passed','reason':'教材练习、习题及例题沿来源章节组织；每题显式保留原所属章节。','evidence':{'graph_sha256':inv['book-graph.json'],'organizer_files':{nodes[k]['filename']:inv[nodes[k]['filename']] for k in organizers}},'organizers':organizers,'memberships':memberships},'question_type':{'status':'not-in-source','reason':'来源是章节教材，未提供独立语义题型分类体系；题目该维显式为空。'}}
 # Only explicitly reviewed relations are transferred, never upstream blanket inference.
 for edge in decisions.get('_relations',[]):
  review['relations'].append(dict(edge,**{'from':groups.get(edge['from'],edge['from']),'to':groups.get(edge['to'],edge['to'])}))
 for item in decisions.get('_projections',[]):
  n=nodes[item['key']];review['derived_knowledge'].append({'file':n['filename'],'start':item.get('start',0),'end':item.get('end',len(texts[n['key']])),'group':groups[item['target']],'kind':item['kind'],'title':next(p['title'] for node in review['nodes'].values() for p in node.get('pieces',[]) if p['group']==groups[item['target']]),'reason':item['reason']})
 folder=OUT/sid;(folder/'draft-review.json').write_bytes(json_bytes(review));(folder/'draft-issues.json').write_bytes(json_bytes(issues));(folder/'draft-decisions.json').write_bytes(json_bytes(rows));print(sid,'issues',len(issues),'kinds',collections.Counter(r['kind'] for r in rows),'empty',sum(bool(r['marker']) for r in rows))
 return review,issues

if __name__=='__main__':
 for sid,name in BOOKS:draft(sid,name)
