"""Apply the four reviewed sources only after byte-equivalent staged verification."""
from pathlib import Path
import sys,json,hashlib,subprocess
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import BookImport,json_bytes
from audit_book_import import audit
from build_drafts import BOOKS,V,OUT
sha=lambda b:hashlib.sha256(b).hexdigest()
root=V/'Mathmap'
baseline={p.relative_to(V).as_posix():sha(p.read_bytes()) for p in sorted(root.rglob('*')) if p.is_file() and not '.mathmap-linker/backups/' in p.as_posix()}
assert not (OUT/'live-before-hashes.json').exists(),'Existing baseline: use explicit recovery, do not overwrite it.'
(OUT/'live-before-hashes.json').write_bytes(json_bytes(baseline))
(OUT/'vault-git-preapply.txt').write_bytes(subprocess.check_output(['git','status','--porcelain'],cwd=V))
staged=json.loads((OUT/'final-staging-verification.json').read_text())
for sid,name in BOOKS:
 review=json.loads((OUT/sid/'review.json').read_text());plan=BookImport(V,V/'高中/课本'/name,review).finalize();report=plan.report()
 (OUT/sid/'live-plan.json').write_bytes(json_bytes(report))
 assert not report['errors'] and not report['conflicts'],report
 hashes={p:sha(b) for p,b in plan.outputs.items()}
 assert hashes==staged[sid]['output_hashes'],f'{sid}: live output differs from isolated rehearsal'
 result=plan.apply();(OUT/sid/'live-result.json').write_bytes(json_bytes(result))
 check=audit(V,sid,source=V/'高中/课本'/name);(OUT/sid/'live-audit.json').write_bytes(json_bytes(check));assert check['passed'],check['errors']
 print(sid,'APPLIED',result['summary']['create'],'new;',result['summary']['update'],'updates; audit passed;',result['backup'],flush=True)
 current=subprocess.check_output(['git','status','--porcelain'],cwd=V)
 before=set((OUT/'vault-git-preapply.txt').read_text().splitlines());after=set(current.decode().splitlines())
 assert not [line for line in after-before if 'D' in line[:2]],'Unexpected Git deletion: stop'
 (OUT/'vault-git-after-imports.txt').write_bytes(current)
