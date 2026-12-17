#!/usr/bin/env python3
"""Register the navigation outputs into import-registry.json."""
from pathlib import Path
import sys, json

REPORT_DIR = Path(__file__).resolve().parent
AGENT_ROOT = REPORT_DIR.parents[1]
sys.path.insert(0, str(AGENT_ROOT / 'scripts'))

from import_book_graph import json_bytes
from mathmap_registry import sha256_bytes
from link_to_mathmap import _atomic_write_bytes

V = Path('/Users/oven/Documents/ovenmathmap')
root = V / 'Mathmap'
state_path = root / '.mathmap-linker/import-registry.json'
raw = state_path.read_bytes()
state = json.loads(raw)

plan = json.loads((REPORT_DIR / 'navigation-plan.json').read_text())
result = json.loads((REPORT_DIR / 'navigation-result.json').read_text())
backup = Path(result['backup'])
assert backup.is_relative_to(root / '.mathmap-linker/backups')

ALL_JUNIOR_BOOKS = [
    ('bsd-7a', '组织层/北师大-七年级上册.md'),
    ('bsd-7b', '组织层/北师大-七年级下册.md'),
    ('bsd-8a', '组织层/北师大-八年级上册.md'),
    ('bsd-8b', '组织层/北师大-八年级下册.md'),
]
book_sources = {path: sid for sid, path in ALL_JUNIOR_BOOKS}

def main():
    assert {r['path'] for r in plan['files']} == set(book_sources) | {'组织层/索引.md'}
    for row in plan['files']:
        full = 'Mathmap/' + row['path']
        current = (root / row['path']).read_bytes()
        assert sha256_bytes(current) == row['sha256'], full
        registered = state['files'].get(full)
        assert registered in {row['before_sha256'], row['sha256']}, (full, 'registered navigation base changed')
        state['files'][full] = row['sha256']
        owners = set(state['owners'].get(full, []))
        if row['path'] == '组织层/索引.md':
            owners.update(state['sources'])
        else:
            owners.add(book_sources[row['path']])
        state['owners'][full] = sorted(owners)

    saved = backup / 'registry-before-navigation-registration.json'
    assert not saved.exists()
    saved.write_bytes(raw)
    assert state_path.read_bytes() == raw, 'Registry race before registering navigation'
    
    _atomic_write_bytes(state_path, json_bytes(state))
    result['registered_paths'] = ['Mathmap/' + r['path'] for r in plan['files']]
    result['registry_sha256'] = sha256_bytes(state_path.read_bytes())
    (REPORT_DIR / 'navigation-result.json').write_bytes(json_bytes(result))
    print("Registered all navigation outputs with shared index ownership preserved.")

if __name__ == '__main__':
    main()
