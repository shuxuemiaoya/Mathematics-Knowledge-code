#!/usr/bin/env python3
"""Apply navigation layer for junior high textbooks and update 索引.md."""
from pathlib import Path
import sys, json, re, shutil, subprocess

REPORT_DIR = Path(__file__).resolve().parent
AGENT_ROOT = REPORT_DIR.parents[1]
sys.path.insert(0, str(AGENT_ROOT / 'scripts'))

from generate_organization_layer import compile_layer, BEGIN, END
from import_book_graph import json_bytes
from mathmap_registry import sha256_bytes
from link_to_mathmap import _atomic_write_bytes, _run_id

V = Path('/Users/oven/Documents/ovenmathmap')
root = V / 'Mathmap'
state_path = root / '.mathmap-linker/import-registry.json'
state_raw = state_path.read_bytes()

ALL_JUNIOR_BOOKS = [
    ('bsd-7a', '北师大-七年级上册'),
    ('bsd-7b', '北师大-七年级下册'),
    ('bsd-8a', '北师大-八年级上册'),
    ('bsd-8b', '北师大-八年级下册'),
]

def main():
    files = compile_layer(root)
    selected = {f'组织层/{sys_name}.md' for _, sys_name in ALL_JUNIOR_BOOKS} | {'组织层/索引.md'}
    plan = []
    for relative, data in files.items():
        if relative.as_posix() not in selected:
            continue
        target = root / relative
        before = target.read_bytes() if target.is_file() else None
        if before is not None:
            old, new = before.decode(), data.decode()
            assert old.count(BEGIN) == old.count(END) == new.count(BEGIN) == new.count(END) == 1, (relative, 'ambiguous generated block')
            block = re.search(re.escape(BEGIN) + r'.*?' + re.escape(END), new, re.S)[0]
            data = re.sub(re.escape(BEGIN) + r'.*?' + re.escape(END), lambda _: block, old, flags=re.S).encode()
        plan.append({
            'path': relative.as_posix(),
            'before_sha256': sha256_bytes(before) if before else None,
            'sha256': sha256_bytes(data),
            'content': data.decode()
        })

    assert len(plan) == 5, f"Expected 5 navigation files, got {len(plan)}"
    (REPORT_DIR / 'navigation-plan.json').write_bytes(json_bytes({'files': plan, 'registry_sha256': sha256_bytes(state_raw)}))
    
    backup = root / '.mathmap-linker/backups' / ('navigation-' + _run_id())
    backup.mkdir(parents=True, exist_ok=False)
    assert state_path.read_bytes() == state_raw, 'Registry changed during navigation planning'
    
    for row in plan:
        p = root / row['path']
        raw = p.read_bytes() if p.is_file() else None
        assert (sha256_bytes(raw) if raw else None) == row['before_sha256'], row['path']

    for row in plan:
        p = root / row['path']
        if p.is_file():
            saved = backup / row['path']
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, saved)
        _atomic_write_bytes(p, row['content'].encode())

    (REPORT_DIR / 'navigation-result.json').write_bytes(json_bytes({'applied': True, 'backup': str(backup), 'paths': [r['path'] for r in plan]}))
    status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=V)
    (REPORT_DIR / 'vault-git-after-navigation.txt').write_bytes(status)
    
    before_status = set((REPORT_DIR / 'vault-git-preapply.txt').read_text().splitlines())
    current_status = set(status.decode().splitlines())
    unexpected_deletes = [x for x in current_status - before_status if x.strip().startswith('D ')]
    assert not unexpected_deletes, f"Unexpected Git deletion: {unexpected_deletes}"
    print(f"Applied 4 junior high school entrances and updated 索引.md. Backup at: {backup}")

if __name__ == '__main__':
    main()
