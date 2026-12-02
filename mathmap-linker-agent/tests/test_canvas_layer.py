from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

import test_six_folder_import as fixtures
import refine_knowledge as refine
from generate_canvas_layer import CanvasPlan, LEVELS, STATE, identifier, merge_canvas, project_source, route_edges


class CanvasLayerTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.fx.independent_concept()
        path = self.fx.source / 'book-graph.json'
        graph = json.loads(path.read_text())
        old_children = graph['nodes'][0]['children']
        graph['nodes'][0]['children'] = ['chapter']
        for n in graph['nodes'][1:]:
            n['parent_key'] = 'section'
        graph['nodes'].extend([
            {'key': 'chapter', 'title': '函数', 'layer': 'organizer', 'parent_key': 'root', 'children': ['section'], 'filename': '组织层/章.md'},
            {'key': 'section', 'title': '函数的定义', 'layer': 'organizer', 'parent_key': 'chapter', 'children': old_children, 'filename': '组织层/节.md'}])
        self.fx.write('组织层/章.md', '来源章节。')
        self.fx.write('组织层/节.md', '来源小节。')
        path.write_text(json.dumps(graph))
        self.fx.seal()
        self.book = self.fx.plan()
        self.book.apply()

    def canvas(self):
        return CanvasPlan(self.fx.vault, ['book-a'])

    def test_three_levels_use_imported_notes_and_no_exercise_or_problem_cards(self):
        plan = self.canvas()
        self.assertEqual(plan.report()['levels'], dict.fromkeys(LEVELS, 1))
        for level in LEVELS:
            self.assertTrue((self.fx.vault / 'Mathmap/canvas' / level).is_dir())
        all_canvases = [json.loads(b) for p, b in plan.outputs.items() if p.endswith('.canvas')]
        targets = {n['mathmap_file'] for c in all_canvases for n in c['nodes'] if n.get('mathmap_atom_id')}
        self.assertEqual(targets, {self.book.units[g]['destination'] for g in ('k', 'c')})
        self.assertTrue(all(n['type'] == 'text' for c in all_canvases for n in c['nodes']))
        self.assertFalse(any('/习题/' in p or '/问题袋/' in p for p in targets))
        self.assertFalse((self.fx.vault / 'Mathmap' / STATE).exists())
        plan.apply()
        self.assertFalse(self.canvas().report()['changes'])

    def test_only_reviewed_semantic_edges_are_projected(self):
        self.fx.review['relations'].append({'from': 'k', 'to': 'c', 'type': 'prerequisite', 'evidence': '概念卡使用讲解中的定义。'})
        self.fx.review['relations'].append({'from': 'k', 'to': 'c', 'type': 'motivates', 'evidence': '由知识解释引出概念。'})
        self.fx.plan().apply()
        plan = self.canvas()
        for path, data in plan.outputs.items():
            if '/canvas/三层/' not in path: continue
            edges = json.loads(data)['edges']
            self.assertEqual({e['label'] for e in edges}, {'先修', '引用', '引出'})
            edge = next(e for e in edges if e['label'] == '先修')
            self.assertEqual(edge['fromNode'], identifier('atom', self.book.units['k']['id']))
            self.assertEqual(edge['toNode'], identifier('atom', self.book.units['c']['id']))

    def test_manual_positions_notes_edges_and_index_notes_are_preserved(self):
        plan = self.canvas()
        plan.apply()
        name = next(p for p in plan.outputs if '/canvas/二层/' in p)
        path = self.fx.vault / name
        data = json.loads(path.read_text())
        node = next(n for n in data['nodes'] if n.get('mathmap_atom_id'))
        node['x'], node['y'], node['width'], node['color'] = -600, 900, 600, '6'
        data['nodes'].append({'id': 'personal', 'type': 'text', 'text': '手工思路', 'x': -2000, 'y': 1200, 'width': 200, 'height': 100})
        data['edges'].append({'id': 'personal-edge', 'fromNode': 'personal', 'toNode': node['id'], 'label': '我的关联'})
        path.write_text(json.dumps(data, ensure_ascii=False))
        index = self.fx.vault / 'Mathmap/canvas/索引.md'
        index.write_text(index.read_text() + '\n我的阅读批注。\n')
        self.canvas().apply()
        self.assertEqual(json.loads(path.read_text()), data)
        self.assertIn('我的阅读批注。', index.read_text())
        self.assertFalse(self.canvas().report()['changes'])

    def test_reviewed_knowledge_rename_updates_links_without_losing_personal_layout(self):
        plan = self.canvas()
        plan.apply()
        name = next(p for p in plan.outputs if '/canvas/三层/' in p)
        path = self.fx.vault / name
        data = json.loads(path.read_text())
        kid = self.book.units['k']['id']
        node = next(n for n in data['nodes'] if n.get('mathmap_atom_id') == kid)
        node['x'] = -1500
        path.write_text(json.dumps(data, ensure_ascii=False))
        baseline = refine.prepare(self.fx.vault, 'book-a')
        review = {'version': 1, 'kind': 'knowledge-refinement-review', 'status': 'passed', 'source_id': 'book-a',
                  'baseline_sha256': baseline['artifact_sha256'], 'operations': [
                      {'action': 'keep', 'review_method': 'llm', 'old_ids': [kid], 'reason': '保留完整定义，使用内容名称。',
                       'learning_objective': '理解恒等函数。', 'recommended_title': '恒等函数'}]}
        result = refine.RefinementPlan(self.fx.vault, baseline, review).result()
        refine.apply(self.fx.vault, result, self.fx.root / 'canvas-rename-backup')
        self.canvas().apply()
        updated = next(n for n in json.loads(path.read_text())['nodes'] if n.get('mathmap_atom_id') == kid)
        self.assertEqual(updated['x'], -1500)
        self.assertTrue(Path(updated['mathmap_file']).stem.startswith('恒等函数'))
        self.assertTrue(updated['text'].startswith('[恒等函数]('))
        self.assertFalse(self.canvas().report()['changes'])

    def test_unknown_existing_canvas_is_not_adopted_or_overwritten(self):
        plan = self.canvas()
        name = next(p for p in plan.outputs if p.endswith('.canvas'))
        path = self.fx.vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"nodes": [], "edges": []}')
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, '未登记'):
            self.canvas()
        self.assertEqual(path.read_bytes(), before)

    def test_planning_race_prevents_all_canvas_writes(self):
        plan = self.canvas()
        note = self.fx.vault / self.book.units['k']['destination']
        note.write_text(note.read_text() + '\n手工补充。\n')
        with self.assertRaisesRegex(RuntimeError, '规划后'):
            plan.apply()
        self.assertFalse(list((self.fx.vault / 'Mathmap/canvas').rglob('*.canvas')))
        self.assertFalse((self.fx.vault / 'Mathmap' / STATE).exists())

    def test_manual_generated_deletion_and_semantic_retraction_require_review(self):
        plan = self.canvas()
        name = next(p for p in plan.outputs if '/canvas/三层/' in p)
        desired = json.loads(plan.outputs[name])
        baseline = {k: {n['id']: n for n in desired[k]} for k in ('nodes', 'edges')}
        removed = copy.deepcopy(desired)
        removed['nodes'].pop()
        with self.assertRaisesRegex(ValueError, '手工移除'):
            merge_canvas(desired, removed, baseline)
        with self.assertRaisesRegex(ValueError, '撤回'):
            merge_canvas(removed, desired, baseline)

    def test_new_nodes_avoid_existing_manual_layout(self):
        first = {'id': 'first', 'type': 'text', 'text': '既有知识', 'x': 0, 'y': 0, 'width': 420, 'height': 220}
        prior = {'nodes': [first], 'edges': []}
        added = dict(first, id='new', text='新增知识')
        desired = {'nodes': [first, added], 'edges': [], 'mathmap': {'level': '二层'}}
        merged = merge_canvas(desired, prior, {'nodes': {'first': first}, 'edges': {}})
        self.assertEqual(merged['nodes'][0], first)
        self.assertGreaterEqual(merged['nodes'][1]['x'], first['x'] + first['width'] + 40)

    def test_initial_edges_route_around_intervening_cards(self):
        nodes = [{'id': str(i), 'type': 'text', 'x': i * 300, 'y': 0, 'width': 200, 'height': 120} for i in range(3)]
        original = copy.deepcopy(nodes)
        edge = {'id': 'relation', 'fromNode': '0', 'toNode': '2', 'fromSide': 'right', 'toSide': 'left'}
        route_edges(nodes, [edge])
        self.assertNotEqual((edge['fromSide'], edge['toSide']), ('right', 'left'))
        self.assertEqual(nodes, original)

    def test_changed_source_archive_blocks_graph_projection(self):
        path = self.fx.vault / 'Mathmap/.mathmap-linker/source-archives/book-a.zip'
        path.write_bytes(path.read_bytes() + b'changed')
        with self.assertRaisesRegex(ValueError, '归档已变化'):
            self.canvas()
        self.assertFalse(list((self.fx.vault / 'Mathmap/canvas').rglob('*.canvas')))

    def test_ambiguous_split_and_prerequisite_cycles_are_not_inferred(self):
        record = json.loads((self.fx.vault / 'Mathmap/.mathmap-linker/sources/book-a.json').read_text())
        graph = json.loads((self.fx.source / 'book-graph.json').read_text())
        titles = {u['id']: u['title'] for u in record['units'].values()}
        record['review']['relations'] = [{'from': 'k', 'to': 'c', 'type': 'prerequisite', 'evidence': '定义依赖。'}, {'from': 'c', 'to': 'k', 'type': 'prerequisite', 'evidence': '反向依赖。'}]
        with self.assertRaisesRegex(ValueError, '循环'):
            project_source(record, graph, 'Mathmap', titles)
        record['review']['relations'].pop()
        record['knowledge_refinement'] = {'group_mapping': {'k': ['K-one', 'K-two']}}
        with self.assertRaisesRegex(ValueError, '多义'):
            project_source(record, graph, 'Mathmap', titles)

    def test_source_without_knowledge_leaves_three_empty_folders(self):
        self.fx.review['nodes']['原子层/知识点/K.md']['pieces'][0]['kind'] = 'guide'
        self.fx.review['nodes']['原子层/概念/C.md'] = {'sha256': self.fx.review['nodes']['原子层/概念/C.md']['sha256'], 'reason': '定义摘录随原文保留。', 'alias_to': 'k'}
        self.fx.review['relations'] = []
        # Separate temporary vault: do not silently change a published identity.
        self.fx.vault = self.fx.root / 'exercise-only-vault'
        self.fx.vault.mkdir()
        self.fx.plan().apply()
        plan = self.canvas()
        self.assertEqual(plan.report()['levels'], dict.fromkeys(LEVELS, 0))
        plan.apply()
        self.assertFalse(list((self.fx.vault / 'Mathmap/canvas').rglob('*.canvas')))
        for level in LEVELS: self.assertTrue((self.fx.vault / 'Mathmap/canvas' / level).is_dir())

    def test_deeper_organizer_levels_project_unbounded_hierarchy(self):
        path = self.fx.source / 'book-graph.json'
        graph = json.loads(path.read_text())
        section = next(n for n in graph['nodes'] if n['key'] == 'section')
        atom_children = section['children']
        section['children'] = ['sub1']
        for n in graph['nodes']:
            if n['key'] in atom_children:
                n['parent_key'] = 'sub2'
        graph['nodes'].extend([
            {'key': 'sub1', 'title': '四层细分', 'layer': 'organizer', 'parent_key': 'section', 'children': ['sub2'], 'filename': '组织层/四层.md'},
            {'key': 'sub2', 'title': '五层细分', 'layer': 'organizer', 'parent_key': 'sub1', 'children': atom_children, 'filename': '组织层/五层.md'},
        ])
        self.fx.write('组织层/四层.md', '四层组织。')
        self.fx.write('组织层/五层.md', '五层组织。')
        path.write_text(json.dumps(graph))
        self.fx.seal()
        self.fx.vault = self.fx.root / 'deep-vault'
        self.fx.vault.mkdir()
        self.fx.plan().apply()
        plan = self.canvas()
        self.assertEqual(plan.report()['levels'], {'一层': 1, '二层': 1, '三层': 1, '四层': 1, '五层': 1})
        plan.apply()
        for level in ('一层', '二层', '三层', '四层', '五层'):
            self.assertTrue((self.fx.vault / 'Mathmap/canvas' / level).is_dir())
        self.assertFalse(self.canvas().report()['changes'])

