from pathlib import Path
import json,sys,shutil,zipfile,re
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
import refine_knowledge as refine
from import_book_graph import json_bytes
from audit_book_import import audit
from generate_organization_layer import note_properties
from build_drafts import V,OUT
stage=Path('/private/tmp/mathmap-highschool-context-20261113');assert not stage.exists();stage.mkdir();shutil.copytree(V/'Mathmap',stage/'Mathmap',ignore=shutil.ignore_patterns('backups'))
targets={'双曲线的范围','双曲线的对称性','双曲线的顶点与实虚轴','双曲线的离心率'}
for vault,phase in [(stage,'rehearsal'),(V,'live')]:
 for sid in ['rja-selective-1','rja-selective-2']:
  base=refine.prepare(vault,sid);operations=[]
  with zipfile.ZipFile(vault/f'Mathmap/.mathmap-linker/source-archives/{sid}.zip') as z:
   graph=json.loads(z.read('book-graph.json'));node=next((n for n in graph['nodes'] if n['key'].endswith('927e0e89')),None)
   if node:
    text=refine.body(z.read(node['filename']).decode());first=text.index('观察我们画出的双曲线');middle=text.index('由双曲线的定义，');last=text.index('类比椭圆标准方程的建立过程，令')
    native=[{'type':'native','file':node['filename'],'range':[a,b],'sha256':refine.sha(text[a:b])} for a,b in [(first,middle),(last,len(text))]]
  for kid,page in base['pages'].items():
   props=note_properties(vault/page['destination']);objective=props.get('learning_objective') or '理解'+page['title']+'的对象、条件、方法与结论。'
   op={'action':'keep','old_ids':[kid],'reason':'保留已经复核的完整讲解、身份、编号和内容名，不作无关改动。','learning_objective':objective}
   if sid=='rja-selective-1' and page['title'] in targets:
    content=page['teaching_content'];m=re.match(r'\s*#{2,3} [^\n]+\n+',content);header=m.end() if m else 0
    current=lambda a,b:{'type':'current','id':kid,'range':[a,b],'sha256':refine.sha(content[a:b])}
    components=([current(0,header)] if header else [])+native+[current(header,len(content))]
    op.update(action='composition',reason='本页使用局部参数a、b、c及标准方程；从准确原文补回坐标设置、参数关系与方程，使性质说明不依赖邻页或问题嵌入。',pages=[{'id':kid,'title':page['title'],'components':components,'motivations':[]}])
   elif sid=='rja-selective-2' and page['title']=='极值点、驻点与不可导点的关系':
    op.update(recommended_title='导数为零与极值的关系及极值判定',reason='原文说明导数为零的必要性、反例及符号变化判定，没有讨论不可导点；内容名删除未被正文支持的主题。')
   operations.append(op)
  review={'version':1,'kind':'knowledge-refinement-review','status':'passed','source_id':sid,'baseline_sha256':base['artifact_sha256'],'operations':operations}
  folder=OUT/sid;(folder/f'context-{phase}-baseline.json').write_bytes(json_bytes(base));(folder/f'context-{phase}-review.json').write_bytes(json_bytes(review))
  plan=refine.RefinementPlan(vault,base,review).result();(folder/f'context-{phase}-plan.json').write_bytes(json_bytes(plan))
  if phase=='live':
   prior=json.loads((folder/'context-rehearsal-plan.json').read_text());old_pages={w['path']:refine.body(w['content']) for w in prior['writes'] if w['path'].startswith('Mathmap/知识点/') and w['path'].endswith('.md')};new_pages={w['path']:refine.body(w['content']) for w in plan['writes'] if w['path'].startswith('Mathmap/知识点/') and w['path'].endswith('.md')};assert old_pages==new_pages,'Live teaching content differs from knowledge rehearsal'
  outcome=refine.apply(vault,plan,vault/f'Mathmap/.mathmap-linker/backups/context-{sid}-2026-11-13');(folder/f'context-{phase}-result.json').write_bytes(json_bytes(outcome))
  check=audit(vault,sid);(folder/f'context-{phase}-audit.json').write_bytes(json_bytes(check));assert check['passed'],check['errors']
  print(phase,sid,'context/identity audit passed',flush=True)
