from pathlib import Path
import sys,json,hashlib,collections
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import BookImport,json_bytes
from audit_book_import import audit
from build_drafts import BOOKS,V,OUT
stage=Path('/private/tmp/mathmap-highschool-remaining-20261113')
results={}
for sid,name in BOOKS:
 review=json.loads((OUT/sid/'review.json').read_text());plan=BookImport(stage,V/'高中/课本'/name,review).finalize();report=plan.report();assert not report['errors'] and not report['conflicts'],report
 (OUT/sid/'final-staging-plan.json').write_bytes(json_bytes(report));plan.apply()
 check=audit(stage,sid,source=V/'高中/课本'/name);assert check['passed'],check['errors'];(OUT/sid/'final-staging-audit.json').write_bytes(json_bytes(check))
 again=BookImport(stage,V/'高中/课本'/name,review).finalize().report();assert not again['changes'],again
 (OUT/sid/'staging-idempotence.json').write_bytes(json_bytes(again))
 folder=OUT/sid/'final-preview';folder.mkdir(exist_ok=True)
 for u in plan.units.values():
  if u['kind'] in {'knowledge','problem','concept_formula'}:(folder/(u['id']+'.md')).write_bytes(plan.outputs[u['destination']])
 results[sid]={'summary':report['summary'],'audit':check['summary'],'output_hashes':{p:hashlib.sha256(b).hexdigest() for p,b in plan.outputs.items()},'repeat_changes':len(again['changes'])}
 print(sid,'PASSED',report['summary']['atoms'],'links',check['summary']['checked_links'],'repeat',len(again['changes']),flush=True)
(OUT/'final-staging-verification.json').write_bytes(json_bytes(results))
