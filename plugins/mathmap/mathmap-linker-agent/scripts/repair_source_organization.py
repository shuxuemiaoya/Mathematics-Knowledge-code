#!/usr/bin/env python3
"""Plan/apply navigation metadata and intact source exercise-page migration."""
from __future__ import annotations

import argparse
import copy
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path

from import_book_graph import body, frontmatter, link
from integrate_sources import _markdown_destination
from link_to_mathmap import _atomic_write_bytes
from mathmap_registry import sha256_bytes as sha
from organization_presentation import (props, target_path, embed, metadata_navigation,
    clean_type_page, exercise_roots, render_source_page, map_links)
from refine_knowledge import property_set
from repair_lesson_presentation import packed, sealed
from source_inventory import local_path
import knowledge_contributions as contributions


REGISTRY = 'Mathmap/.mathmap-linker/import-registry.json'
BEGIN = '<!-- BEGIN mathmap-source-exercise-pages -->'
END = '<!-- END mathmap-source-exercise-pages -->'


def without_questions(text, owner, questions):
    def replace(match):
        raw, _ = _markdown_destination(match[2])
        return '' if target_path(owner, raw) in questions else match[0]
    return re.sub(r'(?m)^- [ \t]*\n', '', map_links(text, replace))


def source_projection(nodes, originals, units, indexes, system, sid, label, additional=None):
    """Copy whole exercise organizers; keep existing directories and entrances."""
    roots, pure = exercise_roots(nodes)
    for key, decision in (additional or {}).items():
        if (key not in nodes or nodes[key]['layer'] != 'organizer' or decision.get('review_method') != 'llm'
                or not decision.get('reason') or decision.get('sha256') != sha(originals[nodes[key]['filename']])):
            raise ValueError('Additional whole source exercise page needs current model evidence')
        pure.add(key)
    questions = defaultdict(list)
    other_files = defaultdict(list)
    for unit in units.values():
        if unit['kind'] == 'question':
            for filename in unit['sources']:
                if unit['destination'] not in questions[filename]:
                    questions[filename].append(unit['destination'])
        elif unit['kind'] in {'knowledge', 'problem', 'concept_formula'}:
            for filename in unit['sources']:
                if unit['destination'] not in other_files[filename]:
                    other_files[filename].append(unit['destination'])
    paths, mounts = {}, defaultdict(list)
    for key in pure:
        cursor = key
        while cursor not in indexes and cursor:
            cursor = nodes[cursor].get('parent_key')
        if not cursor:
            raise ValueError('Source exercise group has no existing directory entrance: ' + key)
        destination = (Path(indexes[cursor]).parent / Path(nodes[key]['filename']).name).as_posix()
        if key in indexes and Path(indexes[key]).name != Path(destination).name:
            raise ValueError('Existing exercise page basename needs an explicit path migration')
        paths[key] = destination
        if key not in indexes:
            mounts[cursor].append(key)
    if len(set(paths.values())) != len(paths):
        raise ValueError('Original exercise filenames collide in the existing directories')
    organizer_paths = {nodes[k]['filename']: p for k, p in paths.items()}
    outputs, evidence = {}, {}
    for key, destination in paths.items():
        node = nodes[key]
        metadata = {'id': f'{sid}:{key}:question', 'node_type': 'organizer', 'view': 'question',
            'source_id': sid, 'system_id': sid, 'source': label, 'title': node['title'],
            'source_file': node['filename'], 'source_organizer_key': key,
            'parent_source_key': node.get('parent_key'), 'source_children': node.get('children', []),
            'organizer_role': 'source-exercise-page', 'source_order_preserved': True,
            'classification_dimension': 'source_group'}
        source_text = body(originals[node['filename']].decode('utf-8-sig'))
        rendered = render_source_page({'destination': destination, 'source_file': node['filename']},
                                      source_text, nodes, questions, organizer_paths,
                                      other_files if key in (additional or {}) else None)
        outputs[destination] = frontmatter(metadata) + rendered.rstrip() + '\n'
        evidence[key] = {'destination': destination, 'source_file': node['filename'],
                         'source_file_sha256': sha(originals[node['filename']])}
    return outputs, evidence, mounts


def project_import(importer):
    """Default compiler policy for new imports; published imports replay reviews."""
    questions = {u['destination'] for u in importer.units.values() if u['kind'] == 'question'}
    if not importer.exercise_tree:
        indexes = {k: p for (k, view), p in importer.views.items() if view == 'question'}
        pages, evidence, mounts = source_projection(importer.nodes, importer.inputs,
            importer.units, indexes, importer.system, importer.sid, importer.label,
            importer.review.get('exercise_page_review'))
        for key, name in indexes.items():
            if name in pages:
                continue
            text = without_questions(clean_type_page(importer.outputs[name].decode(), name, questions), name, questions)
            text = property_set(text, 'organizer_role', 'source-exercise-index')
            text = property_set(text, 'member_atom_ids', [])
            ordered = sorted(mounts.get(key, []), key=lambda k: (
                importer.nodes[k].get('heading_ranges', [[0]])[0][0], importer.nodes[k]['filename']))
            if ordered:
                text = text.rstrip() + '\n\n' + '\n\n'.join(embed(name, evidence[k]['destination']) for k in ordered) + '\n'
            # Sources with no standalone exercise organizers keep their existing,
            # explicitly reviewed classroom-question membership.
            if not evidence or not body(text).removeprefix('# ' + importer.nodes[key]['title']).strip():
                text = clean_type_page(importer.outputs[name].decode(), name, questions)
                text = property_set(text, 'organizer_role', 'source-question-projection')
            else:
                importer.view_members[(key, 'question')] = [item for item in importer.view_members[(key, 'question')]
                    if item[0] not in questions]
                importer.view_members[(key, 'question')].extend(
                    (evidence[k]['destination'], importer.nodes[k]['title']) for k in ordered
                    if evidence[k]['destination'] not in {p for p, _ in importer.view_members[(key, 'question')]})
            importer.outputs[name] = text.encode()
        for key, row in evidence.items():
            name = row['destination']
            importer.views[(key, 'question')] = name
            importer.view_members[(key, 'question')] = [(u['destination'], u['title'])
                for u in importer.units.values() if u['kind'] == 'question'
                and any(p['node_key'] in importer.nodes[key]['children'] for p in u['pieces'])]
            item = importer.coverage[row['source_file']]
            item['destinations'] = list(dict.fromkeys(item.get('destinations', []) + [name]))
        importer.outputs.update({name: text.encode() for name, text in pages.items()})
    for name, raw in list(importer.outputs.items()):
        if not name.endswith('.md'):
            continue
        text = raw.decode()
        importer.outputs[name] = (clean_type_page(text, name, questions)
            if name.startswith(importer.output + '/题型/') else metadata_navigation(text, name)).encode()


def plan(vault, review=None):
    vault = Path(vault).resolve()
    review = review or {}
    expected, originals, outputs = {}, {}, {}

    def read(name):
        path = local_path(vault, name)
        raw = path.read_bytes() if path.is_file() else None
        expected[name] = sha(raw) if raw is not None else None
        originals[name] = raw
        return raw

    registry = json.loads(read(REGISTRY))
    records, old_records, archives, prior_registry_mismatches = {}, {}, {}, []
    for path in sorted((vault / 'Mathmap/.mathmap-linker/sources').glob('*.json')):
        name = path.relative_to(vault).as_posix()
        raw = read(name)
        if registry['files'].get(name) != sha(raw):
            # Freeze current user-maintained records. The migration only adds
            # presentation evidence; it does not revert unrelated record edits.
            prior_registry_mismatches.append(name)
        record = json.loads(raw)
        records[path.stem] = record
        old_records[path.stem] = copy.deepcopy(record)
        if record['review'].get('source_format') != 'exercise-tree':
            archive_name = f'Mathmap/.mathmap-linker/source-archives/{path.stem}.zip'
            read(archive_name)
            with zipfile.ZipFile(vault / archive_name) as archive:
                frozen = {n: archive.read(n) for n in archive.namelist()}
            if {n: sha(raw) for n, raw in frozen.items()} != record['input_inventory']:
                raise ValueError('Frozen source inventory changed: ' + path.stem)
            archives[path.stem] = frozen
    questions = {u['destination'] for r in records.values() for u in r['units'].values() if u['kind'] == 'question'}
    public = []
    for folder in (vault / 'Mathmap').iterdir():
        if folder.name.startswith('.'):
            continue
        public.extend(folder.rglob('*.md') if folder.is_dir() else [folder] if folder.suffix == '.md' else [])
    indexes = defaultdict(dict)
    managed_pages = {name for record in records.values()
                     for name in record.get('organization_presentation', {}).get('pages', {})}
    membership_pages = type_pages = 0
    for path in sorted(public):
        name = path.relative_to(vault).as_posix()
        raw = read(name)
        text = raw.decode('utf-8-sig')
        values = props(text)
        is_type = name.startswith('Mathmap/题型/')
        revised = clean_type_page(text, name, questions) if is_type else metadata_navigation(text, name)
        if name in managed_pages and revised.endswith('\n\n'):
            revised = revised.rstrip('\r\n') + '\n'
        if revised != text:
            outputs[name] = revised
            membership_pages += bool(re.search(r'^## (?:所属组织|相关练习组织（范围关联）)\s*$', text, re.M))
            type_pages += is_type
        if (name.startswith('Mathmap/题型/') and values.get('source_id') in archives
                and values.get('view') == 'question'):
            indexes[values['source_id']][values['source_organizer_key']] = name
    transferred, index_updates = 0, 0
    for sid, frozen in archives.items():
        record = records[sid]
        # The same sealed migration is a zero-change operation after apply.
        if record.get('organization_presentation', {}).get('source_exercise_pages'):
            continue
        graph = json.loads(frozen['book-graph.json'])
        nodes = {n['key']: n for n in graph['nodes']}
        pages, evidence, mounts = source_projection(nodes, frozen, record['units'], indexes[sid],
            record['review']['system_name'], sid, record['source'], review.get(sid))
        for name, text in pages.items():
            raw = originals.get(name) if name in originals else read(name)
            if raw is not None:
                values = props(raw.decode())
                if values.get('source_id') != sid or values.get('source_organizer_key') not in evidence:
                    raise ValueError('Unreviewed destination would be overwritten: ' + name)
                # Source review pages may have teacher annotations outside the
                # old generated title/question list; keep that material verbatim.
                if values.get('organizer_role') == 'source-exercise-page':
                    old_body, source_body = body(raw.decode()), body(text)
                    if not old_body.startswith(source_body):
                        # An already migrated source page with manual edits is
                        # retained, rather than replaced by its original bytes.
                        text = clean_type_page(raw.decode(), name, questions)
                        tail = ''
                    else:
                        tail = old_body[len(source_body):].strip()
                else:
                    tail = body(without_questions(clean_type_page(raw.decode(), name, questions), name, questions))
                    tail = re.sub(r'\A# [^\n]*\n', '', tail).strip()
                if tail:
                    text = text.rstrip() + '\n\n' + tail + '\n'
            outputs[name] = text
            transferred += 1
        for key, name in indexes[sid].items():
            if name in pages:
                continue
            current = outputs.get(name, originals[name].decode())
            current = without_questions(current, name, questions)
            current = re.sub(re.escape(BEGIN) + r'.*?' + re.escape(END), '', current, flags=re.S)
            current = property_set(current, 'organizer_role', 'source-exercise-index')
            current = property_set(current, 'member_atom_ids', [])
            ordered = sorted(mounts.get(key, []), key=lambda k: (
                nodes[k].get('heading_ranges', [[0]])[0][0], nodes[k]['filename']))
            if ordered:
                current = current.rstrip() + '\n\n' + BEGIN + '\n\n' + '\n\n'.join(
                    embed(name, evidence[k]['destination']) for k in ordered) + '\n\n' + END + '\n'
            elif not re.search(r'\]\(|\[\[', body(current)):
                # A source may have classroom exercises or reviewed projections
                # inside a mixed exposition, but no standalone exercise file.
                # Keep those existing reviewed members instead of losing them.
                current = outputs.get(name, originals[name].decode())
                current = property_set(current, 'organizer_role', 'source-question-projection')
            outputs[name] = current
            index_updates += 1
        record.setdefault('organization_presentation', {'version': 1, 'pages': {}})['source_exercise_pages'] = evidence
        if review.get(sid):
            record['organization_presentation']['source_exercise_review'] = review[sid]
        for key, row in evidence.items():
            name = row['destination']
            coverage = record['coverage'][row['source_file']]
            coverage['destinations'] = list(dict.fromkeys(coverage.get('destinations', []) + [name]))
            record.setdefault('source_node_targets', {}).setdefault(key, [])
            if name not in record['source_node_targets'][key]:
                record['source_node_targets'][key].append(name)
            registry.setdefault('owners', {}).setdefault(name, [])
            if sid not in registry['owners'][name]:
                registry['owners'][name].append(sid)

    outputs = {p: t for p, t in outputs.items() if originals.get(p) != t.encode()}
    # Only actual current bytes are reviewed. Never overwrite an old stale
    # refinement with unrelated current edits and claim its source proof changed.
    contribution_name = 'Mathmap/' + contributions.STATE
    contribution_raw = read(contribution_name)
    contribution_data = json.loads(contribution_raw) if contribution_raw else None
    old_contribution_data = copy.deepcopy(contribution_data)
    if contribution_data:
        for name, item in contribution_data['pages'].items():
            if name not in outputs:
                continue
            new_base = metadata_navigation(item['base'], name)
            if name in managed_pages and new_base.endswith('\n\n'):
                new_base = new_base.rstrip('\r\n') + '\n'
            if new_base == item['base']:
                continue
            item['base'] = new_base
            item['base_sha256'] = sha(new_base.encode())
            item['rendered_sha256'] = sha(contributions.render(item))
        if packed(contribution_data) != contribution_raw:
            outputs[contribution_name] = packed(contribution_data).decode()
    for name, text in list(outputs.items()):
        if not name.endswith('.md'):
            continue
        owners = registry.setdefault('owners', {}).get(name, [])
        sid = props(text).get('source_id')
        if not owners and sid in records:
            owners = [sid]
            registry['owners'][name] = owners
        for sid in owners:
            if sid not in records:
                continue
            record = records[sid]
            presentation = record.setdefault('organization_presentation', {'version': 1, 'pages': {}})
            presentation['pages'][name] = {'before_sha256': expected[name], 'sha256': sha(text.encode())}
            lesson = record.get('lesson_presentation', {}).get('pages', {}).get(name)
            if lesson and lesson['sha256'] == expected[name]:
                lesson['sha256'] = sha(text.encode())
            for page in record.get('knowledge_refinement', {}).get('pages', {}).values():
                if page['destination'] == name and originals.get(name) == page.get('markdown', '').encode():
                    page['markdown'], page['sha256'] = text, sha(text.encode())
                elif (page['destination'] == name and old_contribution_data
                      and name in old_contribution_data['pages']
                      and page.get('markdown') == old_contribution_data['pages'][name]['base']):
                    page['markdown'] = contribution_data['pages'][name]['base']
                    page['sha256'] = sha(page['markdown'].encode())
    for sid, record in records.items():
        if record != old_records[sid]:
            outputs[f'Mathmap/.mathmap-linker/sources/{sid}.json'] = packed(record).decode()
    for name, text in outputs.items():
        registry['files'][name] = sha(text.encode())
    if outputs:
        outputs[REGISTRY] = packed(registry).decode()
    return sealed({'kind': 'source-organization-plan', 'version': 1, 'review': review, 'expected': expected, 'writes': outputs,
        'summary': {'membership_pages': membership_pages, 'type_presentation_pages': type_pages,
                    'source_exercise_pages': transferred, 'chapter_indexes': index_updates,
                    'preexisting_record_registry_mismatches': prior_registry_mismatches,
                    'created': sum(expected[n] is None for n in outputs), 'writes': len(outputs)}})


def apply(vault, proposal, backup):
    vault, backup = Path(vault).resolve(), Path(backup).resolve()
    if sealed(proposal) != proposal or plan(vault, proposal.get('review')) != proposal:
        raise ValueError('Organization plan is stale or forged')
    if not proposal['writes']:
        return
    backup.mkdir(parents=True, exist_ok=False)
    (backup / 'plan.json').write_bytes(packed(proposal))
    originals = {}
    for name in proposal['writes']:
        path = local_path(vault, name)
        raw = path.read_bytes() if path.is_file() else None
        originals[name] = raw
        if raw is not None:
            target = backup / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
    for name, expected in proposal['expected'].items():
        path = local_path(vault, name)
        if (sha(path.read_bytes()) if path.is_file() else None) != expected:
            raise ValueError('Organization dependency changed: ' + name)
    written = []
    try:
        for name, text in proposal['writes'].items():
            path = local_path(vault, name)
            if (path.read_bytes() if path.is_file() else None) != originals[name]:
                raise ValueError('Organization target changed during apply: ' + name)
            _atomic_write_bytes(path, text.encode())
            written.append(name)
    except Exception:
        for name in reversed(written):
            path = local_path(vault, name)
            if path.read_bytes() == proposal['writes'][name].encode():
                if originals[name] is None:
                    path.unlink()
                else:
                    _atomic_write_bytes(path, originals[name])
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'apply'])
    parser.add_argument('vault', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--review', type=Path)
    parser.add_argument('--backup', type=Path)
    args = parser.parse_args()
    proposal = plan(args.vault, json.loads(args.review.read_bytes()) if args.review else None) if args.command == 'plan' else json.loads(args.plan.read_bytes())
    if args.command == 'apply':
        apply(args.vault, proposal, args.backup)
    elif args.out:
        args.out.write_bytes(packed(proposal))
    print(json.dumps(proposal['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
