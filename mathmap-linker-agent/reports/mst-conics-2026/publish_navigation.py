"""Apply only MST book navigation and the shared book index, preserving prose."""
from pathlib import Path
import sys,json,re,subprocess
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from generate_organization_layer import compile_layer,BEGIN,END,INDEX
from import_book_graph import json_bytes
from mathmap_registry import sha256_bytes
from link_to_mathmap import _atomic_write_bytes,_run_id
V=Path('/Users/oven/Documents/ovenmathmap');M=V/'Mathmap';O=Path(__file__).resolve().parent;SID='mst-conics-2026'
registry_path=M/'.mathmap-linker/import-registry.json';original=registry_path.read_bytes();state=json.loads(original)
prior_ids=[sid for sid in state['sources'] if sid!=SID]
expected=compile_layer(M,prior_ids);desired=compile_layer(M)
selected={p:b for p,b in desired.items() if p==INDEX or p.name=='mst老唐说题-圆锥曲线-2026.md'}
outputs={};baseline={}
for relative,raw in selected.items():
    p=M/relative;current=p.read_bytes() if p.exists() else None;baseline[p]=current
    if current is None:outputs[p]=raw;continue
    if current==raw:outputs[p]=raw;continue
    text=current.decode();new=raw.decode()
    pattern=re.escape(BEGIN)+r'.*?'+re.escape(END)
    oldblock=re.findall(pattern,text,re.S);newblock=re.findall(pattern,new,re.S)
    assert len(oldblock)==len(newblock)==1,('Unknown/manual navigation target',str(p))
    if relative in expected:
        oldexpected=re.findall(pattern,expected[relative].decode(),re.S)
        assert oldblock==oldexpected or oldblock==newblock,('Generated block edited',str(p))
    else:assert oldblock==newblock,('Unknown existing book page',str(p))
    outputs[p]=re.sub(pattern,lambda m:newblock[0],text,flags=re.S).encode()
changes=[{'path':p.relative_to(V).as_posix(),'before_sha256':sha256_bytes(baseline[p]) if baseline[p] is not None else None,
          'after_sha256':sha256_bytes(data)} for p,data in outputs.items() if data!=baseline[p]]
(O/'navigation-plan.json').write_bytes(json_bytes({'changes':changes}))
backup=M/'.mathmap-linker/backups'/('mst-navigation-'+_run_id());backup.mkdir(parents=True)
for p,raw in baseline.items():
    if raw is not None and raw!=outputs[p]:
        saved=backup/p.relative_to(M);saved.parent.mkdir(parents=True,exist_ok=True);saved.write_bytes(raw)
assert registry_path.read_bytes()==original,'Registry changed while preparing navigation'
for p,data in outputs.items():
    assert (p.read_bytes() if p.exists() else None)==baseline[p],('Target changed',str(p))
    _atomic_write_bytes(p,data)
    name=p.relative_to(V).as_posix();state['files'][name]=sha256_bytes(data)
    state['owners'][name]=sorted(set(state['owners'].get(name,[]))|{SID})
(backup/'import-registry.json').write_bytes(original)
_atomic_write_bytes(registry_path,json_bytes(state))
(O/'navigation-result.json').write_bytes(json_bytes({'changes':changes,'backup':str(backup)}))
status=subprocess.check_output(['git','status','--porcelain=v1','-z'],cwd=V);(O/'vault-after-navigation.z').write_bytes(status)
before=(O/'vault-preapply.z').read_bytes()
assert not [x for x in set(status.split(b'\0'))-set(before.split(b'\0')) if b'D' in x[:2]],'Unexpected deletion'
print(json.dumps({'changed':len(changes),'book':'Mathmap/组织层/mst老唐说题-圆锥曲线-2026.md','backup':str(backup)},ensure_ascii=False))
