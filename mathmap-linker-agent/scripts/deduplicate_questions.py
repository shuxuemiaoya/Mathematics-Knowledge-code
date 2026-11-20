#!/usr/bin/env python3
"""Reviewed, transactional consolidation of identical published Q atoms.

The source archives and independent answer atoms are never removed.  The public
Q page keeps every answer, classification, knowledge link and source label.
Only files already registered and hash-clean may be changed.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path

from atom_contract import clean_question_stem
from audit_book_import import audit
from import_book_graph import body, frontmatter, json_bytes
from link_to_mathmap import _atomic_write_bytes, _run_id
from mathmap_registry import sha256_bytes
from question_identity import signature


SOURCES = {
    'gaozhong-bishuati-2026-b1', 'gaozhong-bishuati-2026-x1',
    'gaozhong-bishuati-2026-x2', 'gaozhong-bishuati-2027-b1',
    'gaozhong-bishuati-2027-x1', 'mst-conics-2026',
}
FIELDS = ('chapter_classifications', 'question_type_classifications',
          'answer_ids', 'knowledge_points', 'knowledge_point_scopes', '相关知识点', '来源')
ANSWER_EMBED = re.compile(r'^!\[\]\([^\n]*A\d{12}\.md\)\s*$', re.M)


def properties(markdown: str) -> dict:
    if not markdown.startswith('---\n'):
        raise ValueError('Question lacks frontmatter')
    block = markdown.split('---\n', 2)[1]
    return {key: json.loads(value) for key, value in
            (line.split(': ', 1) for line in block.splitlines() if ': ' in line)}


def merge_question(markdowns: list[str]) -> bytes:
    props = properties(markdowns[0])
    for field in FIELDS:
        props[field] = list(dict.fromkeys(value for markdown in markdowns
                                          for value in properties(markdown).get(field, [])))
    legacy_labels = [part.strip() for markdown in markdowns
                     for line in markdown.splitlines() if line.startswith('> 来源：')
                     for part in line.removeprefix('> 来源：').split('；') if part.strip()]
    if legacy_labels:
        props['来源'] = list(dict.fromkeys(props.get('来源', []) + legacy_labels))
    props['solution_status'] = 'provided' if props['answer_ids'] else 'not-in-source'
    visible = clean_question_stem(body(markdowns[0]))
    answers = list(dict.fromkeys(match.group(0).strip() for markdown in markdowns
                                  for match in ANSWER_EMBED.finditer(markdown)))
    result = frontmatter(props) + visible + '\n'
    if answers:
        result += '\n' + '\n\n'.join(answers) + '\n'
    return result.encode()


def plan(vault: Path) -> dict:
    root = vault / 'Mathmap'
    registry_path = root / '.mathmap-linker/import-registry.json'
    registry_raw = registry_path.read_bytes()
    state = json.loads(registry_raw)
    groups = defaultdict(list)
    for path in sorted((root / '习题').glob('Q*.md')):
        relative = path.relative_to(vault).as_posix()
        if relative == 'Mathmap/.mathmap-linker/import-registry.json':
            continue
        raw = path.read_bytes()
        digest = signature(raw.decode(), path)
        if digest:
            groups[digest].append(relative)
    clusters = [paths for paths in groups.values() if len(paths) > 1]
    clusters.sort(key=lambda paths: min(paths))
    aliases = {}
    affected = set()
    merged = {}
    for paths in clusters:
        for relative in paths:
            raw = (vault / relative).read_bytes()
            if state['files'].get(relative) != sha256_bytes(raw):
                raise ValueError(f'Unregistered or edited duplicate Q atom: {relative}')
        if not set().union(*(state['owners'].get(path, []) for path in paths)) <= SOURCES:
            raise ValueError(f'Duplicate outside selected sources: {paths}')
        paths.sort(key=lambda path: int(Path(path).stem[1:]))
        canonical = paths[0]
        affected.update(*(state['owners'][path] for path in paths))
        merged[canonical] = merge_question([(vault / path).read_text() for path in paths])
        for path in paths[1:]:
            aliases[Path(path).stem] = Path(canonical).stem
    if not aliases:
        return {'groups': 0, 'aliases': {}, 'changes': {}, 'delete': [], 'state': state,
                'registry_sha256': sha256_bytes(registry_raw), 'affected': []}
    changes = {}
    # Rewrite every registered reference, including source navigation and
    # Canvas links.  Unknown files are never rewritten without ownership.
    for relative, digest in state['files'].items():
        if relative in {f'Mathmap/习题/{old}.md' for old in aliases}:
            continue
        path = vault / relative
        if path.suffix not in {'.md', '.canvas', '.json'} or relative.endswith('exercise-number-ledger.json'):
            continue
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if not any(old.encode() in raw for old in aliases):
            continue
        if sha256_bytes(raw) != digest:
            raise ValueError(f'Registered target changed: {relative}')
        edited = raw.decode()
        for old, new in aliases.items():
            edited = edited.replace(old, new)
        if edited.encode() != raw:
            changes[relative] = edited.encode()
    for canonical, raw in merged.items():
        changes[canonical] = raw
    # The source record is a frozen, auditable snapshot after this migration.
    for sid in affected:
        relative = f'Mathmap/.mathmap-linker/sources/{sid}.json'
        record = json.loads(changes.get(relative, (vault / relative).read_bytes()))
        original = json.loads((vault / relative).read_bytes())
        owned_aliases = {}
        for group, unit in record['units'].items():
            old = original['units'][group].get('id')
            if old in aliases and unit['kind'] == 'question':
                unit['dedup_alias_of'] = aliases[old]
                owned_aliases[old] = aliases[old]
        record['question_dedup'] = {'version': 1, 'aliases': owned_aliases,
                                    'normalization': 'exact-stem-and-image-sha256/v1'}
        changes[relative] = json_bytes(record)
    ledger_path = 'Mathmap/.mathmap-linker/exercise-number-ledger.json'
    ledger = json.loads((vault / ledger_path).read_bytes())
    for row in ledger['assignments'].values():
        if row['kind'] == 'question' and row['id'] in aliases:
            row['status'] = 'retired'
    changes[ledger_path] = json_bytes(ledger)
    # A shared Q page is owned by each contributing source.  Retired atom
    # paths are removed only after every reference has been redirected.
    for old, new in aliases.items():
        old_path, new_path = f'Mathmap/习题/{old}.md', f'Mathmap/习题/{new}.md'
        state['owners'][new_path] = sorted(set(state['owners'][new_path]) | set(state['owners'][old_path]))
        state['owners'].pop(old_path)
        state['files'].pop(old_path)
    for path, raw in changes.items():
        state['files'][path] = sha256_bytes(raw)
    # Refuse to strand a link in an unregistered public note.
    unregistered = []
    for path in root.rglob('*'):
        if (not path.is_file() or path.suffix not in {'.md', '.canvas', '.json'}
                or '.mathmap-linker/backups/' in path.as_posix()):
            continue
        relative = path.relative_to(vault).as_posix()
        if relative == 'Mathmap/.mathmap-linker/import-registry.json':
            continue
        if relative in state['files'] or relative in {f'Mathmap/习题/{old}.md' for old in aliases}:
            continue
        raw = path.read_bytes()
        if any(old.encode() in raw for old in aliases):
            unregistered.append(relative)
    if unregistered:
        raise ValueError('Unregistered pages reference retired questions: ' + repr(unregistered[:20]))
    return {'groups': len(clusters), 'aliases': aliases, 'changes': changes,
            'delete': [f'Mathmap/习题/{old}.md' for old in aliases],
            'state': state, 'registry_sha256': sha256_bytes(registry_raw),
            'affected': sorted(affected)}


def apply(vault: Path, proposal: dict):
    root = vault / 'Mathmap'
    state_path = root / '.mathmap-linker/import-registry.json'
    if sha256_bytes(state_path.read_bytes()) != proposal['registry_sha256']:
        raise RuntimeError('Registry changed after planning')
    baseline_errors = {sid: {json.dumps(error, ensure_ascii=False, sort_keys=True)
                             for error in audit(vault, sid)['errors']}
                       for sid in proposal['affected']}
    backup = root / '.mathmap-linker/backups' / ('question-dedup-' + _run_id())
    original = {}
    for relative in sorted(set(proposal['changes']) | set(proposal['delete'])):
        path = vault / relative
        raw = path.read_bytes()
        original[relative] = raw
        saved = backup / path.relative_to(root)
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, saved)
    _atomic_write_bytes(backup / 'import-registry.json', state_path.read_bytes())
    _atomic_write_bytes(backup / 'plan.json', json_bytes({k: v for k, v in proposal.items()
                        if k not in {'changes', 'state'}}))
    try:
        for relative, raw in proposal['changes'].items():
            if (vault / relative).read_bytes() != original[relative]:
                raise RuntimeError(f'Target changed after backup: {relative}')
            _atomic_write_bytes(vault / relative, raw)
        for relative in proposal['delete']:
            if (vault / relative).read_bytes() != original[relative]:
                raise RuntimeError(f'Target changed after backup: {relative}')
            (vault / relative).unlink()
        _atomic_write_bytes(state_path, json_bytes(proposal['state']))
        failures = {}
        for sid in proposal['affected']:
            result = audit(vault, sid)
            added = [error for error in result['errors']
                     if json.dumps(error, ensure_ascii=False, sort_keys=True)
                     not in baseline_errors[sid]]
            if added:
                failures[sid] = added[:15]
        if failures:
            raise RuntimeError('Post-migration audit failed: ' + json.dumps(failures, ensure_ascii=False))
    except BaseException:
        for relative, raw in original.items():
            _atomic_write_bytes(vault / relative, raw)
        _atomic_write_bytes(state_path, (backup / 'import-registry.json').read_bytes())
        raise
    return backup


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--vault', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    proposal = plan(args.vault.resolve())
    print(json.dumps({'groups': proposal['groups'], 'retired_questions': len(proposal['aliases']),
                      'changed_files': len(proposal['changes']), 'sources': proposal['affected']}, ensure_ascii=False))
    if args.apply and proposal['aliases']:
        print('backup:', apply(args.vault.resolve(), proposal))


if __name__ == '__main__':
    main()
