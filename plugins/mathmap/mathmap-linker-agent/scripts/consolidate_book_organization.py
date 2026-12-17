#!/usr/bin/env python3
"""Merge pure knowledge navigation into complete, source-ordered book pages."""
from __future__ import annotations

import argparse
import copy
import json
import re
import zipfile
from pathlib import Path

from book_organization import build, render, rewrite, navigation_only
from link_to_mathmap import _atomic_write_bytes
from mathmap_registry import sha256_bytes as sha
from organization_presentation import props
from refine_knowledge import property_set
from repair_lesson_presentation import packed, sealed
from source_inventory import local_path
import knowledge_contributions as contributions


REGISTRY = 'Mathmap/.mathmap-linker/import-registry.json'


def plan(vault):
    vault = Path(vault).resolve()
    expected, original, notes, canvases = {}, {}, {}, {}

    def read(name):
        path = local_path(vault, name)
        raw = path.read_bytes() if path.is_file() else None
        expected[name] = sha(raw) if raw is not None else None
        original[name] = raw
        return raw

    state = json.loads(read(REGISTRY))
    records, old_records, graphs = {}, {}, {}
    for path in sorted((vault / 'Mathmap/.mathmap-linker/sources').glob('*.json')):
        record = json.loads(read(path.relative_to(vault).as_posix()))
        records[path.stem] = record
        old_records[path.stem] = copy.deepcopy(record)
        if record['review'].get('source_format') != 'exercise-tree':
            archive = f'Mathmap/.mathmap-linker/source-archives/{path.stem}.zip'
            raw = read(archive)
            if state['files'].get(archive) != sha(raw):
                raise ValueError('Source archive differs from its registry: ' + archive)
            with zipfile.ZipFile(vault / archive) as z:
                graph_raw = z.read('book-graph.json')
            if sha(graph_raw) != record['input_inventory']['book-graph.json']:
                raise ValueError('Frozen book graph changed: ' + path.stem)
            graphs[path.stem] = json.loads(graph_raw)
    for folder in (vault / 'Mathmap').iterdir():
        if folder.name.startswith('.'):
            continue
        for path in folder.rglob('*') if folder.is_dir() else [folder]:
            if not path.is_file() or path.suffix not in {'.md', '.canvas'}:
                continue
            name = path.relative_to(vault).as_posix()
            raw = read(name)
            if path.suffix == '.md':
                notes[name] = raw.decode('utf-8-sig')
            else:
                canvases[name] = json.loads(raw)
    structures, redirects, retirements, outputs = {}, {}, {}, {}
    for sid, graph in graphs.items():
        data = build(records[sid], graph, notes)
        structures[sid] = data
        redirects.update(data['redirects'])
        for name, target in data['redirects'].items():
            if name not in notes:
                continue
            if (not name.startswith('Mathmap/知识串联/') or not navigation_only(notes[name])
                    or props(notes[name]).get('source_id') != sid
                    or set(state['owners'].get(name, [])) - {sid}):
                raise ValueError('Only source-owned pure navigation may be retired: ' + name)
            retirements[name] = {**target, 'sha256': expected[name], 'source_id': sid}
        owner = data['destination']
        if owner not in original:
            read(owner)
        page = render(data, notes.get(owner))
        page = property_set(page, 'organization_contract', 'complete-book/v1')
        if original.get(owner) != page.encode():
            outputs[owner] = page
        state.setdefault('owners', {}).setdefault(owner, [])
        if sid not in state['owners'][owner]:
            state['owners'][owner].append(sid)
    for name, text in notes.items():
        if name in retirements:
            continue
        revised = rewrite(outputs.get(name, text), name, redirects)
        if revised != text:
            outputs[name] = revised

    def canvas_value(value, owner):
        if isinstance(value, list):
            return [canvas_value(item, owner) for item in value]
        if not isinstance(value, dict):
            return value
        result = {k: canvas_value(v, owner) for k, v in value.items()}
        for field in ('file', 'mathmap_file'):
            target = value.get(field)
            target = target.partition('#')[0] if isinstance(target, str) else None
            if target in redirects:
                result[field] = redirects[target]['destination']
                result['subpath'] = '#' + redirects[target]['anchor']
        if isinstance(value.get('text'), str):
            result['text'] = rewrite(value['text'], owner, redirects)
        return result

    canvas_changes = 0
    for name, value in canvases.items():
        revised = canvas_value(value, name)
        if revised != value:
            outputs[name] = packed(revised).decode()
            canvas_changes += 1
    for registry_name in ('canvas-registry.json', 'source-canvas-registry.json'):
        name = 'Mathmap/.mathmap-linker/' + registry_name
        raw = read(name)
        if raw is None:
            continue
        metadata = json.loads(raw)
        for canvas in metadata.get('files', {}):
            if canvas in outputs and metadata['files'][canvas] == expected.get(canvas):
                metadata['files'][canvas] = sha(outputs[canvas].encode())
        for canvas, baseline in metadata.get('generated', {}).items():
            metadata['generated'][canvas] = canvas_value(baseline, canvas)
        if metadata != json.loads(raw):
            outputs[name] = packed(metadata).decode()
    # Keep immutable knowledge/source bases and prior patch coordinates intact.
    # Active references are projected after the original base/patch verification.
    contribution_name = 'Mathmap/' + contributions.STATE
    raw = read(contribution_name)
    if raw:
        data = json.loads(raw)
        for owner, page in data['pages'].items():
            used = set()
            rendered = contributions.render(page)
            revised = rewrite(rendered.decode(), owner, redirects, used)
            if revised.encode() != rendered:
                page.setdefault('reference_redirects', {}).update({p: redirects[p] for p in used})
                page['reference_owner'] = owner
                page['rendered_sha256'] = sha(contributions.render(page))
                if original.get(owner) == rendered:
                    if contributions.render(page).decode() != outputs.get(owner, notes.get(owner)):
                        raise ValueError('Managed contribution reference projection differs: ' + owner)
        if data != json.loads(raw):
            outputs[contribution_name] = packed(data).decode()
    for sid, record in records.items():
        if sid in structures:
            data = structures[sid]
            previous = record.get('book_organization', {})
            retired = {**previous.get('retired', {}),
                       **{p: r for p, r in retirements.items() if r['source_id'] == sid}}
            record['book_organization'] = {'version': 1, 'structure': data,
                'source_graph_sha256': record['input_inventory']['book-graph.json'], 'retired': retired,
                'review': 'Pure source navigation and declared source indexes are merged into the full book tree; substantive lessons and atoms retain their boundaries.'}
        for item in record['coverage'].values():
            if 'destinations' in item:
                targets = item['destinations']
                item['destinations'] = list(dict.fromkeys(redirects[p]['destination'] if p in redirects else p for p in targets))
                anchors = [redirects[p]['anchor'] for p in targets if p in redirects]
                if anchors:
                    item['book_anchors'] = list(dict.fromkeys(anchors))
            if item.get('destination') in redirects:
                target = redirects[item['destination']]
                item['destination'], item['book_anchor'] = target['destination'], target['anchor']
        for key, paths in record.get('source_node_targets', {}).items():
            record['source_node_targets'][key] = list(dict.fromkeys(
                redirects[p]['destination'] if p in redirects else p for p in paths))
        for unit in record['units'].values():
            if unit['destination'] in retirements:
                raise ValueError('Substantive atom cannot be retired by organization consolidation')
        for overlay in ('organization_presentation', 'lesson_presentation'):
            pages = record.get(overlay, {}).get('pages', {})
            for name in list(pages):
                if name in retirements:
                    del pages[name]
                elif name in outputs and pages[name].get('sha256') == expected[name]:
                    pages[name]['sha256'] = sha(outputs[name].encode())
        canvas_pages = record.get('canvas_links', {}).get('pages', {})
        for name in list(canvas_pages):
            if name in retirements:
                del canvas_pages[name]
        for page in record.get('knowledge_refinement', {}).get('pages', {}).values():
            name = page['destination']
            if name in outputs and original.get(name) == page.get('markdown', '').encode():
                page['markdown'] = outputs[name]
                page['sha256'] = sha(outputs[name].encode())
    for name in retirements:
        state['files'].pop(name, None)
        state['owners'].pop(name, None)
    for name, text in list(outputs.items()):
        if not name.endswith(('.md', '.canvas')):
            continue
        for sid in state['owners'].get(name, []):
            if sid in records:
                records[sid].setdefault('book_reference_updates', {})[name] = sha(text.encode())
    for sid, record in records.items():
        if record != old_records[sid]:
            outputs[f'Mathmap/.mathmap-linker/sources/{sid}.json'] = packed(record).decode()
    # Source record bytes changed through navigation/reference bookkeeping;
    # keep the knowledge Canvas proof current without regenerating its layout.
    canvas_registry = 'Mathmap/.mathmap-linker/canvas-registry.json'
    if original.get(canvas_registry) is not None:
        metadata = json.loads(outputs.get(canvas_registry, original[canvas_registry].decode()))
        for sid, info in metadata.get('sources', {}).items():
            record_name = f'Mathmap/.mathmap-linker/sources/{sid}.json'
            if sid in records and 'source_record_sha256' in info:
                record_raw = outputs[record_name].encode() if record_name in outputs else original[record_name]
                info['source_record_sha256'] = sha(record_raw)
        if metadata != json.loads(original[canvas_registry]):
            outputs[canvas_registry] = packed(metadata).decode()
    for name, text in outputs.items():
        state['files'][name] = sha(text.encode())
    if outputs or retirements:
        outputs[REGISTRY] = packed(state).decode()
    # Every moved meaningful link remains directly available in the book. New
    # pages never point through a file being retired in this same plan.
    for data in structures.values():
        for node in [*data['nodes'].values(), *data['indexes']]:
            for item in node['members']:
                if item['destination'] in retirements or item['destination'] not in notes:
                    raise ValueError('Book member is not a substantive current file: ' + item['destination'])
    return sealed({'kind': 'book-organization-plan', 'version': 1, 'expected': expected,
        'writes': outputs, 'retirements': retirements, 'structures': structures,
        'summary': {'books': len(structures), 'source_organizers': sum(len(d['nodes']) for d in structures.values()),
            'retired_navigation_files': len(retirements),
            'retained_lesson_units': sum(props(t).get('organizer_role') == 'lesson-unit' for t in notes.values()),
            'updated_files': len(outputs), 'canvas_reference_updates': canvas_changes}})


def apply(vault, proposal, backup):
    vault, backup = Path(vault).resolve(), Path(backup).resolve()
    if sealed(proposal) != proposal or plan(vault) != proposal:
        raise ValueError('Book organization plan is stale or forged')
    if not proposal['writes'] and not proposal['retirements']:
        return
    backup.mkdir(parents=True, exist_ok=False)
    (backup / 'plan.json').write_bytes(packed(proposal))
    previous = {}
    for name in [*proposal['writes'], *proposal['retirements']]:
        path = local_path(vault, name)
        previous[name] = path.read_bytes() if path.is_file() else None
        if previous[name] is not None:
            saved = backup / name
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(previous[name])
    for name, digest in proposal['expected'].items():
        path = local_path(vault, name)
        if (sha(path.read_bytes()) if path.is_file() else None) != digest:
            raise ValueError('Book organization dependency changed: ' + name)
    changed = []
    try:
        # Register last, after new book bodies and reference updates are durable.
        names = [p for p in proposal['writes'] if p != REGISTRY] + list(proposal['retirements']) + [REGISTRY]
        for name in names:
            path = local_path(vault, name)
            if (path.read_bytes() if path.is_file() else None) != previous[name]:
                raise ValueError('Book target changed during apply: ' + name)
            if name in proposal['retirements']:
                if not name.startswith('Mathmap/知识串联/'):
                    raise ValueError('Retirement is outside the reviewed knowledge-navigation scope')
                path.unlink()
            else:
                _atomic_write_bytes(path, proposal['writes'][name].encode())
            changed.append(name)
    except Exception:
        for name in reversed(changed):
            path = local_path(vault, name)
            own = None if name in proposal['retirements'] else proposal['writes'][name].encode()
            if (path.read_bytes() if path.is_file() else None) == own:
                if previous[name] is None:
                    path.unlink()
                else:
                    _atomic_write_bytes(path, previous[name])
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'apply'])
    parser.add_argument('vault', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--backup', type=Path)
    args = parser.parse_args()
    proposal = plan(args.vault) if args.command == 'plan' else json.loads(args.plan.read_bytes())
    if args.command == 'apply':
        apply(args.vault, proposal, args.backup)
    else:
        args.out.write_bytes(packed(proposal))
    print(json.dumps(proposal['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
