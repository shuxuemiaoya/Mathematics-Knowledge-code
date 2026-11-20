from pathlib import Path
import sys,json,re,shutil,subprocess
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from generate_organization_layer import compile_layer,BEGIN,END
from import_book_graph import json_bytes
from mathmap_registry import sha256_bytes
from link_to_mathmap import _atomic_write_bytes,_run_id
from build_drafts import BOOKS,V,OUT
root=V/'Mathmap';state=root/'.mathmap-linker/import-registry.json';state_raw=state.read_bytes();files=compile_layer(root)
selected={f'组织层/{json.loads((OUT/sid/"review.json").read_text())["system_name"]}.md' for sid,_ in BOOKS}|{'组织层/索引.md'}
plan=[]
for relative,data in files.items():
 if relative.as_posix() not in selected:continue
 target=root/relative;before=target.read_bytes() if target.is_file() else None
 if before is not None:
  old,new=before.decode(),data.decode()
  assert old.count(BEGIN)==old.count(END)==new.count(BEGIN)==new.count(END)==1,(relative,'ambiguous generated block')
  block=re.search(re.escape(BEGIN)+r'.*?'+re.escape(END),new,re.S)[0]
  data=re.sub(re.escape(BEGIN)+r'.*?'+re.escape(END),lambda _:block,old,flags=re.S).encode()
 plan.append({'path':relative.as_posix(),'before_sha256':sha256_bytes(before) if before else None,'sha256':sha256_bytes(data),'content':data.decode()})
assert len(plan)==5,plan
(OUT/'navigation-plan.json').write_bytes(json_bytes({'files':plan,'registry_sha256':sha256_bytes(state_raw)}))
backup=root/'.mathmap-linker/backups'/('navigation-'+_run_id());backup.mkdir(parents=True,exist_ok=False)
assert state.read_bytes()==state_raw,'Registry changed during navigation planning'
for row in plan:
 p=root/row['path'];raw=p.read_bytes() if p.is_file() else None
 assert (sha256_bytes(raw) if raw else None)==row['before_sha256'],row['path']
for row in plan:
 p=root/row['path']
 if p.is_file():
  saved=backup/row['path'];saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,saved)
 _atomic_write_bytes(p,row['content'].encode())
(OUT/'navigation-result.json').write_bytes(json_bytes({'applied':True,'backup':str(backup),'paths':[r['path'] for r in plan]}))
status=subprocess.check_output(['git','status','--porcelain'],cwd=V);(OUT/'vault-git-after-navigation.txt').write_bytes(status)
before=set((OUT/'vault-git-preapply.txt').read_text().splitlines());assert not [x for x in set(status.decode().splitlines())-before if 'D' in x[:2]],'Unexpected Git deletion'
print('Applied 4 book entrances and the index; manual text outside generated blocks retained.')
