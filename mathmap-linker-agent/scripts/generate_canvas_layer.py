#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Plan/apply multi-level knowledge Canvas projections from registered Mathmap sources."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import shutil
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from generate_organization_layer import note_properties
from link_to_mathmap import _atomic_write_bytes, _run_id
from source_inventory import local_path
from atom_contract import CANVAS_LEVELS as LEVELS, canvas_level_name
from canvas_presentation import (projection_paths, lesson_targets, set_canvas_property,
                                 existing_canvas_scopes, current_canvas_targets)

STATE = '.mathmap-linker/canvas-registry.json'
SOURCE_STATE = '.mathmap-linker/source-canvas-registry.json'
KINDS = {'knowledge', 'concept_formula'}
RELATIONS = {'prerequisite': '先修', 'motivates': '引出', 'continuation': '承接', 'references': '引用'}
BEGIN, END = '<!-- mathmap-canvas:begin -->', '<!-- mathmap-canvas:end -->'


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identifier(*values):
    return digest('\0'.join(values).encode())[:20]


def component(value):
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '-', value).strip('. ') or '知识图谱'
    while len(value.encode()) > 110:
        value = value[:-1]
    return value


def link(owner, target, label):
    label = str(label).replace('[', '\\[').replace(']', '\\]').replace('\n', ' ')
    return '[' + label + '](' + quote(os.path.relpath(target, Path(owner).parent), safe='/.-_') + ')'


def validate_canvas(data, vault, available=()):
    """Validate generated and personal elements, including local targets."""
    nodes, edges = data.get('nodes'), data.get('edges')
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError('Canvas 必须有 nodes 和 edges 列表')
    ids = [n.get('id') for n in nodes]
    if any(not isinstance(i, str) or not i for i in ids) or len(ids) != len(set(ids)):
        raise ValueError('Canvas 节点身份无效或重复')
    edge_ids = [e.get('id') for e in edges]
    if any(not isinstance(i, str) or not i for i in edge_ids) or len(edge_ids) != len(set(edge_ids)):
        raise ValueError('Canvas 连线身份无效或重复')
    for n in nodes:
        if any(not isinstance(n.get(k), (int, float)) or isinstance(n[k], bool) or not math.isfinite(n[k]) for k in ('x', 'y', 'width', 'height')) or n['width'] <= 0 or n['height'] <= 0:
            raise ValueError('Canvas 节点坐标或尺寸无效')
        if n.get('type') not in {'file', 'text', 'group', 'link'}:
            raise ValueError('Canvas 节点类型无效')
        if n.get('type') == 'file' or n.get('mathmap_file'):
            reference = n.get('mathmap_file') or n.get('file', '')
            target = local_path(vault, reference)
            if not target.is_file() and reference not in available:
                raise ValueError('Canvas 文件目标不存在: ' + reference)
    for e in edges:
        if e.get('fromNode') not in ids or e.get('toNode') not in ids:
            raise ValueError('Canvas 连线端点不存在')
        if any(e.get(k, 'right') not in {'left', 'right', 'top', 'bottom'} for k in ('fromSide', 'toSide')):
            raise ValueError('Canvas 连线端口无效')


def merge_canvas(desired, previous, baseline):
    """Add new elements without moving or erasing personal layout and notes."""
    if previous is None:
        return desired
    old_nodes = {n['id']: n for n in previous['nodes']}
    old_edges = {e['id']: e for e in previous['edges']}
    wanted_nodes = {n['id']: n for n in desired['nodes']}
    wanted_edges = {e['id']: e for e in desired['edges']}
    if set(baseline['nodes']) - set(wanted_nodes) or set(baseline['edges']) - set(wanted_edges):
        raise ValueError('图谱节点或关系撤回需要单独审核迁移，不删除既有 Canvas 内容')
    # A deliberately deleted generated element is a user edit, not a request
    # for silent resurrection. Review it before modifying that canvas.
    if set(baseline['nodes']) - set(old_nodes) or set(baseline['edges']) - set(old_edges):
        raise ValueError('Canvas 的受管元素被手工移除，需要先审核合并')
    result = copy.deepcopy(previous)
    for node in desired['nodes']:
        prior = old_nodes.get(node['id'])
        if prior:
            if node['id'] not in baseline['nodes'] or prior.get('type') != node['type'] or any(prior.get(k) != node.get(k) for k in ('file', 'mathmap_file')):
                raise ValueError('Canvas 节点身份或文件目标冲突，保留原文件')
            # Update only an untouched generated label, retaining all geometry.
            original = baseline['nodes'][node['id']]
            untouched = prior.get('text') == original.get('text')
            if prior.get('mathmap_file') != original.get('mathmap_file'):
                # A reviewed note rename updates link destinations. Refresh its
                # generated label only when all user-visible wording is intact.
                normalize = lambda t: re.sub(r'\]\([^)]*\)', '](target)', t or '')
                untouched |= normalize(prior.get('text')) == normalize(original.get('text'))
            if node['type'] == 'text' and untouched:
                next(n for n in result['nodes'] if n['id'] == node['id'])['text'] = node['text']
            continue
        node = copy.deepcopy(node)
        def collision(other):
            return (other.get('type') != 'group' and node['x'] < other['x'] + other['width'] + 40 and node['x'] + node['width'] + 40 > other['x'] and node['y'] < other['y'] + other['height'] + 40 and node['y'] + node['height'] + 40 > other['y'])
        while any(collision(other) for other in result['nodes']):
            node['x'] += node['width'] + 80
        result['nodes'].append(node)
    for edge in desired['edges']:
        prior = old_edges.get(edge['id'])
        if prior:
            if edge['id'] not in baseline['edges'] or any(prior[k] != edge[k] for k in ('fromNode', 'toNode', 'label')):
                raise ValueError('Canvas 连线已被手工改写，需要先审核合并')
        else:
            result['edges'].append(edge)
    result['mathmap'] = desired['mathmap']
    return result


def route_edges(nodes, edges):
    """Choose initial Canvas ports around cards; merging retains personal ports."""
    by_id = {n['id']: n for n in nodes}
    vectors = {'left': (-1, 0), 'right': (1, 0), 'top': (0, -1), 'bottom': (0, 1)}
    def port(node, side):
        dx, dy = vectors[side]
        return (node['x'] + node['width'] * (dx + 1) / 2,
                node['y'] + node['height'] * (dy + 1) / 2)
    for edge in edges:
        a, b = by_id[edge['fromNode']], by_id[edge['toNode']]
        obstacles = [n for n in nodes if n['id'] not in {a['id'], b['id']} and n['type'] != 'group']
        def score(sides):
            s, t = sides
            p, q = port(a, s), port(b, t)
            distance = math.dist(p, q)
            amount = min(160, max(70, distance * .3))
            c = tuple(p[i] + vectors[s][i] * amount for i in (0, 1))
            d = tuple(q[i] + vectors[t][i] * amount for i in (0, 1))
            hits = 0
            for step in range(1, 40):
                u = step / 40
                x, y = ((1-u)**3*p[i] + 3*(1-u)**2*u*c[i] + 3*(1-u)*u*u*d[i] + u**3*q[i] for i in (0, 1))
                hits += sum(n['x'] - 12 < x < n['x'] + n['width'] + 12 and n['y'] - 12 < y < n['y'] + n['height'] + 12 for n in obstacles)
            return hits, distance, (s, t) != (edge['fromSide'], edge['toSide'])
        edge['fromSide'], edge['toSide'] = min(((s, t) for s in vectors for t in vectors), key=score)


def project_source(record, graph, prefix, titles, published_paths=None):
    """Project reviewed identities/relations, never raw, possibly stale Canvas links."""
    sid = record['source_id']
    if record['review'].get('source_format') == 'exercise-tree':
        return {}, {'label': record['source'], 'atlas': None, 'maps': [], 'reason': '习题体系来源（exercise-tree）仅组织题型与题目，不生成知识图谱 Canvas。'}
    nodes = {n['key']: n for n in graph['nodes']}
    roots = [n for n in nodes.values() if n['layer'] == 'organizer' and not n.get('parent_key')]
    if len(roots) != 1:
        raise ValueError('知识图谱需要唯一来源根节点')
    root = roots[0]
    def ancestors(key):
        found = []
        while key:
            if key in found or key not in nodes or nodes[key]['layer'] != 'organizer':
                raise ValueError('知识图谱的来源组织归属无效或成环')
            found.append(key)
            key = nodes[key].get('parent_key')
        return found
    def children(node):
        return [nodes[k] for k in node.get('children', []) if nodes[k]['layer'] == 'organizer']
    units = {u['id']: u for u in record['units'].values() if u['kind'] in KINDS}
    if not units:
        return {}, {'label': record['source'], 'atlas': None, 'maps': [], 'reason': '来源没有知识或概念原子，不生成习题或空占位画布。'}
    memberships = {i: set(k for owner in u['owners'] for k in ancestors(owner)) for i, u in units.items()}
    group_ids = {g: u['id'] for g, u in record['units'].items()}
    mapping = record.get('knowledge_refinement', {}).get('group_mapping', {})
    def endpoint(group):
        candidates = mapping.get(group, [group_ids[group]] if group in group_ids else [])
        if len(candidates) != 1:
            raise ValueError('图谱关系端点经拆分后多义，须先审核当前关系: ' + group)
        return candidates[0]
    relations = []
    for e in record['review'].get('relations', []):
        if e['type'] not in RELATIONS:
            continue
        left, right = endpoint(e['from']), endpoint(e['to'])
        if left in units and right in units and left != right:
            if not e.get('evidence'):
                raise ValueError('知识关系缺少审核证据')
            relations.append((left, right, e['type']))
    relations = sorted(set(relations))
    # Topological depth uses prerequisites only. References can legitimately cycle.
    depth, visiting = {}, set()
    incoming = defaultdict(set)
    for left, right, kind in relations:
        if kind == 'prerequisite': incoming[right].add(left)
    def rank(key):
        if key in visiting: raise ValueError('知识先修关系形成循环')
        if key not in depth:
            visiting.add(key)
            depth[key] = max((rank(p) + 1 for p in incoming[key]), default=0)
            visiting.remove(key)
        return depth[key]
    for key in units: rank(key)
    system = component(record['review']['system_name'])
    paths = published_paths or projection_paths(record, graph, prefix, titles)
    atlas = paths[root['key']]
    chapters = [n for n in children(root) if any(n['key'] in m for m in memberships.values())]
    def map_path(level, node):
        if node['key'] not in paths:
            raise ValueError('新增知识层级需要审核 Canvas 命名迁移')
        return paths[node['key']]
    output = {}
    def make(path, level, scope, visible, portals, parent=None):
        cards = [{'id': identifier('header', scope['key']), 'type': 'text', 'text': '# ' + scope['title'] + '\n\n' + record['source'], 'x': 0, 'y': -240, 'width': 700, 'height': 130}]
        if parent:
            cards.append({'id': identifier('parent', scope['key']), 'type': 'text', 'text': link(path, parent, '返回上层知识图谱'), 'x': 780, 'y': -240, 'width': 380, 'height': 100})
        rows = defaultdict(int)
        connected = {i for a, b, _ in relations if a in visible and b in visible for i in (a, b)}
        local_depth = {}
        def local_rank(uid):
            if uid not in local_depth:
                local_depth[uid] = max((local_rank(p) + 1 for p in incoming[uid] if p in visible), default=0)
            return local_depth[uid]
        for uid in sorted(connected, key=lambda i: (local_rank(i), titles[i], i)):
            level_index = local_depth[uid]
            position = rows[level_index]; rows[level_index] += 1
            cards.append({'id': identifier('atom', uid), 'type': 'text', 'mathmap_file': units[uid]['destination'], 'mathmap_atom_id': uid, 'text': link(path, units[uid]['destination'], titles[uid]), 'x': level_index * 600, 'y': position * 300, 'width': 360, 'height': 120, 'color': '2' if units[uid]['kind'] == 'knowledge' else '3'})
        isolated_top = max((n['y'] + n['height'] for n in cards if n['y'] >= 0), default=-100) + 100
        for i, uid in enumerate(sorted(visible - connected, key=lambda i: (titles[i], i))):
            cards.append({'id': identifier('atom', uid), 'type': 'text', 'mathmap_file': units[uid]['destination'], 'mathmap_atom_id': uid, 'text': link(path, units[uid]['destination'], titles[uid]), 'x': i % 3 * 480, 'y': isolated_top + i // 3 * 220, 'width': 360, 'height': 120, 'color': '2' if units[uid]['kind'] == 'knowledge' else '3'})
        bottom = max((n['y'] + n['height'] for n in cards if n['y'] >= 0), default=-100) + 100
        for i, (node, target) in enumerate(portals):
            x, y = (0, bottom + i * 240) if level == 1 else (i % 3 * 500, bottom + i // 3 * 210)
            cards.append({'id': identifier('portal', node['key']), 'type': 'text', 'text': link(path, target, node['title']), 'x': x, 'y': y, 'width': 420, 'height': 130, 'color': '1'})
        edges = [{'id': identifier('relation', left, right, kind), 'fromNode': identifier('atom', left), 'toNode': identifier('atom', right), 'fromSide': 'right', 'toSide': 'left', 'toEnd': 'arrow', 'label': RELATIONS[kind]} for left, right, kind in relations if left in visible and right in visible]
        if level == 1:
            for (a, _), (b, _) in zip(portals, portals[1:]):
                edges.append({'id': identifier('order', a['key'], b['key']), 'fromNode': identifier('portal', a['key']), 'toNode': identifier('portal', b['key']), 'fromSide': 'bottom', 'toSide': 'top', 'toEnd': 'arrow', 'label': '来源编排（非先修）'})
            chapter_for = {uid: next((n['key'] for n in chapters if n['key'] in memberships[uid]), None) for uid in units}
            aggregated = defaultdict(int)
            for left, right, kind in relations:
                a, b = chapter_for[left], chapter_for[right]
                if a and b and a != b: aggregated[(a, b, kind)] += 1
            for (a, b, kind), count in sorted(aggregated.items()):
                edges.append({'id': identifier('chapter-relation', a, b, kind), 'fromNode': identifier('portal', a), 'toNode': identifier('portal', b), 'fromSide': 'right', 'toSide': 'left', 'toEnd': 'arrow', 'label': RELATIONS[kind] + f'（{count}）'})
        route_edges(cards, edges)
        output[path] = {'nodes': cards, 'edges': edges, 'mathmap': {'contract': 'knowledge-canvas/v1', 'source_id': sid, 'level': canvas_level_name(level), 'scope_key': scope['key']}}
    def emit_tree(node, level, parent_path=None):
        path = map_path(level, node)
        child_orgs = [c for c in children(node) if any(c['key'] in m for m in memberships.values())]
        portals = [(c, map_path(level + 1, c)) for c in child_orgs]
        if level == 1:
            visible = {uid for uid in units if not any(c['key'] in memberships[uid] for c in child_orgs)}
        else:
            visible = {uid for uid in units if node['key'] in memberships[uid]}
        make(path, level, node, visible, portals, parent_path)
        for c in child_orgs:
            emit_tree(c, level + 1, path)
    emit_tree(root, 1)
    return output, {'label': record['source'], 'atlas': atlas, 'maps': sorted(output)}


class CanvasPlan:
    def __init__(self, vault, source_ids=None, output='Mathmap', allow_retract=False):
        self.vault = Path(vault).resolve()
        self.root = local_path(self.vault, output)
        self.prefix = self.root.relative_to(self.vault).as_posix()
        self.observed, self.outputs, self.retired = {}, {}, []
        self.allow_retract = allow_retract
        registry_path = f'{self.prefix}/.mathmap-linker/import-registry.json'
        registry = json.loads(self.read(registry_path))
        self.state_path = f'{self.prefix}/{STATE}'
        original = self.read(self.state_path)
        self.state = json.loads(original) if original else {'version': 1, 'sources': {}, 'files': {}, 'generated': {}}
        if self.state.get('version') != 1: raise ValueError('未知 Canvas 登记格式')
        source_state_raw = self.read(f'{self.prefix}/{SOURCE_STATE}')
        source_state = json.loads(source_state_raw) if source_state_raw else {'sources': {}, 'files': {}}
        self.ids = sorted(set(source_ids or registry['sources']))
        if not self.ids or set(self.ids) - set(registry['sources']): raise ValueError('请指定已登记的来源')
        desired = {}
        for sid in self.ids:
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,79}', sid): raise ValueError('来源身份无效')
            record_path = f'{self.prefix}/.mathmap-linker/sources/{sid}.json'
            record_raw = self.read(record_path)
            if digest(record_raw) != registry['files'].get(record_path): raise ValueError('来源记录与登记哈希不一致: ' + sid)
            record = json.loads(record_raw)
            if record['source_id'] != sid or record['review'].get('status') != 'passed': raise ValueError('来源尚未完成入库审核')
            archive_path = f'{self.prefix}/.mathmap-linker/source-archives/{sid}.zip'
            raw = self.read(archive_path)
            if digest(raw) != registry['files'].get(archive_path): raise ValueError('来源归档已变化: ' + sid)
            with zipfile.ZipFile(local_path(self.vault, archive_path)) as archive:
                if record['review'].get('source_format') == 'exercise-tree':
                    from exercise_source import archived_graph
                    original = {name: archive.read(name) for name in archive.namelist()}
                    if {p: digest(b) for p,b in original.items()} != record['input_inventory']:
                        raise ValueError('习题来源归档与冻结记录不符')
                    graph_raw = encoded(archived_graph(record, original))
                else:
                    graph_raw = archive.read('book-graph.json')
                    if digest(graph_raw) != record['input_inventory']['book-graph.json']: raise ValueError('来源目录图与冻结记录不符')
            titles = {}
            for u in record['units'].values():
                if u['kind'] not in KINDS: continue
                raw = self.read(u['destination'])
                if raw is None: raise ValueError('知识原子不存在: ' + u['destination'])
                props = note_properties(local_path(self.vault, u['destination']))
                if props.get('id') != u['id'] or props.get('kind') != u['kind']: raise ValueError('知识原子的身份或类型已变化，须先审核')
                titles[u['id']] = props.get('title') or u['title']
            graph = json.loads(graph_raw)
            published_paths = self.state['sources'].get(sid, {}).get('scope_paths')
            canvases, info = project_source(record, graph, self.prefix, titles, published_paths)
            info['scope_paths'] = published_paths or (projection_paths(record, graph, self.prefix, titles) if info['atlas'] else {})
            atlas = info['atlas']
            if atlas and atlas in source_state['files']:
                if (source_state['sources'].get(sid, {}).get('atlas') != atlas
                        or atlas in self.state['files'] or atlas in self.state['generated']):
                    raise ValueError('一层总图归属冲突，须先审核迁移: ' + atlas)
                source_atlas = self.read(atlas)
                if source_atlas is None:
                    raise ValueError('已有来源总图丢失: ' + atlas)
                validate_canvas(json.loads(source_atlas), self.vault, canvases)
                del canvases[atlas]
                info['maps'].remove(atlas)
            if set(info['maps']) & set(desired): raise ValueError('不同来源的 Canvas 路径重名，请明确区分体系名')
            old_maps = set(self.state['sources'].get(sid, {}).get('maps', []))
            retracted = sorted(old_maps - set(info['maps']))
            if retracted:
                if not self.allow_retract:
                    raise ValueError('撤回或改名已发布画布须单独审核迁移')
                for old_map in retracted:
                    prior_raw = self.read(old_map)
                    if prior_raw is None or digest(prior_raw) != self.state['files'].get(old_map):
                        raise ValueError('待撤回 Canvas 缺失或含手工修改，拒绝删除: ' + old_map)
                    self.retired.append(old_map)
                    self.state['files'].pop(old_map, None)
                    self.state['generated'].pop(old_map, None)
            desired.update(canvases)
            info['source_record_sha256'] = digest(record_raw)
            info['source_graph_sha256'] = digest(graph_raw)
            self.state['sources'][sid] = info
            # Canvas properties are source-backed navigation. Update only this
            # field and its replay metadata; mathematical bodies stay intact.
            pages = {}
            extra_scopes, available = existing_canvas_scopes(
                self.vault, record, graph, info['scope_paths'], self.read, source_state['sources'].get(sid), self.prefix)
            system_root = self.root / '知识串联' / component(record['review']['system_name'])
            for note in sorted(system_root.rglob('*.md')):
                props = note_properties(note)
                if props.get('source_id') != sid:
                    continue
                name = note.relative_to(self.vault).as_posix()
                current = current_canvas_targets(props, available)
                targets = lesson_targets(props, record, graph, info['scope_paths'], info['atlas'], extra_scopes, current)
                if not targets:
                    continue
                raw = self.read(name)
                revised = set_canvas_property(raw.decode(), targets).encode()
                pages[name] = targets
                if revised != raw:
                    self.outputs[name] = revised
                    if name in registry['files']:
                        registry['files'][name] = digest(revised)
                    for overlay in ('lesson_presentation', 'organization_presentation'):
                        page = record.get(overlay, {}).get('pages', {}).get(name, {})
                        if page.get('sha256') == digest(raw):
                            page['sha256'] = digest(revised)
                    if name in record.get('book_reference_updates', {}):
                        record['book_reference_updates'][name] = digest(revised)
            if pages:
                record['canvas_links'] = {'version': 1, 'pages': pages}
                revised_record = encoded(record)
                if revised_record != record_raw:
                    self.outputs[record_path] = revised_record
                    registry['files'][record_path] = digest(revised_record)
                    info['source_record_sha256'] = digest(revised_record)
        for path, data in desired.items():
            prior_raw = self.read(path)
            if prior_raw is not None and path not in self.state['files']:
                raise ValueError('未登记的既有 Canvas，拒绝覆盖: ' + path)
            prior = json.loads(prior_raw) if prior_raw is not None else None
            if prior is not None: validate_canvas(prior, self.vault, desired)
            merged = merge_canvas(data, prior, self.state['generated'].get(path, {'nodes': {}, 'edges': {}}))
            validate_canvas(merged, self.vault, desired)
            for n in merged['nodes']:
                reference = n.get('mathmap_file') or (n.get('file') if n.get('type') == 'file' else None)
                if reference and reference not in self.observed:
                    self.read(reference)
            # Validate normal Markdown navigation relative to the Canvas file.
            for n in merged['nodes']:
                if n.get('type') != 'text': continue
                for target in re.findall(r'\]\(([^)]+)\)', n.get('text', '')):
                    if urlsplit(target).scheme: continue
                    resolved = (self.vault / Path(path).parent / unquote(target).partition('#')[0]).resolve()
                    if not resolved.is_relative_to(self.vault) or (resolved.relative_to(self.vault).as_posix() not in desired and not resolved.is_file()):
                        raise ValueError('Canvas 导航目标不存在: ' + target)
                    relative = resolved.relative_to(self.vault).as_posix()
                    if relative not in desired and relative not in self.observed:
                        self.read(relative)
            self.outputs[path] = prior_raw if prior == merged else encoded(merged)
            self.state['generated'][path] = {k: {n['id']: n for n in data[k]} for k in ('nodes', 'edges')}
            self.state['files'][path] = digest(self.outputs[path])
        index_path = f'{self.prefix}/canvas/索引.md'
        for info in self.state['sources'].values():
            if info['atlas'] and info['atlas'] not in desired and self.read(info['atlas']) is None:
                raise ValueError('已有知识图谱入口丢失: ' + info['atlas'])
        block = BEGIN + '\n\n' + '\n'.join('- ' + link(index_path, info['atlas'], info['label']) for _, info in sorted(self.state['sources'].items()) if info['atlas']) + '\n\n' + END
        header = '# 知识图谱\n\n一层：书籍和学科；二层：章；三层：节；四层及更深层：细分知识点层级（层数不设上限）。'
        prior = self.read(index_path)
        if prior is not None:
            text = prior.decode()
            found = re.search(re.escape(BEGIN) + r'.*?' + re.escape(END), text, re.S)
            if index_path not in self.state['files'] or text.count(BEGIN) != 1 or text.count(END) != 1 or not found or found[0] != self.state.get('index_block'):
                raise ValueError('Canvas 索引的生成区块存在未知或手工修改，保留原文件')
            text = text[:found.start()] + block + text[found.end():]
            text = text.replace('# 知识图谱\n\n一层：全书概览；二层：章／一级专题；三层：节／专题详图。', header, 1)
        else:
            text = header + '\n\n' + block + '\n'
            if self.read(f'{self.prefix}/canvas/来源Canvas索引.md') is not None:
                text += '\n\n[课本原始 Canvas](来源Canvas索引.md)\n'
        self.outputs[index_path] = text.encode()
        self.state['files'][index_path] = digest(self.outputs[index_path])
        self.state['index_block'] = block
        self.outputs[self.state_path] = encoded(self.state)
        if registry_path in self.observed and digest(encoded(registry)) != self.observed[registry_path]:
            self.outputs[registry_path] = encoded(registry)

    def read(self, path):
        file = local_path(self.vault, path)
        raw = file.read_bytes() if file.is_file() else None
        self.observed[path] = digest(raw) if raw is not None else None
        return raw

    def report(self):
        changes = [{'path': p, 'before_sha256': self.observed.get(p), 'sha256': digest(b)} for p, b in self.outputs.items() if digest(b) != self.observed.get(p)]
        changes += [{'path': p, 'before_sha256': self.observed.get(p), 'sha256': None} for p in self.retired]
        counts = {level: 0 for level in LEVELS}
        for p, b in self.outputs.items():
            if not p.endswith('.canvas'): continue
            level = json.loads(b).get('mathmap', {}).get('level')
            if level:
                counts[level] = counts.get(level, 0) + 1
        return {'mode': 'dry-run', 'applied': False, 'source_ids': self.ids, 'levels': counts, 'retired': self.retired, 'changes': changes, 'unchanged': len(self.outputs) - (len(changes) - len(self.retired))}

    def apply(self):
        for path, expected in self.observed.items():
            p = local_path(self.vault, path)
            actual = digest(p.read_bytes()) if p.is_file() else None
            if actual != expected: raise RuntimeError('规划后输入或 Canvas 变化: ' + path)
        report = self.report()
        for level in set(LEVELS) | {k for k, v in report['levels'].items() if v > 0}:
            (self.root / 'canvas' / level).mkdir(parents=True, exist_ok=True)
        if report['changes']:
            backup = self.root / '.mathmap-linker/backups' / ('canvas-' + _run_id())
            backup.mkdir(parents=True, exist_ok=False)
            _atomic_write_bytes(backup / 'plan.json', encoded(report))
            for item in report['changes']:
                p = local_path(self.vault, item['path'])
                if p.is_file():
                    saved = backup / p.relative_to(self.root)
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, saved)
                if item['sha256'] is None:
                    p.unlink()
                    parent = p.parent
                    if parent != self.root / 'canvas' and parent.name not in LEVELS and parent.is_dir() and not any(parent.iterdir()):
                        parent.rmdir()
                else:
                    _atomic_write_bytes(p, self.outputs[item['path']])
            report['backup'] = str(backup)
        return {**report, 'mode': 'apply', 'applied': True}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('vault', type=Path)
    p.add_argument('--output', default='Mathmap')
    p.add_argument('--source-id', action='append')
    p.add_argument('--allow-retract', action='store_true')
    p.add_argument('--apply', action='store_true')
    p.add_argument('--report', type=Path, required=True)
    args = p.parse_args()
    try:
        plan = CanvasPlan(args.vault, args.source_id, args.output, args.allow_retract)
        result = plan.apply() if args.apply else plan.report()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(encoded(result))
        print(json.dumps({k: v for k, v in result.items() if k != 'changes'}, ensure_ascii=False))
    except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile) as error:
        p.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
