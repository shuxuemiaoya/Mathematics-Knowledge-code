#!/usr/bin/env python3
"""Plan/apply readable Canvas names and Canvas properties on knowledge-sequence notes."""
from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

from canvas_presentation import (allocate_paths, projection_paths, lesson_targets,
                                 set_canvas_property, rewrite_links, rewrite_canvas,
                                 existing_canvas_scopes, current_canvas_targets)
from canvas_migration_utils import digest, encoded, validate_canvas
from generate_organization_layer import note_properties
from link_to_mathmap import _atomic_write_bytes, _run_id
from source_inventory import local_path

REGISTRY = 'Mathmap/.mathmap-linker/import-registry.json'
CANVAS = 'Mathmap/.mathmap-linker/canvas-registry.json'
SOURCE = 'Mathmap/.mathmap-linker/source-canvas-registry.json'


class CanvasNamingPlan:
    def __init__(self, vault, source_ids=None, repair_committed_hashes=False, properties_only=False):
        self.vault = Path(vault).resolve()
        self.properties_only = properties_only
        self.expected, self.outputs, self.redirects = {}, {}, {}
        self.mismatches, self.lesson_links, self.link_changes = [], {}, []
        self.registry = json.loads(self.read(REGISTRY))
        self.states = {p: json.loads(self.read(p)) for p in (CANVAS, SOURCE) if self.read(p) is not None}
        self.ids = sorted(set(source_ids or self.registry['sources']))
        if set(self.ids) - set(self.registry['sources']):
            raise ValueError('Unknown source selection')
        records, graphs, scopes, authored, available = {}, {}, {}, {}, {}
        canvas_state = self.states.get(CANVAS, {'sources': {}})
        for sid in self.ids:
            name = f'Mathmap/.mathmap-linker/sources/{sid}.json'
            raw = self.read(name)
            if digest(raw) != self.registry['files'].get(name):
                # A stale committed registry can be repaired explicitly, but an
                # uncommitted/manual source record must never be silently adopted.
                committed = subprocess.run(['git', '-C', str(self.vault), 'show', 'HEAD:' + name], capture_output=True, check=True).stdout if repair_committed_hashes else None
                if committed != raw:
                    raise ValueError('Source record hash mismatch: ' + sid)
                self.mismatches.append({'path': name, 'registered_sha256': self.registry['files'].get(name), 'committed_sha256': digest(raw)})
            record = json.loads(raw)
            records[sid] = record
            if record['review'].get('source_format') == 'exercise-tree':
                continue
            archive = f'Mathmap/.mathmap-linker/source-archives/{sid}.zip'
            archived = self.read(archive)
            if digest(archived) != self.registry['files'].get(archive):
                raise ValueError('Source archive hash mismatch: ' + sid)
            with zipfile.ZipFile(io.BytesIO(archived)) as frozen:
                graph_raw = frozen.read('book-graph.json')
            if digest(graph_raw) != record['input_inventory']['book-graph.json']:
                raise ValueError('Frozen graph hash mismatch: ' + sid)
            graph = graphs[sid] = json.loads(graph_raw)
            info = canvas_state['sources'].get(sid)
            if properties_only:
                paths = scopes[sid] = dict((info or {}).get('scope_paths', {}))
                if info and info.get('atlas'):
                    for old in info['maps']:
                        data = json.loads(self.read(old))
                        metadata = data.get('mathmap', {})
                        key = metadata.get('scope_key')
                        if metadata.get('source_id') != sid or paths.get(key) != old:
                            raise ValueError('Canvas scope differs from its published registry: ' + old)
                    for path in paths.values():
                        if self.read(path) is None:
                            raise ValueError('Published Canvas is missing: ' + path)
                continue
            titles = {}
            for unit in record['units'].values():
                if unit['kind'] == 'knowledge':
                    self.read(unit['destination'])
                    titles[unit['id']] = note_properties(self.vault / unit['destination']).get('title', unit['title'])
            paths = scopes[sid] = projection_paths(record, graph, 'Mathmap', titles)
            if info:
                for old in info['maps']:
                    data = json.loads(self.read(old))
                    key = data.get('mathmap', {}).get('scope_key')
                    if key not in paths:
                        raise ValueError('Canvas has no reviewed knowledge scope: ' + old)
                    self.redirects[old] = paths[key]
                info['scope_paths'] = paths

        source_state = self.states.get(SOURCE, {'sources': {}})
        if properties_only:
            for sid, graph in graphs.items():
                authored[sid], available[sid] = existing_canvas_scopes(
                    self.vault, records[sid], graph, scopes[sid], self.read, source_state['sources'].get(sid))
                for path in available[sid]:
                    if self.read(path) is None:
                        raise ValueError('Published lesson Canvas is missing: ' + path)
        for sid, info in source_state['sources'].items():
            if sid not in self.ids or properties_only:
                continue
            root = info['root']
            graph = json.loads(self.read(f'{root}/book-graph.json'))
            nodes = {n['key']: n for n in graph['nodes']}
            index = json.loads(self.read(f'{root}/Canvas/canvas-index.json'))
            entries, origins = {}, {}
            previous_paths = info.get('origin_paths', {})
            for level, items in [('一层', [index['atlas']]), ('二层', index['chapter_maps']), ('三层', index['section_maps'])]:
                for entry in items:
                    origin = f'{root}/Canvas/{entry["path"]}'
                    origin_raw = self.read(origin)
                    old = previous_paths.get(origin)
                    if old is None:
                        old = info['atlas'] if level == '一层' else next((p for p in info['maps'] if Path(p).name == Path(origin).name and f'/{level}/' in p), None)
                    if old is None:
                        raise ValueError('Source Canvas has no registered destination: ' + origin)
                    key = entry.get('root_key')
                    label = records[sid]['review']['system_name'] if level == '一层' else nodes[key]['title'] if key in nodes else Path(origin).stem
                    parents, cursor = [], nodes.get(key, {}).get('parent_key', entry.get('chapter_key'))
                    while cursor:
                        parents.append(nodes[cursor]['title'])
                        cursor = nodes[cursor].get('parent_key')
                    entries[old] = (str(Path(old).parent), label, parents)
                    origins[origin] = old
                    if digest(self.read(old)) != source_state['files'][old]:
                        source_state.setdefault('preserved_edits', {})[old] = {'origin': origin, 'origin_sha256': digest(origin_raw)}
            renamed = allocate_paths(entries)
            self.redirects.update(renamed)
            info['origin_paths'] = {origin: renamed[old] for origin, old in origins.items()}

        moving = {old: new for old, new in self.redirects.items() if old != new}
        destinations = list(self.redirects.values())
        if len(set(p.casefold() for p in destinations)) != len(destinations):
            raise ValueError('Canvas destinations collide across registries')
        for old, new in moving.items():
            if self.read(new) is not None:
                raise ValueError('Refusing to overwrite existing Canvas: ' + new)
        # Read every live Mathmap note; use rg for other incoming Canvas links.
        if properties_only:
            candidates = {str(p.relative_to(self.vault)) for p in (self.vault / 'Mathmap/知识串联').rglob('*.md')}
        else:
            candidates = {str(p.relative_to(self.vault)) for p in (self.vault / 'Mathmap').rglob('*') if p.is_file() and p.suffix in {'.md', '.canvas'} and '.mathmap-linker' not in p.parts}
            external = subprocess.run(['rg', '-l', '-0', '--hidden', '-g', '*.md', '-g', '*.canvas', '-g', '!**/.mathmap-linker/**', '-g', '!**/.git/**', '-g', '!**/.trash/**', r'\.canvas', '.'], cwd=self.vault, capture_output=True)
            if external.returncode not in (0, 1):
                raise ValueError('Could not inventory incoming Canvas links')
            candidates.update(p.removeprefix('./') for p in external.stdout.decode().split('\0') if p)
        for name in sorted(candidates):
            raw = self.read(name)
            new = moving.get(name, name)
            if name.endswith('.canvas'):
                before = json.loads(raw)
                revised = rewrite_canvas(before, name, moving, new)
                data = raw if before == revised else encoded(revised)
                if name in self.redirects:
                    validate_canvas(revised, self.vault, destinations)
            else:
                text = rewrite_links(raw.decode(), name, moving)
                if name.startswith('Mathmap/知识串联/'):
                    properties = note_properties(self.vault / name)
                    sid = properties.get('source_id')
                    if sid in graphs:
                        old_atlas = canvas_state['sources'].get(sid, {}).get('atlas')
                        atlas = self.redirects.get(old_atlas, old_atlas)
                        current = current_canvas_targets(properties, available.get(sid, set()))
                        targets = lesson_targets(properties, records[sid], graphs[sid], scopes[sid], atlas, authored.get(sid), current)
                        if not targets:
                            raise ValueError('Knowledge-sequence note has no Canvas: ' + name)
                        if any(t not in destinations and not (self.vault / t).is_file() for t in targets):
                            raise ValueError('Generate the registered knowledge Canvas before linking lessons: ' + name)
                        self.lesson_links[name] = targets
                        desired_links = ['[[' + p + ']]' for p in targets]
                        if properties.get('canvas') != desired_links:
                            self.link_changes.append({'path': name, 'before': properties.get('canvas'), 'after': desired_links})
                        text = set_canvas_property(text, targets)
                data = text.encode()
            if new != name or data != raw:
                self.outputs[new] = data

        # Synchronize source records and presentation hashes for future replay.
        for sid, record in records.items():
            pages = {p: t for p, t in self.lesson_links.items() if note_properties(self.vault / p).get('source_id') == sid}
            if properties_only:
                pages = {p: t for p, t in pages.items() if p in self.outputs}
            if pages:
                if properties_only:
                    record.setdefault('canvas_links', {'version': 1, 'pages': {}})['pages'].update(pages)
                else:
                    record['canvas_links'] = {'version': 1, 'pages': pages}
            for overlay in ('lesson_presentation', 'organization_presentation'):
                for name, page in record.get(overlay, {}).get('pages', {}).items():
                    if name in self.outputs and page.get('sha256') == self.expected.get(name):
                        page['sha256'] = digest(self.outputs[name])
            for name in record.get('book_reference_updates', {}):
                if name in self.outputs:
                    record['book_reference_updates'][name] = digest(self.outputs[name])
            path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
            self.put(path, encoded(record))
            if sid in canvas_state['sources']:
                canvas_state['sources'][sid]['source_record_sha256'] = digest(self.outputs.get(path, self.read(path)))

        for state_name, state in self.states.items():
            for info in state['sources'].values():
                info['atlas'] = self.redirects.get(info.get('atlas'), info.get('atlas'))
                info['maps'] = [self.redirects.get(p, p) for p in info['maps']]
            state['generated'] = {self.redirects.get(p, p): rewrite_canvas(b, p, moving, moving.get(p, p)) for p, b in state.get('generated', {}).items()} if 'generated' in state else state.get('generated', {})
            if state_name == SOURCE and not state['generated']:
                state.pop('generated', None)
            state['preserved_edits'] = {self.redirects.get(p, p): v for p, v in state.get('preserved_edits', {}).items()}
            if not state['preserved_edits']:
                state.pop('preserved_edits', None)
            if 'index_block' in state:
                state['index_block'] = rewrite_links(state['index_block'], 'Mathmap/canvas/索引.md', moving)
            files = {}
            for old, baseline in state['files'].items():
                new = self.redirects.get(old, old)
                files[new] = digest(self.outputs[new]) if new in self.outputs else baseline
            state['files'] = files
            self.put(state_name, encoded(state))
        for old in moving:
            self.registry['files'].pop(old, None)
            if old in self.registry.get('owners', {}):
                self.registry['owners'][moving[old]] = self.registry['owners'].pop(old)
        for name, data in self.outputs.items():
            if name in self.registry['files']:
                self.registry['files'][name] = digest(data)
        for mismatch in self.mismatches:
            name = mismatch['path']
            self.registry['files'][name] = digest(self.outputs.get(name, self.read(name)))
        self.put(REGISTRY, encoded(self.registry))
        self.redirects = moving

    def read(self, name):
        path = local_path(self.vault, name)
        raw = path.read_bytes() if path.is_file() else None
        self.expected[name] = digest(raw) if raw is not None else None
        return raw

    def put(self, name, raw):
        if self.read(name) != raw:
            self.outputs[name] = raw

    def report(self):
        return {'mode': 'dry-run', 'applied': False, 'source_ids': self.ids, 'properties_only': self.properties_only,
                'renames': self.redirects, 'lesson_count': len(self.lesson_links),
                'link_changes': self.link_changes,
                'preexisting_registry_mismatches': self.mismatches,
                'writes': [{'path': p, 'before_sha256': self.expected.get(p), 'sha256': digest(b)} for p, b in self.outputs.items()]}

    def apply(self):
        for name, expected in self.expected.items():
            path = local_path(self.vault, name)
            if (digest(path.read_bytes()) if path.is_file() else None) != expected:
                raise RuntimeError('Input changed after Canvas planning: ' + name)
        report = self.report()
        if not self.outputs:
            return {**report, 'mode': 'apply', 'applied': True}
        backup = self.vault / 'Mathmap/.mathmap-linker/backups' / ('canvas-names-' + _run_id())
        backup.mkdir(parents=True, exist_ok=False)
        _atomic_write_bytes(backup / 'plan.json', encoded(report))
        changed = set(self.outputs) | set(self.redirects) | {REGISTRY}
        for name in changed:
            path = self.vault / name
            if path.is_file():
                saved = backup / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, saved)
        try:
            for name, raw in self.outputs.items():
                if name != REGISTRY:
                    _atomic_write_bytes(self.vault / name, raw)
            for name in self.redirects:
                (self.vault / name).unlink()
            _atomic_write_bytes(self.vault / REGISTRY, self.outputs.get(REGISTRY, encoded(self.registry)))
        except BaseException:
            for name in changed:
                saved, path = backup / name, self.vault / name
                if saved.is_file():
                    _atomic_write_bytes(path, saved.read_bytes())
                elif path.is_file():
                    path.unlink()
            raise
        return {**report, 'mode': 'apply', 'applied': True, 'backup': str(backup)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vault', type=Path)
    parser.add_argument('--source-id', action='append')
    parser.add_argument('--repair-committed-hashes', action='store_true')
    parser.add_argument('--properties-only', action='store_true', help='Repair lesson properties using published Canvas scopes; never rename or rewrite Canvas files')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--report', required=True, type=Path)
    args = parser.parse_args()
    plan = CanvasNamingPlan(args.vault, args.source_id, args.repair_committed_hashes, args.properties_only)
    result = plan.apply() if args.apply else plan.report()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_bytes(encoded(result))
    print(json.dumps({k: len(v) if k in {'renames', 'writes', 'link_changes', 'preexisting_registry_mismatches'} else v for k, v in result.items()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
