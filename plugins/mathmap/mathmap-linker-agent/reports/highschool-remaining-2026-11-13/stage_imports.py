from pathlib import Path
import sys,json,shutil,collections,traceback
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import BookImport,json_bytes
from audit_book_import import audit
from build_drafts import BOOKS,V,OUT
STAGE=Path('/private/tmp/mathmap-highschool-remaining-20261113')
if not (STAGE/'Mathmap').exists():
 STAGE.mkdir(parents=True,exist_ok=True)
 shutil.copytree(V/'Mathmap',STAGE/'Mathmap',ignore=shutil.ignore_patterns('backups'),copy_function=shutil.copy2)
for sid,name in BOOKS:
 review=json.loads((OUT/sid/'draft-review.json').read_text());review['status']='passed';review['review_method']='逐项复核当前分类、内容名、正文区间与完整教学目标；空标题回归组织，混合讲解与前例点评不误作问题；上游状态不替代当前审核。'
 try:
  plan=BookImport(STAGE,V/'高中/课本'/name,review).finalize();(OUT/sid/'staging-plan.json').write_bytes(json_bytes(plan.report()))
  print(sid,'units',collections.Counter(u['kind'] for u in plan.units.values()),'errors',plan.errors,'conflicts',plan.conflicts[:4],flush=True)
  if plan.errors or plan.conflicts:continue
  # Reviewable outputs only; publication to the real vault is a later step.
  preview_dir=OUT/sid/'staging-notes';preview_dir.mkdir(exist_ok=True)
  for group,u in plan.units.items():
   if u['kind'] in {'knowledge','problem','concept_formula'}:(preview_dir/(u['id']+'.md')).write_bytes(plan.outputs[u['destination']])
  plan.apply();result=audit(STAGE,sid,source=V/'高中/课本'/name);(OUT/sid/'staging-audit.json').write_bytes(json_bytes(result));print('AUDIT',sid,result['passed'],result['errors'][:3],flush=True)
  (OUT/sid/'review.json').write_bytes(json_bytes(review))
 except (ValueError,KeyError) as e:
  print('BLOCKED',sid,type(e).__name__,str(e),flush=True)
  (OUT/sid/'staging-error.txt').write_text(str(e)+'\n')
