"""Recover the missing native manifest from explicit note metadata and links.

This script only inventories. The separately reviewed decisions own semantics.
"""
from pathlib import Path
from urllib.parse import unquote
import sys, re, json, hashlib

RUN = Path(__file__).resolve().parent
PLUGIN = RUN.parents[1]
sys.path.insert(0, str(PLUGIN / 'scripts'))
from import_book_graph import body, json_bytes
from source_inventory import inventory_files

SOURCE = Path('/Users/oven/Documents/ovenmathmap/高中/课本/【人教版】高中必修 第一册数学电子课本')

def metadata(text):
    header = text.split('---', 2)[1]
    result = {}
    key = None
    for line in header.splitlines():
        if line.startswith('  - '):
            if result[key] is None:
                result[key] = []
            result[key].append(json.loads(line[4:]))
        elif line and not line.startswith(' '):
            key, value = line.split(':', 1)
            result[key] = json.loads(value.strip()) if value.strip() else None
    return result

def main():
    files = inventory_files(SOURCE)
    (RUN / 'source-before.json').write_bytes(json_bytes(files))
    notes = {}
    for f in files:
        if f.endswith('.md'):
            raw = (SOURCE / f).read_text()
            notes[f] = {'file': f, 'meta': metadata(raw), 'body': body(raw)}
    nodes, indexes = [], []
    for f, item in notes.items():
        m = item['meta']
        if '/派生索引/' in f:
            indexes.append({'filename': f, 'title': m.get('title', Path(f).stem), 'derived_keys': []})
            continue
        org = m.get('node_type') == 'organizer'
        nodes.append({'filename': f, 'key': m['organizer_key' if org else 'atom_key'],
            'title': m['title'], 'layer': 'organizer' if org else 'atom',
            'parent_key': m.get('parent_organizer_key' if org else 'owner_key'),
            'organizer_level': m.get('organizer_level'), 'category': m.get('atom_type'),
            'source_range': m.get('source_range', [m.get('source_anchor', 0)] * 2),
            'heading_ranges': m.get('heading_ranges', []), 'children': []})
    by_file = {n['filename']: n for n in nodes}
    by_key = {n['key']: n for n in nodes}
    assert len(by_key) == len(nodes)
    for item in [*nodes, *indexes]:
        if item.get('layer') == 'atom':
            continue
        linked = []
        for raw in re.findall(r'!?\[[^\]]*\]\(([^)]+)\)', notes[item['filename']]['body']):
            target = (SOURCE / Path(item['filename']).parent / unquote(raw)).resolve()
            f = target.relative_to(SOURCE).as_posix()
            assert f in notes, (item['filename'], raw)
            if f in by_file:
                linked.append(by_file[f]['key'])
        item['derived_keys' if 'derived_keys' in item else 'children'] = list(dict.fromkeys(linked))
    fixes = []
    for n in nodes:
        if n['parent_key'] is not None:
            assert n['parent_key'] in by_key, n
            parent = by_key[n['parent_key']]
            if n['key'] not in parent['children']:
                fixes.append({'key': n['key'], 'owner': parent['key'], 'reason': '显式owner_key归属；父页未链接的派生卡片按来源范围补入。'})
                parent['children'].append(n['key'])
    for n in nodes:
        if n['layer'] == 'organizer':
            assert all(by_key[k]['parent_key'] == n['key'] for k in n['children']), n
    graph = {'schema_version': 1, 'manifest_origin': 'reconstructed-from-current-note-metadata-and-explicit-links',
        'source_sha256': next(iter(notes.values()))['meta']['source_sha256'],
        'review': {'status': 'pending', 'reason': '恢复结构清单；语义由独立导入审核决定。'},
        'nodes': nodes, 'derived_indexes': indexes, 'relations': [], 'concept_relations': [], 'atom_concept_links': []}
    (RUN / 'reconstructed-book-graph.json').write_bytes(json_bytes(graph))
    (RUN / 'current-notes.json').write_bytes(json_bytes(notes))
    (RUN / 'manifest-reconstruction.json').write_bytes(json_bytes({'nodes': len(nodes), 'derived_indexes': len(indexes), 'metadata_owner_additions': fixes}))
    diagnostic = []
    for n in sorted(nodes, key=lambda n: (n['source_range'][0], n['filename'])):
        if n['layer'] == 'organizer':
            continue
        b = notes[n['filename']]['body']
        diagnostic.append(f"{n['filename']} | {n['key']} | {n['title']} | {len(b)} chars | {b[:90]!r} | END {b[-90:]!r}")
    (RUN / 'atom-diagnostics.txt').write_text('\n'.join(diagnostic))
    print({'files': len(files), 'markdown': len(notes), 'nodes': len(nodes), 'indexes': len(indexes), 'metadata_owner_additions': len(fixes)})

if __name__ == '__main__':
    main()
