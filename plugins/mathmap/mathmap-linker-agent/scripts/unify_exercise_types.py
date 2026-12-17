#!/usr/bin/env python3
"""Move five published exercise trees into shared mathematical topic pages.

Source order remains visible in separate sections of a merged type page.  Every
old view must be registered and hash-clean; a dry run is the default.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from audit_book_import import audit
from deduplicate_questions import SOURCES, properties
from import_book_graph import body, frontmatter, json_bytes
from link_to_mathmap import _atomic_write_bytes, _run_id
from mathmap_registry import sha256_bytes


SELECTED = sorted(sid for sid in SOURCES if sid.startswith('gaozhong-bishuati-'))
INDEX = 'Mathmap/题型/按题型分类/高中题型索引.md'
LINK = re.compile(r'(!?\[[^\]\n]*\]\()([^)]+)(\))')


def normalized(value: str) -> str:
    value = re.sub(r'_b\d+$', '', value)
    value = re.sub(r'(?<=\d)_(?=\d)', '.', value).replace('_', ' ')
    return re.sub(r'\s+', ' ', value).strip()


def topic(chapter: str, title: str) -> str:
    if chapter == '01_第一章':
        return '数列' if re.search(r'^(?:4[._]|第四章)|数列|等差|等比|通项公式|求和|放缩', title) else '导数'
    named = {
        '04_综合专练与模块测试': '综合训练/空间向量与解析几何',
        '06_综合专练与模块测试': '综合训练/集合函数与三角',
        '04-高考新题型': '高考新题型',
        '06-高考新动向': '高考新动向',
    }
    if chapter in named:
        return named[chapter]
    if '圆锥曲线的方程' in chapter:
        return '圆锥曲线/方程'
    return normalized(re.sub(r'^\d+[-_]第[^_\-]+章[_\-]*', '', chapter))


def destination(source_file: str) -> str:
    path = Path(source_file)
    parts = path.parts
    if len(parts) == 1:
        return INDEX
    theme = topic(parts[0], path.stem)
    rest = [normalized(part) for part in parts[1:-1]] + [normalized(path.stem)]
    if len(rest) == 1 and normalized(parts[0]) == rest[0]:
        rest = [Path(theme).name]
    # Collapse a single-file leaf regardless of its source filename suffix.
    if len(rest) >= 2 and rest[-2] == rest[-1]:
        rest.pop(-2)
    return 'Mathmap/题型/按题型分类/' + theme + '/' + '/'.join(rest) + '.md'


def rebase_links(markdown: str, old: str, new: str, mapping: dict[str, str], vault: Path) -> str:
    old_parent = (vault / old).parent
    new_parent = (vault / new).parent
    def replace(match):
        raw = match[2]
        if urlsplit(raw).scheme or raw.startswith('#'):
            return match[0]
        pathname, separator, fragment = unquote(raw).partition('#')
        target = (old_parent / pathname).resolve()
        if not target.is_relative_to(vault / 'Mathmap'):
            return match[0]
        relative = target.relative_to(vault).as_posix()
        revised = mapping.get(relative, relative)
        if old == new and revised == relative:
            return match[0]
        href = quote(os.path.relpath(vault / revised, new_parent).replace(os.sep, '/'), safe='/.-_#')
        return match[1] + href + (('#' + quote(fragment, safe='-_.')) if separator else '') + match[3]
    return LINK.sub(replace, markdown)


def walk_paths(value, mapping):
    if isinstance(value, dict):
        return {key: walk_paths(item, mapping) for key, item in value.items()}
    if isinstance(value, list):
        return [walk_paths(item, mapping) for item in value]
    if isinstance(value, str):
        return mapping.get(value, value)
    return value


def plan(vault: Path) -> dict:
    root = vault / 'Mathmap'
    state_path = root / '.mathmap-linker/import-registry.json'
    state_raw = state_path.read_bytes()
    state = json.loads(state_raw)
    published = [json.loads((root / f'.mathmap-linker/sources/{sid}.json').read_bytes())
                 for sid in SELECTED]
    if all(record.get('unified_type_migration', {}).get('version') == 1 for record in published):
        return {'mapping': {}, 'changes': {}, 'state': state,
                'registry_sha256': sha256_bytes(state_raw), 'sources': SELECTED,
                'merged_pages': 0, 'collapsed_leaves': 0}
    if any(record.get('unified_type_migration') for record in published):
        raise ValueError('Only some selected sources have a unified type projection')
    old_to_new, contributions, records = {}, defaultdict(list), {}
    for sid in SELECTED:
        record_path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
        record = json.loads((vault / record_path).read_bytes())
        records[sid] = record
        for paths in record['organization_targets'].values():
            for old in paths:
                if '/题型/按题型分类/' not in old:
                    continue
                if old in old_to_new:
                    continue
                path = vault / old
                raw = path.read_bytes()
                if state['files'].get(old) != sha256_bytes(raw) or state['owners'].get(old) != [sid]:
                    raise ValueError(f'Source view changed or shared: {old}')
                props = properties(raw.decode())
                new = destination(props['source_file'])
                old_to_new[old] = new
                contributions[new].append((sid, old, raw.decode(), props))
    if len(old_to_new) != 899:
        raise ValueError(f'Unexpected source view count: {len(old_to_new)}')
    type_root = Path('Mathmap/题型/按题型分类')
    folded = 0
    while True:
        destinations = {Path(path) for path in old_to_new.values()}
        change = None
        for page in sorted(destinations):
            directory = page.parent
            if directory.parent == type_root or directory == type_root:
                continue
            contained = [other for other in destinations if other.is_relative_to(directory)]
            if contained != [page]:
                continue
            generic = {'刷速度', '刷能力', '刷难关', '刷素养', '刷综合', '刷基础', '刷提升', '刷易错'}
            preferred = directory.parent / page.name
            if (page.stem in generic or preferred in destinations
                    or directory.name.startswith(page.stem) and len(directory.name) > len(page.stem) + 3):
                preferred = directory.parent / (directory.name + '.md')
            change = (page.as_posix(), preferred.as_posix())
            break
        if change is None:
            break
        old_path, new_path = change
        old_to_new = {old: new_path if dest == old_path else dest for old, dest in old_to_new.items()}
        folded += 1
    if folded:
        remapped = defaultdict(list)
        for entries in contributions.values():
            for sid, old, raw, props in entries:
                remapped[old_to_new[old]].append((sid, old, raw, props))
        contributions = remapped
    for new in contributions:
        if new not in old_to_new and (vault / new).exists():
            raise ValueError(f'Unified destination already exists: {new}')
    changes = {}
    for new, entries in contributions.items():
        source_keys = defaultdict(list)
        ids = []
        sections = []
        for sid, old, markdown, props in entries:
            source_keys[sid].append(props['source_organizer_key'])
            ids.extend(props.get('member_atom_ids', []))
            visible = body(markdown)
            visible = re.sub(r'^#[^\n]*\n*', '', visible, count=1).strip()
            visible = rebase_links(visible, old, new, old_to_new, vault)
            sections.append(f"## {props['source']}\n\n" + visible)
        name = Path(new).stem
        meta = {'id': 'type-' + sha256_bytes(new.encode())[:16], 'node_type': 'organizer',
                'view': 'question_type', 'classification_dimension': 'question_type',
                'source_ids': sorted(source_keys), 'source_organizer_keys': dict(source_keys),
                'source_order_preserved': True, 'member_atom_ids': list(dict.fromkeys(ids))}
        changes[new] = (frontmatter(meta) + '# ' + name + '\n\n' + '\n\n'.join(sections) + '\n').encode()
    # Repoint ordinary generated pages to the shared view.  Resolve Markdown
    # paths rather than replacing textual labels or source wording.
    for old, digest in state['files'].items():
        if old in old_to_new or old.endswith('exercise-number-ledger.json'):
            continue
        path = vault / old
        if not path.is_file():
            continue
        if path.suffix == '.md':
            raw = path.read_bytes()
            if b'%E9%A2%98%E5%9E%8B' not in raw and b'/%E5%BF%85%E5%88%B7%E9%A2%98' not in raw and '必刷题-'.encode() not in raw:
                continue
            edited = rebase_links(raw.decode(), old, old, old_to_new, vault).encode()
            if edited != raw:
                if sha256_bytes(raw) != digest:
                    raise ValueError(f'Edited backlink target: {old}')
                changes[old] = edited
        elif path.suffix in {'.canvas', '.json'} and '/.mathmap-linker/sources/' not in old:
            raw = path.read_bytes()
            if any(key.encode() in raw for key in old_to_new):
                if sha256_bytes(raw) != digest:
                    raise ValueError(f'Edited structured backlink: {old}')
                edited = raw.decode()
                for previous, revised in old_to_new.items():
                    edited = edited.replace(previous, revised)
                changes[old] = edited.encode()
    for sid, record in records.items():
        record_path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
        record = walk_paths(record, old_to_new)
        record['unified_type_migration'] = {'version': 1, 'public_root': INDEX,
             'source_view_count': sum(1 for old in old_to_new if sid in state['owners'][old])}
        changes[record_path] = json_bytes(record)
    # The merged page has every contributing source as an owner.
    for old, new in old_to_new.items():
        state['owners'].setdefault(new, [])
        state['owners'][new] = sorted(set(state['owners'][new]) | set(state['owners'][old]))
        state['owners'].pop(old)
        state['files'].pop(old)
    for path, raw in changes.items():
        state['files'][path] = sha256_bytes(raw)
    # Any unregistered public reference needs manual review before retirement.
    stranded = []
    for path in root.rglob('*'):
        if not path.is_file() or path.suffix not in {'.md', '.canvas', '.json'}:
            continue
        relative = path.relative_to(vault).as_posix()
        if (relative in state['files'] or relative in old_to_new
                or relative == 'Mathmap/.mathmap-linker/import-registry.json'
                or '/.mathmap-linker/backups/' in relative):
            continue
        raw = path.read_bytes()
        if any(old.encode() in raw for old in old_to_new):
            stranded.append(relative)
    if stranded:
        raise ValueError('Unregistered references to source views: ' + repr(stranded[:20]))
    return {'mapping': old_to_new, 'changes': changes, 'state': state,
            'registry_sha256': sha256_bytes(state_raw), 'sources': SELECTED,
            'merged_pages': sum(len(v) > 1 for v in contributions.values()),
            'collapsed_leaves': folded}


def apply(vault: Path, proposal: dict):
    root = vault / 'Mathmap'
    state_path = root / '.mathmap-linker/import-registry.json'
    if sha256_bytes(state_path.read_bytes()) != proposal['registry_sha256']:
        raise RuntimeError('Registry changed after planning')
    baseline = {sid: {json.dumps(error, ensure_ascii=False, sort_keys=True)
                      for error in audit(vault, sid)['errors']} for sid in SELECTED}
    backup = root / '.mathmap-linker/backups' / ('unified-types-' + _run_id())
    originals = {}
    for relative in sorted(set(proposal['changes']) | set(proposal['mapping'])):
        path = vault / relative
        originals[relative] = path.read_bytes() if path.is_file() else None
        if path.is_file():
            saved = backup / path.relative_to(root)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, saved)
    _atomic_write_bytes(backup / 'import-registry.json', state_path.read_bytes())
    _atomic_write_bytes(backup / 'plan.json', json_bytes({'source_views': len(proposal['mapping']),
        'merged_pages': proposal['merged_pages'], 'changed_files': len(proposal['changes'])}))
    try:
        for relative, raw in proposal['changes'].items():
            path = vault / relative
            current = path.read_bytes() if path.is_file() else None
            if current != originals[relative]:
                raise RuntimeError(f'Target changed after backup: {relative}')
            _atomic_write_bytes(path, raw)
        for relative in proposal['mapping']:
            if relative in proposal['changes']:
                continue
            path = vault / relative
            if path.read_bytes() != originals[relative]:
                raise RuntimeError(f'Old view changed after backup: {relative}')
            path.unlink()
        _atomic_write_bytes(state_path, json_bytes(proposal['state']))
        failures = {}
        for sid in SELECTED:
            extra = [e for e in audit(vault, sid)['errors']
                     if json.dumps(e, ensure_ascii=False, sort_keys=True) not in baseline[sid]]
            if extra:
                failures[sid] = extra[:15]
        if failures:
            raise RuntimeError('Unified view audit failed: ' + json.dumps(failures, ensure_ascii=False))
    except BaseException:
        for relative, raw in originals.items():
            path = vault / relative
            if raw is None:
                if path.is_file():
                    path.unlink()
            else:
                _atomic_write_bytes(path, raw)
        _atomic_write_bytes(state_path, (backup / 'import-registry.json').read_bytes())
        raise
    for sid in SELECTED:
        source_root = root / '题型/按题型分类' / records_name(sid)
        if source_root.exists():
            for folder in sorted((p for p in source_root.rglob('*') if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
                if not any(folder.iterdir()):
                    folder.rmdir()
            if not any(source_root.iterdir()):
                source_root.rmdir()
    return backup


def records_name(sid: str) -> str:
    edition, volume = sid.removeprefix('gaozhong-bishuati-').split('-', 1)
    return {'b1': '必刷题-必修第一册', 'x1': '必刷题-选择性必修第一册',
            'x2': '必刷题-选择性必修第二册'}[volume] + '-' + edition


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--vault', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    proposal = plan(args.vault.resolve())
    print(json.dumps({'source_views': len(proposal['mapping']),
                      'unified_pages': len(set(proposal['mapping'].values())),
                      'merged_pages': proposal['merged_pages'],
                      'collapsed_leaves': proposal['collapsed_leaves'],
                      'changed_files': len(proposal['changes'])}, ensure_ascii=False))
    if args.apply and proposal['mapping']:
        print('backup:', apply(args.vault.resolve(), proposal))


if __name__ == '__main__':
    main()
