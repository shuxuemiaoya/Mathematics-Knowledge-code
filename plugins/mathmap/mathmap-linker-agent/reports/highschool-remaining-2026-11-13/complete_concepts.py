from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import body,json_bytes
from mathmap_registry import sha256_text
from build_drafts import BOOKS,V,OUT
for sid,name in BOOKS:
 if sid not in {'rja-required-2','rja-selective-2','rja-selective-3'}:continue
 source=V/'高中/课本'/name;graph=json.loads((source/'book-graph.json').read_text());nodes={n['key']:n for n in graph['nodes']};short={k[-8:]:k for k in nodes};review=json.loads((OUT/sid/'review.json').read_text())
 def add(code,title,start,end,old_card,identity,alias_to=None):
  n=nodes[short[code]];text=body((source/n['filename']).read_text());group=f'{sid}:{identity}'
  review['derived_knowledge'].append({'file':n['filename'],'start':start,'end':end,'group':group,'kind':'concept_formula','title':title,'reason':'复核发现上游派生卡截断了公式或结构；改用完整、精确的原文定义／公式范围，不据猜测补写。'})
  old=nodes[short[old_card]];entry=review['nodes'][old['filename']];entry.pop('pieces',None);entry['alias_to']=alias_to or group;entry['reason']='原派生摘录不另立截断身份；映射到完整来源对应身份，原文件字节保留归档。'
  return n,group
 if sid=='rja-required-2':
  n=nodes[short['ebb4ce89']];text=body((source/n['filename']).read_text());add('ebb4ce89','棱柱棱锥棱台的体积公式',0,len(text),'a72f6b34','formula-prism-pyramid-frustum-volume')
 elif sid=='rja-selective-2':
  n=nodes[short['69735f85']];text=body((source/n['filename']).read_text());start=text.index('前面我们根据导数的定义');end=text.index('</div>',start)+len('</div>');add('69735f85','基本初等函数的导数公式',start,end,'28d6289d','formula-basic-derivatives')
  owner=nodes[n['parent_key']];ot=body((source/owner['filename']).read_text())
  review['formula_organization']={'status':'passed','origin':'source','organizers':[owner['key']],
   'reason':'来源在基本初等函数求导一节明确提供独立公式表5.2-1，逐项汇总六类求导公式及两个特例；只投影这一有原文依据的汇总，不镜像其他章节。',
   'source_evidence':[{'file':n['filename'],'start':start,'end':end,'sha256':sha256_text(text[start:end]),'reason':'公式表本身的完整原文，包括自然对数特例与HTML闭合。'},
    {'file':owner['filename'],'start':0,'end':len(ot),'sha256':sha256_text(ot),'reason':'冻结来源的原有章节组织确认公式表所在小节及该知识讲解的归属。'}]}
 else:
  n=nodes[short['05e8c565']];text=body((source/n['filename']).read_text());start=text.index('一般地，我们有');end=text.index('证明',start);end=text.rfind('\n',start,end)
  add('05e8c565','n元集合的子集个数',start,end,'c7b7a445','formula-subset-count',alias_to=f'{sid}:{n["key"]}')
  n=nodes[short['3cdff1f6']];text=body((source/n['filename']).read_text());start=text.index('一般地，从');end=text.index('![]',start) if '![]' in text[start:] else len(text)
  add('3cdff1f6','组合数的两个性质',start,end,'ab6ed8a3','formula-binomial-identities')
 (OUT/sid/'review.json').write_bytes(json_bytes(review))
