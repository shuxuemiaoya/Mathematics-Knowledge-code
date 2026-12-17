"""Register the five exact navigation outputs, retaining prior shared ownership."""
from pathlib import Path
import sys,json
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import json_bytes
from mathmap_registry import sha256_bytes
from link_to_mathmap import _atomic_write_bytes
from build_drafts import BOOKS,V,OUT
root=V/'Mathmap';path=root/'.mathmap-linker/import-registry.json';raw=path.read_bytes();state=json.loads(raw);plan=json.loads((OUT/'navigation-plan.json').read_text());result=json.loads((OUT/'navigation-result.json').read_text());backup=Path(result['backup']);assert backup.is_relative_to(root/'.mathmap-linker/backups')
book_sources={f'组织层/{json.loads((OUT/sid/"review.json").read_text())["system_name"]}.md':sid for sid,_ in BOOKS}
assert {r['path'] for r in plan['files']}==set(book_sources)|{'组织层/索引.md'}
for row in plan['files']:
 full='Mathmap/'+row['path'];current=(root/row['path']).read_bytes();assert sha256_bytes(current)==row['sha256'],full
 registered=state['files'].get(full)
 assert registered in {row['before_sha256'],row['sha256']},(full,'registered navigation base changed')
 state['files'][full]=row['sha256'];owners=set(state['owners'].get(full,[]))
 owners.update(state['sources'] if row['path']=='组织层/索引.md' else [book_sources[row['path']]])
 state['owners'][full]=sorted(owners)
saved=backup/'registry-before-navigation-registration.json';assert not saved.exists();saved.write_bytes(raw)
assert path.read_bytes()==raw,'Registry race before registering navigation'
_atomic_write_bytes(path,json_bytes(state));result['registered_paths']=['Mathmap/'+r['path'] for r in plan['files']];result['registry_sha256']=sha256_bytes(path.read_bytes());(OUT/'navigation-result.json').write_bytes(json_bytes(result))
print('Registered all navigation outputs with shared index ownership preserved.')
