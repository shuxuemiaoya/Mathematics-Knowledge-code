from __future__ import annotations

import copy
import json
import shutil
import unittest
from urllib.parse import unquote

import test_six_folder_import as fixtures
from generate_canvas_layer import CanvasPlan
from import_source_canvases import SourceCanvasPlan, STATE


class SourceCanvasTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        path = self.fx.source / 'book-graph.json'
        graph = json.loads(path.read_text())
        graph.update(source_sha256='same-textbook-identity', review={'status': 'passed'})
        path.write_text(json.dumps(graph))
        node = {'id': 'one', 'type': 'text', 'text': '', 'x': -100, 'y': 200, 'width': 300, 'height': 150, 'color': '4'}
        self.originals = {}
        for name, text in [('overview.canvas', '[章](chapters/章.canvas)'),
                           ('chapters/章.canvas', '[节](../sections/节.canvas)'),
                           ('sections/节.canvas', '[定义](../../原子层/知识点/K.md) · [例题](课本/教材/原子层/例题/W.md)')]:
            payload = {'nodes': [dict(node, text=text), dict(node, id='two', y=500, text='个人批注')],
                       'edges': [{'id': 'edge', 'fromNode': 'one', 'toNode': 'two', 'label': '原有关系', 'fromSide': 'bottom', 'toSide': 'top'}]}
            self.fx.write('Canvas/' + name, json.dumps(payload, ensure_ascii=False))
            self.originals[name] = payload
        index = {'relation_status': 'passed', 'manifest_sha256': 'older-index-binding',
                 'atlas': {'path': 'overview.canvas'}, 'chapter_maps': [{'path': 'chapters/章.canvas'}],
                 'section_maps': [{'path': 'sections/节.canvas'}]}
        self.fx.write('Canvas/canvas-index.json', json.dumps(index))
        self.fx.seal()
        self.book = self.fx.plan()
        self.book.apply()
        shutil.copytree(self.fx.source, self.fx.vault / '课本/教材')

    def plan(self):
        return SourceCanvasPlan(self.fx.vault, {'book-a': '课本/教材'})

    def test_import_retains_layout_edges_and_migrates_relative_and_vault_links(self):
        plan = self.plan()
        self.assertEqual(plan.report()['levels'], {'一层': 1, '二层': 1, '三层': 1})
        atlas = plan.state['sources']['book-a']['atlas']
        self.assertEqual(atlas.count('/'), 3)
        self.assertNotEqual(atlas.rsplit('/', 1)[-1], 'overview.canvas')
        for name, raw in plan.outputs.items():
            if not name.endswith('.canvas'): continue
            imported = json.loads(raw)
            origin = next(origin for origin, destination in plan.paths.items() if destination == name)
            original = self.originals[origin.relative_to((self.fx.vault / '课本/教材/Canvas').resolve()).as_posix()]
            self.assertEqual(imported['edges'], original['edges'])
            for old, new in zip(original['nodes'], imported['nodes']):
                for field in old:
                    if field != 'text': self.assertEqual(new[field], old[field])
            if '/三层/' in name:
                self.assertIn(unquote(self.book.units['k']['destination']).split('/')[-1], unquote(imported['nodes'][0]['text']))
                self.assertIn(self.book.units['q']['destination'].split('/')[-1], imported['nodes'][0]['text'])
        plan.apply()
        self.assertFalse(self.plan().report()['changes'])

    def test_generated_layer_reuses_published_source_atlas(self):
        source = self.plan()
        source.apply()
        atlas = source.state['sources']['book-a']['atlas']
        atlas_path = self.fx.vault / atlas
        original = atlas_path.read_bytes()
        projection = CanvasPlan(self.fx.vault, ['book-a'])
        self.assertEqual(projection.state['sources']['book-a']['atlas'], atlas)
        self.assertNotIn(atlas, projection.outputs)
        self.assertNotIn(atlas, projection.state['files'])
        projection.apply()
        self.assertEqual(atlas_path.read_bytes(), original)
        self.assertEqual(list(atlas_path.parent.rglob('*.canvas')), [atlas_path])
        self.assertFalse(CanvasPlan(self.fx.vault, ['book-a']).report()['changes'])
        self.assertFalse(self.plan().report()['changes'])

    def test_repeat_preserves_manual_canvas_edits_and_conflicting_source_update_blocks(self):
        plan = self.plan(); plan.apply()
        name = next(p for p in plan.outputs if p.endswith('.canvas'))
        path = self.fx.vault / name
        data = json.loads(path.read_text()); data['nodes'][0]['x'] = -999
        path.write_text(json.dumps(data))
        self.assertFalse(self.plan().report()['changes'])
        source = self.fx.vault / '课本/教材/Canvas/overview.canvas'
        changed = json.loads(source.read_text()); changed['nodes'][0]['y'] += 10
        source.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError, 'personal Canvas edits'): self.plan()
        self.assertEqual(json.loads(path.read_text()), data)

    def test_unknown_canvas_and_removed_published_canvas_require_review(self):
        plan = self.plan()
        name = next(p for p in plan.outputs if p.endswith('.canvas'))
        path = self.fx.vault / name
        path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(plan.outputs[name])
        with self.assertRaisesRegex(ValueError, 'Unknown destination'): self.plan()
        path.unlink(); plan = self.plan(); plan.apply(); path.unlink()
        with self.assertRaisesRegex(ValueError, 'manually removed'): self.plan()

    def test_target_race_prevents_all_writes(self):
        plan = self.plan()
        target = self.fx.vault / self.book.units['k']['destination']
        target.write_text(target.read_text() + '\n个人内容。')
        with self.assertRaisesRegex(RuntimeError, 'changed after planning'): plan.apply()
        self.assertFalse((self.fx.vault / STATE).exists())

    def test_missing_source_link_is_not_silently_imported(self):
        source = self.fx.vault / '课本/教材/Canvas/overview.canvas'
        data = json.loads(source.read_text()); data['nodes'][0]['text'] = '[不存在](missing.canvas)'
        source.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'Missing or ambiguous'): self.plan()

    def test_organization_links_replay_after_book_consolidation(self):
        import consolidate_book_organization as consolidation
        source = self.fx.vault / '课本/教材/Canvas/sections/节.canvas'
        data = json.loads(source.read_text())
        data['nodes'][0]['text'] += ' · [书的结构](../../组织层/书/书.md)'
        source.write_text(json.dumps(data))
        self.plan().apply()
        proposal = consolidation.plan(self.fx.vault)
        consolidation.apply(self.fx.vault, proposal, self.fx.root / 'book-consolidation-backup')
        self.assertFalse(self.plan().report()['changes'])

    def test_naming_migration_retains_manual_source_canvas_and_blocks_changed_source(self):
        from repair_canvas_links import CanvasNamingPlan
        source = self.plan()
        source.apply()
        CanvasPlan(self.fx.vault, ['book-a']).apply()
        name = source.state['sources']['book-a']['atlas']
        path = self.fx.vault / name
        data = json.loads(path.read_bytes())
        data['nodes'][0]['x'] = -4567
        path.write_text(json.dumps(data, ensure_ascii=False))
        CanvasNamingPlan(self.fx.vault).apply()
        replay = self.plan()
        self.assertFalse(replay.report()['changes'])
        self.assertEqual(json.loads(replay.outputs[name]), data)
        origin = self.fx.vault / '课本/教材/Canvas/overview.canvas'
        changed = json.loads(origin.read_bytes())
        changed['nodes'][0]['text'] += '\n来源修订'
        origin.write_text(json.dumps(changed, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, 'personal Canvas edits'):
            self.plan()
