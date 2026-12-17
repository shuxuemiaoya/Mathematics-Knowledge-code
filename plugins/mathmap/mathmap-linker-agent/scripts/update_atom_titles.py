#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hash-bound title/path migration for existing named atoms and source guides."""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

from atom_contract import validate_content_title
from canvas_migration_utils import digest, encoded
from generate_organization_layer import note_properties
from import_book_graph import body
from integrate_sources import MD_RE, WIKI_RE, _prose_parts
from link_to_mathmap import _atomic_write_bytes, _run_id
from refine_knowledge import RefinementPlan
from source_inventory import local_path
import knowledge_contributions as contributions


class TitlePlan:
    def __init__(self, vault, review):
        self.vault = Path(vault).resolve()
        self.root = self.vault / 'Mathmap'
        self.review = review
        if review.get('kind') != 'source-title-update-review' or review.get('status') != 'passed':
            raise ValueError('A passed title review is required')
        self.expected, self.outputs, self.renames = {}, {}, []
        self.registry_path = 'Mathmap/.mathmap-linker/import-registry.json'
        self.registry = json.loads(self.read(self.registry_path))
        self.records, self.units = {}, {}
        self.names, self.redirects = {}, {}
        self.pathmap, self.contents = self.redirects, self.outputs
        self.review_sha = digest(encoded(review))
        graphs = {}
        for sid, source in review['sources'].items():
            path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
            raw = self.read(path)
            if digest(raw) != self.registry['files'].get(path):
                raise ValueError('Source record registry mismatch: ' + sid)
            record = json.loads(raw)
            self.records[sid] = record
            graph_path = str(Path(source) / 'book-graph.json')
            graph_raw = self.read(graph_path)
            if digest(graph_raw) != review['graph_sha256'][sid]:
                raise ValueError('Source graph changed since title review')
            graph = json.loads(graph_raw)
            graphs[sid] = {n['key']: n for n in graph['nodes']}
            archive_path = f'Mathmap/.mathmap-linker/source-archives/{sid}.zip'
            archived = self.read(archive_path)
            if digest(archived) != self.registry['files'].get(archive_path):
                raise ValueError('Source archive registry mismatch')
            with zipfile.ZipFile(local_path(self.vault, archive_path)) as z:
                frozen = z.read('book-graph.json')
            if digest(frozen) != record['input_inventory']['book-graph.json']:
                raise ValueError('Frozen graph hash mismatch')
            if graph.get('source_sha256') != json.loads(frozen).get('source_sha256'):
                raise ValueError('Source identity changed')
            self.units[sid] = {u['id']: u for u in record['units'].values()}
        for row in review['names']:
            sid, uid, title = row['source_id'], row['id'], row['title']
            unit = self.units[sid][uid]
            if unit['kind'] not in {'problem', 'guide', 'concept_formula', 'knowledge'} or (unit['kind'] == 'knowledge' and title != unit['title']):
                raise ValueError('Knowledge title changes use the knowledge refinement workflow; Q/A IDs stay fixed')
            validate_content_title('problem', title)
            node = graphs[sid][row['node_key']]
            source_file = str(Path(review['sources'][sid]) / node['filename'])
            source_raw = self.read(source_file)
            if node['title'] != title or not row.get('reason'):
                raise ValueError('Title review does not match current source node')
            if digest(self.read(str(Path(review['sources'][sid]) / 'book-graph.json'))) != row['source_graph_sha256'] or digest(source_raw) != row['source_file_sha256']:
                raise ValueError('Source title review is stale')
            old = unit['destination']
            filename = row.get('filename', title + '.md')
            if (not isinstance(filename, str) or Path(filename).name != filename
                    or filename in {'.md', '..md'} or not filename.endswith('.md')):
                raise ValueError('Reviewed filename must be a single Markdown basename')
            validate_content_title('problem', filename[:-3])
            new = str(Path(old).with_name(filename))
            if old == new and unit['title'] == title:
                if self.read(old) is None:
                    raise ValueError('Renamed note is missing')
                props = note_properties(local_path(self.vault, old))
                if props.get('id') != uid or props.get('title') != title:
                    raise ValueError('Renamed note identity/title changed')
                continue
            if old not in self.records[sid]['source_node_targets'].get(row['node_key'], []):
                raise ValueError('Reviewed node is not bound to this published identity')
            if set(self.registry['owners'].get(old, [])) != {sid}:
                raise ValueError('Shared identity requires all owners to be reviewed')
            page = self.read(old)
            if digest(page) != row['page_sha256']:
                raise ValueError('Current note changed since title review')
            if digest(self.read(f'Mathmap/.mathmap-linker/sources/{sid}.json')) != row['record_sha256']:
                raise ValueError('Source record changed since title review')
            props = note_properties(local_path(self.vault, old))
            if props.get('id') != uid or props.get('title') != unit['title']:
                raise ValueError('Published note identity/title differs from the reviewed record')
            if new.casefold() in {p.casefold() for p in self.redirects.values()} or (new != old and self.read(new) is not None):
                raise ValueError('Title destination already exists: ' + new)
            self.redirects[old] = new
            self.names[old] = (unit['title'], title)
            self.renames.append({'source_id': sid, 'id': uid, 'kind': unit['kind'], 'before': old, 'after': new, 'title': title})
        if not self.renames:
            return
        self.inventory = {p.relative_to(self.vault).as_posix() for p in self.root.rglob('*') if p.is_file() and not any(x.startswith('.') for x in p.relative_to(self.root).parts)}
        self.inventory.update(self.redirects.values())
        self.triggers = {token for p in (*self.redirects, *self.redirects.values()) for token in (Path(p).stem, quote(Path(p).stem, safe=''))}
        self.by_destination = {new: old for old, new in self.redirects.items()}
        self.short_paths = defaultdict(list)
        for name in self.inventory:
            self.short_paths[Path(name).name].append(name)
            self.short_paths[Path(name).stem].append(name)
        self.pathmap, self.contents = self.redirects, self.outputs
        # Reuse the existing parser for Markdown, HTML, reference and Wiki links.
        for name in sorted(self.inventory - set(self.redirects.values())):
            if not name.endswith(('.md', '.canvas')): continue
            raw = self.read(name)
            if name.endswith('.canvas'):
                data = json.loads(raw)
                result = self.transform_json(data, name)
                if result != data: self.outputs[name] = encoded(result)
            else:
                text = raw.decode()
                changed = self.rewrite(text, name)
                if name in self.redirects:
                    old_title, new_title = self.names[name]
                    changed, count = re.subn(r'^title:.*$', lambda m: 'title: ' + json.dumps(new_title, ensure_ascii=False), changed, count=1, flags=re.M)
                    if count != 1: raise ValueError('Missing title property')
                    changed = re.sub(r'^# ' + re.escape(old_title) + r'\s*$', lambda m: '# ' + new_title, changed, count=1, flags=re.M)
                    if body(changed).removeprefix('# ' + new_title).lstrip() != body(self.rewrite(text, name)).removeprefix('# ' + old_title).lstrip():
                        raise ValueError('Title migration changed teaching content')
                if changed != text or name in self.redirects:
                    self.outputs[self.redirects.get(name, name)] = changed.encode()
        for p in (self.root / '.mathmap-linker/sources').glob('*.json'):
            name = p.relative_to(self.vault).as_posix()
            original = json.loads(self.read(name))
            updated = self.transform_json(original, name)
            sid = original['source_id']
            for entry in self.renames:
                if sid != entry['source_id']: continue
                unit = next(u for u in updated['units'].values() if u['id'] == entry['id'])
                unit['title'] = entry['title']
            if any(x['source_id'] == sid for x in self.renames):
                overlay = updated.setdefault('title_updates', {'version': 1, 'origin_inventory_sha256': self.registry['sources'][sid]['inventory_sha256'],
                    'base_review_sha256': digest(encoded(original['review'])), 'units': {}, 'redirects': {}, 'reviews': []})
                overlay['reviews'].append(self.review_sha)
                overlay['redirects'].update(self.redirects)
                for entry in self.renames:
                    if entry['source_id'] == sid:
                        overlay['units'][entry['id']] = {'title': entry['title'], 'destination': entry['after']}
            if updated != original: self.outputs[name] = encoded(updated)
        # Canvas registries have independent generated baselines and manual edits.
        for state_name in ('canvas-registry.json', 'source-canvas-registry.json'):
            name = 'Mathmap/.mathmap-linker/' + state_name
            raw = self.read(name)
            if raw is None: continue
            original = json.loads(raw)
            updated = self.transform_json(original, name)
            for path, data in self.outputs.items():
                if path in updated.get('files', {}):
                    if state_name == 'canvas-registry.json' or original['files'][path] == self.expected.get(path):
                        updated['files'][path] = digest(data)
            for sid, info in updated.get('sources', {}).items():
                record_path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
                if record_path in self.outputs and 'source_record_sha256' in info:
                    info['source_record_sha256'] = digest(self.outputs[record_path])
            if updated != original: self.outputs[name] = encoded(updated)
        for old, new in self.redirects.items():
            self.registry['files'].pop(old, None)
            owners = self.registry['owners'].pop(old)
            self.registry['owners'][new] = owners
        for name, data in self.outputs.items():
            if name in self.registry['files'] or name in self.redirects.values():
                self.registry['files'][name] = digest(data)
        self.outputs[self.registry_path] = encoded(self.registry)
        for name in self.outputs:
            if name not in self.expected: self.read(name)

    def read(self, name):
        p = local_path(self.vault, name)
        raw = p.read_bytes() if p.is_file() else None
        self.expected[name] = digest(raw) if raw is not None else None
        return raw

    _find_target = RefinementPlan._find_target

    def rewrite(self, text, owner, new_owner=None):
        if not any(token in text for token in self.triggers) and (new_owner is None or owner == new_owner): return text
        result = RefinementPlan.rewrite(self, text, owner, new_owner)
        # YAML Wiki properties are protected by the prose parser; handle them explicitly.
        front = re.match(r'\A---\n.*?\n---(?:\n|$)', result, re.S)
        if front:
            def wiki(m):
                raw, sep, alias = m[2].partition('|')
                target = self._find_target(raw, owner)
                if target and target[0] in self.redirects:
                    dest = self.redirects[target[0]]
                    return m[1] + '[[' + dest + target[1] + (sep + alias if sep else '') + ']]'
                return m[0]
            result = WIKI_RE.sub(wiki, front[0]) + result[front.end():]
        # Refresh generated/ordinary old title labels; keep custom aliases intact.
        def label(m):
            target = self._find_target(m[2].strip('<>'), owner)
            old = self.by_destination.get(target[0], target[0]) if target else None
            if old in self.names:
                previous, title = self.names[old]
                if m[1] == '[' + previous + '](':
                    return '[' + title + '](' + m[2] + m[3]
            return m[0]
        offset, protected_ranges = 0, []
        for protected, part in _prose_parts(result):
            if protected: protected_ranges.append((offset, offset + len(part)))
            offset += len(part)
        result = MD_RE.sub(lambda m: m[0] if any(a <= m.start() < b for a,b in protected_ranges) else label(m), result)
        return result

    def transform_json(self, value, owner):
        if isinstance(value, list): return [self.transform_json(x, owner) for x in value]
        if isinstance(value, dict):
            result = {self.redirects.get(k, k): self.transform_json(v, value.get('destination', owner) if k == 'markdown' else (k if k.endswith(('.canvas', '.md')) else owner)) for k, v in value.items()}
            if 'markdown' in value and result['markdown'] != value['markdown'] and 'sha256' in value:
                if digest(value['markdown'].encode()) != value['sha256']: raise ValueError('Stale presentation snapshot')
                result['sha256'] = digest(result['markdown'].encode())
            return result
        if isinstance(value, str):
            if value in self.redirects: return self.redirects[value]
            return self.rewrite(value, owner)
        return value

    def report(self):
        return {'mode': 'dry-run', 'applied': False, 'renames': self.renames,
                'writes': [{'path': p, 'before_sha256': self.expected.get(p), 'after_sha256': digest(b)} for p,b in self.outputs.items() if digest(b) != self.expected.get(p)],
                'counts': dict(Counter(x['kind'] for x in self.renames))}

    def apply(self):
        for name, expected in self.expected.items():
            p = local_path(self.vault, name)
            if (digest(p.read_bytes()) if p.is_file() else None) != expected:
                raise RuntimeError('Input changed after title planning: ' + name)
        result = self.report()
        if not result['writes']: return {**result, 'mode': 'apply', 'applied': True}
        backup = self.root / '.mathmap-linker/backups' / ('titles-' + _run_id())
        backup.mkdir(parents=True, exist_ok=False)
        _atomic_write_bytes(backup / 'plan.json', encoded(result))
        _atomic_write_bytes(backup / 'review.json', encoded(self.review))
        for name in set(self.redirects) | {w['path'] for w in result['writes']}:
            p = local_path(self.vault, name)
            if p.is_file():
                saved = backup / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, saved)
        originals = {name: (local_path(self.vault, name).read_bytes() if local_path(self.vault, name).is_file() else None)
                     for name in set(self.redirects) | {w['path'] for w in result['writes']}}
        written = []
        try:
            for item in result['writes']:
                name = item['path']
                if name == self.registry_path: continue
                p = local_path(self.vault, name)
                if (digest(p.read_bytes()) if p.is_file() else None) != self.expected.get(name):
                    raise RuntimeError('Destination changed during title migration: ' + name)
                _atomic_write_bytes(p, self.outputs[name]); written.append((name, self.outputs[name]))
            for old, new in self.redirects.items():
                if old == new: continue
                p = local_path(self.vault, old)
                if digest(p.read_bytes()) != self.expected[old]: raise RuntimeError('Renamed note changed during migration')
                p.unlink(); written.append((old, None))
            registry_file = local_path(self.vault, self.registry_path)
            if digest(registry_file.read_bytes()) != self.expected[self.registry_path]:
                raise RuntimeError('Registry changed during title migration')
            _atomic_write_bytes(registry_file, self.outputs[self.registry_path])
        except BaseException:
            conflicts = []
            for name, own in reversed(written):
                p = local_path(self.vault, name)
                actual = p.read_bytes() if p.is_file() else None
                if actual != own:
                    conflicts.append(name); continue
                if originals[name] is None: p.unlink()
                else: _atomic_write_bytes(p, originals[name])
            if conflicts: raise RuntimeError('Concurrent edits preserved during rollback: ' + ', '.join(conflicts))
            raise
        return {**result, 'mode': 'apply', 'applied': True, 'backup': str(backup)}


class FilenameCleanupPlan(TitlePlan):
    """Move legacy suffixed K/P/C notes to readable paths without changing titles."""

    SUFFIX = re.compile(r'\A(.+)--(?:[0-9]{6,}|[KPCG][0-9a-f]{12,})\Z')
    PREFIX = {'知识点': '知识点-', '问题袋': '问题-', '概念或公式': '概念-'}

    def __init__(self, vault):
        self.vault = Path(vault).resolve()
        self.root = self.vault / 'Mathmap'
        self.expected, self.outputs, self.renames = {}, {}, []
        self.registry_path = 'Mathmap/.mathmap-linker/import-registry.json'
        self.registry = json.loads(self.read(self.registry_path))
        self.records, self.units = {}, {}
        self.names, self.redirects = {}, {}
        self.pathmap, self.contents = self.redirects, self.outputs
        self.review = {'kind': 'atom-filename-cleanup-review', 'status': 'passed',
                       'reason': 'Remove legacy identity suffixes; keep IDs and mathematical titles.', 'pages': []}
        registered = defaultdict(list)
        for folder, prefix in self.PREFIX.items():
            for page in sorted((self.root / folder).glob('*.md')):
                match = self.SUFFIX.fullmatch(page.stem)
                if not match:
                    continue
                old = page.relative_to(self.vault).as_posix()
                stem = match[1]
                new_stem = stem if stem.startswith(prefix) else prefix + stem
                validate_content_title('problem', new_stem)
                new = str(Path(old).with_name(new_stem + '.md'))
                props = note_properties(page)
                if not isinstance(props.get('id'), str) or not isinstance(props.get('title'), str):
                    raise ValueError('Atom identity or title missing: ' + old)
                if new.casefold() in {p.casefold() for p in self.redirects.values()} or self.read(new) is not None:
                    raise ValueError('Filename destination already exists: ' + new)
                raw = self.read(old)
                old_registered = self.registry['files'].get(old)
                owners = self.registry['owners'].get(old, [])
                if bool(old_registered) != bool(owners):
                    raise ValueError('Atom registry ownership is incomplete: ' + old)
                registered[old].extend(owners)
                self.redirects[old] = new
                self.names[old] = (props['title'], props['title'])
                row = {'id': props['id'], 'kind': props.get('kind'), 'before': old,
                       'after': new, 'title': props['title'], 'page_sha256': digest(raw),
                       'registered_sha256': old_registered, 'owners': owners}
                self.renames.append(row)
                self.review['pages'].append(row)
        self.review_sha = digest(encoded(self.review))
        if not self.renames:
            return
        self.inventory = {p.relative_to(self.vault).as_posix() for p in self.root.rglob('*')
                          if p.is_file() and not any(x.startswith('.') for x in p.relative_to(self.root).parts)}
        self.inventory.update(self.redirects.values())
        self.triggers = {token for p in (*self.redirects, *self.redirects.values())
                         for token in (Path(p).stem, quote(Path(p).stem, safe=''))}
        self.by_destination = {new: old for old, new in self.redirects.items()}
        self.short_paths = defaultdict(list)
        for name in self.inventory:
            self.short_paths[Path(name).name].append(name)
            self.short_paths[Path(name).stem].append(name)
        for name in sorted(self.inventory - set(self.redirects.values())):
            if not name.endswith(('.md', '.canvas')):
                continue
            raw = self.read(name)
            if name.endswith('.canvas'):
                data = json.loads(raw)
                result = self.transform_json(data, name)
                if result != data:
                    self.outputs[name] = encoded(result)
            else:
                changed = self.rewrite(raw.decode(), name)
                if changed != raw.decode() or name in self.redirects:
                    self.outputs[self.redirects.get(name, name)] = changed.encode()
        contribution_name = 'Mathmap/' + contributions.STATE
        contribution_raw = self.read(contribution_name)
        self.contribution_pages = {}
        if contribution_raw is not None:
            if digest(contribution_raw) != self.registry['files'].get(contribution_name):
                raise ValueError('Knowledge contribution registry mismatch')
            state = self.transform_json(json.loads(contribution_raw), contribution_name)
            self.contribution_pages = state['pages']
            for path, page in state['pages'].items():
                rendered = contributions.render(page)
                actual = self.outputs.get(path)
                if actual is None:
                    current = self.read(path)
                    actual = current
                if rendered != actual:
                    raise ValueError('Knowledge contribution changed during filename cleanup: ' + path)
                page['rendered_sha256'] = digest(rendered)
            if state != json.loads(contribution_raw):
                self.outputs[contribution_name] = encoded(state)
        for p in (self.root / '.mathmap-linker/sources').glob('*.json'):
            name = p.relative_to(self.vault).as_posix()
            original = json.loads(self.read(name))
            sid = original['source_id']
            affected = [r for r in self.renames if sid in r['owners']]
            if not affected:
                continue
            if digest(self.read(name)) != self.registry['files'].get(name):
                raise ValueError('Source record registry mismatch: ' + sid)
            updated = self.transform_json(original, name)
            overlay = updated.setdefault('title_updates', {'version': 1,
                'origin_inventory_sha256': self.registry['sources'][sid]['inventory_sha256'],
                'base_review_sha256': digest(encoded(original['review'])),
                'units': {}, 'redirects': {}, 'reviews': []})
            overlay['reviews'].append(self.review_sha)
            overlay['redirects'].update({r['before']: r['after'] for r in affected})
            by_id = {u['id']: u for u in updated['units'].values()}
            for row in affected:
                unit = by_id.get(row['id'])
                if unit is None or unit['destination'] != row['after'] or unit['title'] != row['title']:
                    raise ValueError('Published atom identity differs from page: ' + row['before'])
                overlay['units'][row['id']] = {'title': row['title'], 'destination': row['after']}
                if row['registered_sha256'] != row['page_sha256']:
                    overlay.setdefault('manual_conflicts', []).append(row['id'])
            for item in updated.get('knowledge_refinement', {}).get('pages', {}).values():
                path = item.get('destination')
                if path in self.outputs:
                    item['sha256'] = (self.contribution_pages[path]['base_sha256']
                                      if path in self.contribution_pages else digest(self.outputs[path]))
            self.outputs[name] = encoded(updated)
        for state_name in ('canvas-registry.json', 'source-canvas-registry.json'):
            name = 'Mathmap/.mathmap-linker/' + state_name
            raw = self.read(name)
            if raw is None:
                continue
            original = json.loads(raw)
            updated = self.transform_json(original, name)
            for path, data in self.outputs.items():
                if path in updated.get('files', {}):
                    updated['files'][path] = digest(data)
            for sid, info in updated.get('sources', {}).items():
                record_path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
                if record_path in self.outputs and 'source_record_sha256' in info:
                    info['source_record_sha256'] = digest(self.outputs[record_path])
            if updated != original:
                self.outputs[name] = encoded(updated)
        for old, new in self.redirects.items():
            if old in self.registry['files']:
                self.registry['files'].pop(old)
                self.registry['owners'][new] = self.registry['owners'].pop(old)
                self.registry['files'][new] = digest(self.outputs[new])
        for name, data in self.outputs.items():
            if name in self.registry['files']:
                self.registry['files'][name] = digest(data)
        self.outputs[self.registry_path] = encoded(self.registry)
        for name in self.outputs:
            if name not in self.expected:
                self.read(name)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('vault', type=Path)
    p.add_argument('review', type=Path, nargs='?')
    p.add_argument('--clean-suffixes', action='store_true', help='Migrate all legacy suffixed K/P/C filenames')
    p.add_argument('--apply', action='store_true')
    p.add_argument('--report', type=Path, required=True)
    args = p.parse_args()
    if args.clean_suffixes == bool(args.review):
        p.error('Provide either a title review or --clean-suffixes')
    plan = FilenameCleanupPlan(args.vault) if args.clean_suffixes else TitlePlan(args.vault, json.loads(args.review.read_text()))
    result = plan.apply() if args.apply else plan.report()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_bytes(encoded(result))
    print(json.dumps({'mode': result['mode'], 'counts': result['counts'], 'writes': len(result['writes'])}, ensure_ascii=False))


if __name__ == '__main__': main()
