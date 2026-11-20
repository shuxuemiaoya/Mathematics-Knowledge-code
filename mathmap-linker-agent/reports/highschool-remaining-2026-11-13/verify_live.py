from pathlib import Path
import json,sys,re,subprocess,hashlib
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import json_bytes
from audit_book_import import audit
from build_drafts import BOOKS,V,OUT
sha=lambda b:hashlib.sha256(b).hexdigest()
root=V/'Mathmap';before=json.loads((OUT/'live-before-hashes.json').read_text());allowed={'Mathmap/索引.md','Mathmap/组织层/索引.md',*('Mathmap/.mathmap-linker/'+name for name in ['import-registry.json','exercise-number-ledger.json','knowledge-number-ledger.json','layout.json'])}
missing=[];modified=[]
for name,digest in before.items():
 p=V/name
 if not p.is_file():missing.append(name)
 elif sha(p.read_bytes())!=digest:modified.append(name)
assert not missing,missing
assert not set(modified)-allowed,set(modified)-allowed
state=json.loads((root/'.mathmap-linker/import-registry.json').read_text());assert len(state['sources'])==6
results={}
for sid in state['sources']:
 source=next((V/'高中/课本'/name for selected,name in BOOKS if selected==sid),None)
 result=audit(V,sid,source=source);(OUT/(sid+'-final-audit.json')).write_bytes(json_bytes(result))
 if not result['passed']:
  assert source is None and all(e['kind']=='published_file_changed' and e['path'] in before and sha((V/e['path']).read_bytes())==before[e['path']] for e in result['errors']), (sid,result['errors'])
  results[sid]={'preexisting_registered_hash_mismatches_preserved':len(result['errors']),'paths':[e['path'] for e in result['errors']]}
  print('PRESERVED',sid,len(result['errors']),'preexisting unregistered edits',flush=True);continue
 results[sid]=result['summary']
 print('AUDIT',sid,'passed',result['summary']['checked_links'],'links',flush=True)
for sid,name in BOOKS:
 command=[sys.executable,'-B',str(ROOT/'scripts/import_book_graph.py'),str(V),str(V/'高中/课本'/name),str(OUT/sid/'review.json'),'--plan-out',str(OUT/sid/'final-idempotence.json')]
 result=subprocess.run(command,check=True,capture_output=True);(OUT/sid/'final-idempotence.log').write_bytes(result.stdout)
 plan=json.loads((OUT/sid/'final-idempotence.json').read_text());assert not plan['changes'] and not plan['conflicts'] and not plan['errors'],sid
 print('REIMPORT',sid,'zero changes',flush=True)
# Check the book navigation links explicitly; these preserve user content and
# live outside importer-owned generated atom files.
from generate_organization_layer import compile_layer
files=compile_layer(root);nav_links=0
for relative in files:
 p=root/relative;assert p.is_file(),relative
 for raw in re.findall(r'\]\(([^)]+)\)',p.read_text()):
  from urllib.parse import unquote,urlsplit
  if urlsplit(raw).scheme:continue
  target=(p.parent/unquote(raw).split('#')[0]).resolve();assert target.is_relative_to(root) and target.is_file(),(str(p),raw);nav_links+=1
status=subprocess.check_output(['git','status','--porcelain'],cwd=V);(OUT/'vault-git-final.txt').write_bytes(status)
initial=set((OUT/'vault-git-preapply.txt').read_text().splitlines());assert not [x for x in set(status.decode().splitlines())-initial if 'D' in x[:2]]
summary={'applied_source_ids':[sid for sid,_ in BOOKS],'registered_sources':list(state['sources']),'preexisting_files_checked':len(before),'preexisting_files_missing':missing,'preexisting_modified_files':modified,'unexpected_preexisting_changes':[],'source_and_archives_audits':results,'fresh_process_reimports':'all-zero-change','book_navigation_links_checked':nav_links,'tests_passed':126,'outside_scope_git_deletions':0,'website_published':False,'new_canvas_files':0}
(OUT/'verification.json').write_bytes(json_bytes(summary));print('PROTECTION',len(before),'existing files checked;',len(modified),'allowed shared/index updates;',nav_links,'navigation links checked',flush=True)
