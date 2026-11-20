from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from generate_canvas_layer import CanvasPlan, encoded

VAULT = Path('/Users/oven/Documents/ovenmathmap')
OUT = Path(__file__).parent


def inventory():
    files = {}
    for folder, directories, names in os.walk(VAULT / 'Mathmap'):
        if Path(folder).name == '.mathmap-linker':
            directories[:] = [n for n in directories if n != 'backups']
        for name in names:
            p = Path(folder) / name
            files[p.relative_to(VAULT).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return files


def git_status():
    return subprocess.check_output(['git', 'status', '--porcelain', '-z'], cwd=VAULT)


before = inventory()
(OUT / 'vault-before.json').write_bytes(encoded(before))
status_before = git_status()
(OUT / 'vault-git-before.bin').write_bytes(status_before)
plan = CanvasPlan(VAULT)
expected = json.loads((OUT / 'rehearsal.json').read_text())['output_hashes']
actual = {p: hashlib.sha256(b).hexdigest() for p, b in plan.outputs.items()}
assert actual == expected, 'Live output differs from the validated rehearsal'
(OUT / 'plan.json').write_bytes(encoded(plan.report()))
result = plan.apply()
(OUT / 'result.json').write_bytes(encoded(result))
status_after = git_status()
(OUT / 'vault-git-after.bin').write_bytes(status_after)
before_deleted = {s for s in status_before.split(b'\0') if b'D' in s[:2]}
after_deleted = {s for s in status_after.split(b'\0') if b'D' in s[:2]}
assert not after_deleted - before_deleted, 'Unexpected Git deletions'
after = inventory()
changed = [p for p in before if before[p] != after.get(p)]
added = sorted(set(after) - set(before))
assert not changed, changed
assert set(added) == set(plan.outputs) - set(before), added
assert all(after[p] == h for p, h in actual.items())
audit = {'passed': True, 'existing_files_unchanged': len(before), 'existing_changed_or_deleted': changed,
         'added_files': added, 'new_git_deletions': [], 'levels': result['levels'], 'source_ids': plan.ids}
(OUT / 'audit.json').write_bytes(encoded(audit))
print(json.dumps({k: v for k, v in audit.items() if k != 'added_files'}, ensure_ascii=False))
