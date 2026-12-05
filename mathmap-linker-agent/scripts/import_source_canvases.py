#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Import existing textbook Canvas bundles, retaining their elements and layout."""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import zipfile
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from canvas_migration_utils import SOURCE_STATE, component, digest, encoded, validate_canvas
from generate_organization_layer import note_properties
from link_to_mathmap import _atomic_write_bytes, _run_id
from source_inventory import local_path
from canvas_presentation import allocate_paths

STATE = 'Mathmap/' + SOURCE_STATE
ENTRY = 'Mathmap/canvas/来源Canvas索引.md'
MD = re.compile(r'(!?\[[^\n]*?\])\(([^)]+)\)')


def href(owner, target):
    return quote(os.path.relpath(target, Path(owner).parent), safe='/.-_')


class SourceCanvasPlan:
    def __init__(self, vault, sources):
        self.vault = Path(vault).resolve()
        self.observed, self.outputs = {}, {}
        registry = json.loads(self.read('Mathmap/.mathmap-linker/import-registry.json'))
        self.state = json.loads(self.read(STATE) or b'{"version":1,"sources":{},"files":{}}')
        if self.state.get('version') != 1:
            raise ValueError('Unknown source Canvas registry version')
        self.counts, self.links, self.skipped = Counter(), Counter(), []
        self.paths, self.notes, self.note_anchors, bundles = {}, {}, {}, []
        published_owners = {path: sid for sid, info in self.state['sources'].items() for path in info['maps']}
        for sid, book in sources.items():
            book = local_path(self.vault, book)
            if sid not in registry['sources']:
                raise ValueError('Source not registered: ' + sid)
            record_path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
            raw = self.read(record_path)
            if digest(raw) != registry['files'].get(record_path):
                raise ValueError('Source registry hash mismatch: ' + sid)
            record = json.loads(raw)
            if record['source_id'] != sid or record['review']['status'] != 'passed':
                raise ValueError('Unreviewed source: ' + sid)
            canvases = sorted(book.rglob('*.canvas'))
            if not canvases:
                self.skipped.append({'source_id': sid, 'reason': '来源没有 Canvas 文件'})
                continue
            graph_raw = self.read(book / 'book-graph.json')
            graph = json.loads(graph_raw)
            index = json.loads(self.read(book / 'Canvas/canvas-index.json'))
            if graph['review']['status'] != 'passed' or index['relation_status'] != 'passed':
                raise ValueError('Unreviewed textbook graph: ' + sid)
            archive_path = f'Mathmap/.mathmap-linker/source-archives/{sid}.zip'
            archive = self.read(archive_path)
            if digest(archive) != registry['files'].get(archive_path):
                raise ValueError('Source archive hash mismatch: ' + sid)
            with zipfile.ZipFile(local_path(self.vault, archive_path)) as frozen:
                old_raw = frozen.read('book-graph.json')
            if digest(old_raw) != record['input_inventory']['book-graph.json']:
                raise ValueError('Frozen graph hash mismatch: ' + sid)
            old_graph = json.loads(old_raw)
            if graph['source_sha256'] != old_graph['source_sha256']:
                raise ValueError('Textbook identity changed: ' + sid)
            system = component(record['review']['system_name'])
            entries = [(index['atlas'], '一层')]
            entries += [(x, '二层') for x in index['chapter_maps']]
            entries += [(x, '三层') for x in index['section_maps']]
            indexed = []
            naming = {}
            graph_nodes = {n['key']: n for n in graph['nodes']}
            previous_paths = self.state['sources'].get(sid, {}).get('origin_paths', {})
            for entry, level in entries:
                origin = (book / 'Canvas' / entry['path']).resolve()
                key = entry.get('root_key')
                title = record['review']['system_name'] if level == '一层' else graph_nodes[key]['title'] if key in graph_nodes else origin.stem
                parents, cursor = [], graph_nodes.get(key, {}).get('parent_key', entry.get('chapter_key'))
                while cursor:
                    parents.append(graph_nodes[cursor]['title'])
                    cursor = graph_nodes[cursor].get('parent_key')
                base = 'Mathmap/canvas/一层' if level == '一层' else f'Mathmap/canvas/{level}/{system}/来源图谱'
                naming[origin] = (base, title, parents)
            named_paths = allocate_paths(naming)
            for entry, level in entries:
                origin = local_path(self.vault, (book / 'Canvas' / entry['path']).relative_to(self.vault))
                if not origin.is_relative_to(book / 'Canvas') or origin in self.paths:
                    raise ValueError('Invalid or duplicated bundle path')
                origin_name = origin.relative_to(self.vault).as_posix()
                target = previous_paths.get(origin_name, named_paths[origin])
                if target in self.paths.values() or published_owners.get(target, sid) != sid:
                    raise ValueError('Canvas destination collision: ' + target)
                self.paths[origin] = target
                indexed.append(origin)
                self.counts[level] += 1
            if set(indexed) != set(canvases):
                raise ValueError('Canvas index does not cover source files: ' + sid)
            # Current and frozen filename aliases share exact reviewed node keys.
            for node in old_graph['nodes'] + graph['nodes']:
                targets = record['source_node_targets'].get(node['key'], [])
                book_structure = record.get('book_organization', {}).get('structure', {})
                organization = book_structure.get('nodes', {}).get(node['key'])
                if node['layer'] == 'organizer' and organization:
                    targets = [book_structure['destination']]
                    self.note_anchors[book / node['filename']] = organization['heading']
                if targets:
                    self.notes[book / node['filename']] = list(dict.fromkeys(targets))
            for folder in ('知识串联', '题型', '公式总结', '问题归类'):
                for p in (self.vault / 'Mathmap' / folder / system).rglob('*.md'):
                    props = note_properties(p)
                    if props.get('source_id') == sid and props.get('source_file'):
                        self.notes.setdefault(book / props['source_file'], [p.relative_to(self.vault).as_posix()])
            # One worked example points to its question, which exposes all answers.
            kinds = {u['destination']: u['kind'] for u in record['units'].values()}
            for p, targets in list(self.notes.items()):
                questions = [t for t in targets if kinds.get(t) == 'question']
                if len(questions) == 1 and all(kinds.get(t) in {'question', 'answer'} for t in targets):
                    self.notes[p] = questions
            bundles.append((sid, book, indexed, record['source'], index['manifest_sha256'] == digest(graph_raw)))
        self.desired_paths = set(self.paths.values())
        for sid, book, indexed, label, binding in bundles:
            for origin in indexed:
                target = self.paths[origin]
                original = json.loads(self.read(origin))
                result = copy.deepcopy(original)
                for node in result['nodes']:
                    if isinstance(node.get('text'), str):
                        node['text'] = MD.sub(lambda m: self.rewrite(m, origin, target), node['text'])
                    if node.get('type') == 'file':
                        destinations, anchor = self.resolve(node['file'], origin, vault_first=True)
                        if len(destinations) != 1:
                            raise ValueError('Embedded file maps to multiple notes; review required')
                        node['file'] = destinations[0]
                        if anchor:
                            node['subpath'] = unquote(anchor)
                validate_canvas(result, self.vault, self.desired_paths)
                # Only link fields change; IDs, edges, geometry and all other metadata stay.
                check = copy.deepcopy(result)
                for prior, after in zip(original['nodes'], check['nodes']):
                    for field in ('text', 'file', 'subpath'):
                        if field in prior:
                            after[field] = prior[field]
                        else:
                            after.pop(field, None)
                if check != original:
                    raise ValueError('Unexpected non-link Canvas change')
                protection = self.state.get('preserved_edits', {}).get(target)
                if protection:
                    if protection['origin_sha256'] != digest(self.read(origin)):
                        raise ValueError('Source update conflicts with personal Canvas edits: ' + target)
                    prior = self.read(target)
                    if prior is None:
                        raise ValueError('Published Canvas manually removed: ' + target)
                    self.outputs[target] = prior
                else:
                    self.put(target, encoded(result))
            maps = [self.paths[p] for p in indexed]
            previous = self.state['sources'].get(sid, {}).get('maps', [])
            if set(previous) - set(maps):
                raise ValueError('Published Canvas removal requires reviewed migration')
            self.state['sources'][sid] = {'label': label, 'root': book.relative_to(self.vault).as_posix(),
                'atlas': maps[0], 'maps': maps,
                'origin_paths': {p.relative_to(self.vault).as_posix(): self.paths[p] for p in indexed},
                'source_index_current': binding}
        lines = ['# 来源 Canvas', '', '保留课本原始画布的节点、连线与布局；链接已迁移。', '']
        for sid, info in sorted(self.state['sources'].items()):
            lines.append(f'- [{info["label"]}]({href(ENTRY, info["atlas"])})（{len(info["maps"])} 张）')
        self.put(ENTRY, ('\n'.join(lines) + '\n').encode())
        index_path = 'Mathmap/canvas/索引.md'
        prior = self.read(index_path)
        entry_link = '[课本原始 Canvas](来源Canvas索引.md)'
        if prior is not None and entry_link not in prior.decode():
            self.outputs[index_path] = prior + ('\n\n' + entry_link + '\n').encode()
        self.outputs[STATE] = encoded(self.state)

    def read(self, path):
        if Path(path).is_absolute(): path = Path(path).relative_to(self.vault)
        p = local_path(self.vault, path)
        raw = p.read_bytes() if p.is_file() else None
        self.observed[p.relative_to(self.vault).as_posix()] = digest(raw) if raw is not None else None
        return raw

    def resolve(self, raw, origin, vault_first=False):
        decoded = unquote(raw)
        filename, sep, anchor = decoded.partition('#')
        choices = [self.vault / filename, origin.parent / filename]
        if not vault_first: choices.reverse()
        matches = {p.resolve() for p in choices if p.is_file() or p.resolve() in self.paths or p.resolve() in self.notes}
        if len(matches) != 1:
            raise ValueError('Missing or ambiguous source link: ' + raw)
        source = matches.pop()
        if not source.is_relative_to(self.vault):
            raise ValueError('Link escapes vault: ' + raw)
        self.read(source)
        if source in self.paths:
            targets = [self.paths[source]]
            self.links['canvas'] += 1
        elif source in self.notes:
            targets = self.notes[source]
            self.links['mathmap_note'] += 1
            # Section anchors belong to the original source and may not survive splitting.
            if source in self.note_anchors:
                anchor, sep = quote(self.note_anchors[source], safe=''), True
            elif sep:
                targets = [source.relative_to(self.vault).as_posix()]
        else:
            targets = [source.relative_to(self.vault).as_posix()]
            self.links['source_resource'] += 1
        for target in targets:
            if target not in self.desired_paths and self.read(target) is None:
                raise ValueError('Imported target missing: ' + target)
        return targets, ('#' + anchor if sep else '')

    def rewrite(self, match, origin, target):
        if urlsplit(match[2]).scheme or match[2].startswith('#'):
            return match[0]
        destinations, anchor = self.resolve(match[2], origin)
        return ' · '.join(match[1] + '(' + href(target, d) + anchor + ')' for d in destinations)

    def put(self, path, desired):
        prior = self.read(path)
        baseline = self.state['files'].get(path)
        if prior is None and baseline is not None:
            raise ValueError('Published Canvas manually removed; review required: ' + path)
        if prior is not None:
            if baseline is None:
                raise ValueError('Unknown destination; refusing overwrite: ' + path)
            if digest(prior) != baseline:
                if digest(desired) != baseline:
                    raise ValueError('Source update conflicts with personal Canvas edits: ' + path)
                self.outputs[path] = prior
                return
        self.outputs[path] = desired
        self.state['files'][path] = digest(desired)

    def report(self):
        changes = [p for p, b in self.outputs.items() if digest(b) != self.observed.get(p)]
        return {'mode': 'dry-run', 'applied': False, 'levels': dict(self.counts), 'links': dict(self.links),
                'skipped': self.skipped, 'changes': changes, 'unchanged': len(self.outputs) - len(changes)}

    def apply(self):
        for path, expected in self.observed.items():
            p = local_path(self.vault, path)
            if (digest(p.read_bytes()) if p.is_file() else None) != expected:
                raise RuntimeError('Input or destination changed after planning: ' + path)
        report = self.report()
        if report['changes']:
            backup = self.vault / 'Mathmap/.mathmap-linker/backups' / ('source-canvas-' + _run_id())
            backup.mkdir(parents=True, exist_ok=False)
            _atomic_write_bytes(backup / 'plan.json', encoded(report))
            for name in report['changes']:
                p = local_path(self.vault, name)
                if p.is_file():
                    saved = backup / name
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, saved)
                _atomic_write_bytes(p, self.outputs[name])
            report['backup'] = str(backup)
        return {**report, 'mode': 'apply', 'applied': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vault', type=Path)
    parser.add_argument('--source', action='append', required=True, help='registered-source-id=book-directory')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    try:
        sources = dict(item.split('=', 1) for item in args.source)
        plan = SourceCanvasPlan(args.vault, sources)
        result = plan.apply() if args.apply else plan.report()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(encoded(result))
        print(json.dumps({k: v for k, v in result.items() if k != 'changes'}, ensure_ascii=False))
    except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
