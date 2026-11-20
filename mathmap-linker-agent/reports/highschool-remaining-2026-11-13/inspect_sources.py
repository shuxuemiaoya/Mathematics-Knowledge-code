from pathlib import Path
import json,sys,collections,re,hashlib,subprocess
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import body
from source_inventory import inventory_digest
V=Path('/Users/oven/Documents/ovenmathmap');OUT=Path(__file__).parent
BOOKS=[('rja-required-2','【人教版】高中必修 第二册数学电子课本'),('rja-selective-1','【人教版】高中选择性必修 第一册数学电子课本'),('rja-selective-2','【人教版】高中选择性必修 第二册数学电子课本'),('rja-selective-3','【人教版】高中选择性必修 第三册数学电子课本')]
sha=lambda b:hashlib.sha256(b).hexdigest()
summary={}
for sid,name in BOOKS:
 d=V/'高中/课本'/name;g=json.loads((d/'book-graph.json').read_text());nodes=sorted(g['nodes'],key=lambda n:((n.get('source_range') or next(iter(n.get('heading_ranges',[])),[0]))[0],n['key']))
 inventory={p.relative_to(d).as_posix():sha(p.read_bytes()) for p in sorted(d.rglob('*')) if p.is_file() and not any(x.startswith('.') for x in p.relative_to(d).parts)}
 folder=OUT/sid;folder.mkdir(exist_ok=True);(folder/'input-inventory.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2)+'\n')
 r=g['atomization_review'];ap=Path(r['final_artifact']['path']);a=json.loads(ap.read_text());
 summary[sid]={'name':name,'inventory_sha256':inventory_digest(inventory),'files':len(inventory),'graph_atoms':sum(n['layer']=='atom' for n in nodes),'graph_review':g['review'],'bound_final_sha256_matches':sha(ap.read_bytes())==r['final_artifact']['sha256'],'actual_final_status':a['status'],'actual_unresolved':a.get('unresolved_count'),'validation':json.loads((d/'validation-report.json').read_text())}
 print(sid, 'actual',a['status'],'unresolved',a.get('unresolved_count'),'bound',summary[sid]['bound_final_sha256_matches'])
 print('REVIEW_KEYS',{k:(len(v) if isinstance(v,(list,dict)) else v) for k,v in a.items() if k in ['feedback_cycle','activity_dispositions','unresolved_count','knowledge_signatures']})
 parts=[];anomalies=[]
 for n in nodes:
  if n['layer']!='atom':continue
  t=body((d/n['filename']).read_text()); starts=re.findall(r'(?m)^(?:例\s*[0-9]+[^\n]*|解[：:]|证明[：:]|思考\s*$|探究\s*$)',t)
  if n['category'] not in {'exercise','worked-example'}:
   prose=re.sub(r'!\[[^\]]*\]\([^\n]+\)','[图]',t)
   parts.append(f"{n['key']} | {n['category']} | {n.get('scenario_role','')} | {n.get('source_range')} | {n['title']} | {len(t)}字\n{prose[:210].replace(chr(10),' ')} ... {prose[-100:].replace(chr(10),' ')}\n")
  if len(starts)>2 or not t.strip() or len(t)<45 or re.search(r'(?m)^例\s*[0-9]+',t) and n['category'] not in {'worked-example','exercise'}:
   anomalies.append({'key':n['key'],'category':n['category'],'title':n['title'],'length':len(t),'markers':starts,'body':t})
 (folder/'semantic-docket.txt').write_text('\n'.join(parts))
 (folder/'anomalies.json').write_text(json.dumps(anomalies,ensure_ascii=False,indent=2)+'\n')
 (folder/'upstream-final-review-summary.json').write_text(json.dumps({k:v for k,v in a.items() if k not in {'atoms','knowledge_signatures','derived_card_candidates','local_relations','activity_dispositions'}},ensure_ascii=False,indent=2)+'\n')
(OUT/'source-inspection.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
(OUT/'code-git-before.txt').write_bytes(subprocess.check_output(['git','status','--short'],cwd=ROOT.parent))
(OUT/'vault-git-before.txt').write_bytes(subprocess.check_output(['git','status','--short'],cwd=V))
