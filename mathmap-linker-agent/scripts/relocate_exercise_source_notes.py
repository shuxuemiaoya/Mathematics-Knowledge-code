#!/usr/bin/env python3
"""Move exercise-source guide notes under the two public type dimensions.

Preview by default; --apply backs up every changed page and checks hashes again.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

from canvas_migration_utils import digest, encoded
from import_book_graph import json_bytes
from update_atom_titles import TitlePlan


DIMENSIONS = {'按章节分类', '按题型分类'}


class ExerciseSourceNotesPlan(TitlePlan):
    def __init__(self, vault):
        self.vault = Path(vault).resolve()
        self.root = self.vault / 'Mathmap'
        self.expected, self.outputs, self.renames = {}, {}, []
        self.registry_path = 'Mathmap/.mathmap-linker/import-registry.json'
        self.registry = json.loads(self.read(self.registry_path))
        self.names, self.redirects = {}, {}
        self.pathmap, self.contents = self.redirects, self.outputs
        self.source_directories = []
        self.review = {'kind': 'exercise-source-notes-path-review', 'version': 1,
                       'reason': 'Keep only chapter and type dimensions under 题型.',
                       'moves': self.renames}
        for folder in sorted((self.root / '题型').iterdir()):
            if not folder.is_dir() or folder.name in DIMENSIONS:
                continue
            self.source_directories.append(folder)
            files = sorted(p for p in folder.rglob('*') if p.is_file())
            if not files:
                continue
            owners = {sid for p in files for sid in self.registry['owners'].get(p.relative_to(self.vault).as_posix(), [])}
            if len(owners) != 1:
                raise ValueError('Source-note directory has ambiguous ownership: ' + str(folder))
            sid = owners.pop()
            record_path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
            record_raw = self.read(record_path)
            if record_raw is None or digest(record_raw) != self.registry['files'].get(record_path):
                raise ValueError('Source record changed: ' + sid)
            record = json.loads(record_raw)
            projection = record.get('review', {}).get('question_type_projection', {})
            if record.get('review', {}).get('source_format') != 'exercise-tree' or not projection:
                raise ValueError('Unexpected non-exercise source directory: ' + str(folder))
            topic = '综合训练' if record.get('unified_type_migration') else projection['name']
            destination_root = self.root / '题型' / '按题型分类' / topic / '来源说明' / folder.name
            for page in files:
                old = page.relative_to(self.vault).as_posix()
                new = (destination_root / page.relative_to(folder)).relative_to(self.vault).as_posix()
                raw = self.read(old)
                if (self.registry['files'].get(old) != digest(raw)
                        or self.registry['owners'].get(old) != [sid]):
                    raise ValueError('Source note is modified, shared, or unregistered: ' + old)
                if self.read(new) is not None or new in self.redirects.values():
                    raise ValueError('Source note destination already exists: ' + new)
                self.redirects[old] = new
                self.names[old] = ('', '')
                self.renames.append({'before': old, 'after': new, 'source_id': sid, 'kind': 'source_note',
                                     'sha256': digest(raw)})
        self.review_sha = digest(encoded(self.review))
        if not self.renames:
            return
        self.inventory = {p.relative_to(self.vault).as_posix() for p in self.root.rglob('*')
                          if p.is_file() and '/.mathmap-linker/backups/' not in p.relative_to(self.vault).as_posix()}
        self.inventory.update(self.redirects.values())
        self.triggers = {token for p in self.redirects for token in (Path(p).stem, quote(Path(p).stem, safe=''))}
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
                original = json.loads(raw)
                changed = self.transform_json(original, name)
                if changed != original:
                    self.outputs[name] = encoded(changed)
            else:
                new_name = self.redirects.get(name, name)
                revised = self.rewrite(raw.decode(), name, new_name)
                if revised.encode() != raw or new_name != name:
                    self.outputs[new_name] = revised.encode()
        by_source = defaultdict(list)
        for row in self.renames:
            by_source[row['source_id']].append(row)
        for sid, rows in by_source.items():
            path = f'Mathmap/.mathmap-linker/sources/{sid}.json'
            original = json.loads(self.read(path))
            updated = self.transform_json(original, path)
            overlay = updated.setdefault('title_updates', {'version': 1,
                'origin_inventory_sha256': self.registry['sources'][sid]['inventory_sha256'],
                'base_review_sha256': digest(json_bytes(original['review'])),
                'units': {}, 'redirects': {}, 'reviews': []})
            overlay['reviews'].append(self.review_sha)
            overlay['redirects'].update({r['before']: r['after'] for r in rows})
            for unit in updated['units'].values():
                if unit['kind'] == 'guide' and unit['destination'] in {r['after'] for r in rows}:
                    overlay['units'][unit['id']] = {'title': unit['title'], 'destination': unit['destination']}
            updated['source_notes_migration'] = {'version': 1, 'review_sha256': self.review_sha,
                                                 'moved_files': len(rows)}
            self.outputs[path] = json_bytes(updated)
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
                record = f'Mathmap/.mathmap-linker/sources/{sid}.json'
                if record in self.outputs and 'source_record_sha256' in info:
                    info['source_record_sha256'] = digest(self.outputs[record])
            if updated != original:
                self.outputs[name] = encoded(updated)
        for old, new in self.redirects.items():
            self.registry['owners'][new] = self.registry['owners'].pop(old)
            self.registry['files'].pop(old)
            self.registry['files'][new] = digest(self.outputs[new])
        for name, data in self.outputs.items():
            if name in self.registry['files']:
                self.registry['files'][name] = digest(data)
        self.outputs[self.registry_path] = json_bytes(self.registry)
        for name in self.outputs:
            if name not in self.expected:
                self.read(name)

    def apply(self):
        result = super().apply()
        for folder in self.source_directories:
            for child in sorted((p for p in folder.rglob('*') if p.is_dir()),
                                key=lambda p: len(p.parts), reverse=True):
                if not any(child.iterdir()):
                    child.rmdir()
            if not any(folder.iterdir()):
                folder.rmdir()
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vault', type=Path)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    plan = ExerciseSourceNotesPlan(args.vault)
    result = plan.apply() if args.apply else plan.report()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_bytes(encoded(result))
    print(json.dumps({'moved': len(plan.renames), 'writes': len(result['writes']),
                      'applied': result['applied']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
