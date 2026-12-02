from __future__ import annotations

import copy
import json
import unittest
from unittest.mock import patch

import test_canvas_layer as fixtures
from canvas_presentation import (content_name, allocate_paths, rewrite_links,
                                 rewrite_canvas, set_canvas_property, lesson_targets)
from generate_canvas_layer import CanvasPlan, digest, encoded
from repair_canvas_links import CanvasNamingPlan, REGISTRY, CANVAS
from generate_organization_layer import note_properties


class CanvasPresentationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.CanvasLayerTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fx = self.fixture.fx

    def legacy(self):
        plan = CanvasPlan(self.fx.vault, ['book-a'])
        plan.apply()
        redirects = {p: str(__import__('pathlib').Path(p).with_name('01 旧标题--abc12345.canvas'))
                     for p in plan.outputs if p.endswith('.canvas')}
        for old, new in redirects.items():
            data = rewrite_canvas(json.loads((self.fx.vault / old).read_bytes()), old, redirects, new)
            (self.fx.vault / new).write_bytes(encoded(data))
            (self.fx.vault / old).unlink()
        state = json.loads((self.fx.vault / CANVAS).read_bytes())
        for info in state['sources'].values():
            info.pop('scope_paths', None)
            info['atlas'] = redirects[info['atlas']]
            info['maps'] = [redirects[p] for p in info['maps']]
        state['files'] = {redirects.get(p, p): digest((self.fx.vault / redirects.get(p, p)).read_bytes()) for p in state['files']}
        state['generated'] = {redirects[p]: rewrite_canvas(b, p, redirects, redirects[p]) for p, b in state['generated'].items()}
        state['index_block'] = rewrite_links(state['index_block'], 'Mathmap/canvas/索引.md', redirects)
        (self.fx.vault / CANVAS).write_bytes(encoded(state))
        index = self.fx.vault / 'Mathmap/canvas/索引.md'
        index.write_text(rewrite_links(index.read_text(), 'Mathmap/canvas/索引.md', redirects))
        return redirects

    def test_names_remove_numbering_hashes_and_use_parent_names_for_collisions(self):
        self.assertEqual(content_name('2.4.1 圆的标准方程及其推导--abcdef12'), '圆的标准方程及其推导')
        self.assertEqual(content_name('第二章 直线和圆的方程'), '直线和圆的方程')
        self.assertEqual(content_name('含30°角的直角三角形'), '含三十°角的直角三角形')
        paths = allocate_paths({'a': ('canvas/三层', '1 复习题', ['第一章 函数']),
                                'b': ('canvas/三层', '2 复习题', ['第二章 概率'])})
        self.assertEqual(paths['a'], 'canvas/三层/函数/canvas-复习题.canvas')
        self.assertEqual(paths['b'], 'canvas/三层/概率/canvas-复习题.canvas')

    def test_property_edit_preserves_body_and_other_yaml(self):
        text = '---\r\ntitle: 测试\r\ncanvas:\r\n  - "[[old.canvas]]"\r\ntags: [手工]\r\n---\r\n\r\n正文。\r\n'
        revised = set_canvas_property(text, ['Mathmap/canvas/canvas-测试.canvas'])
        self.assertEqual(revised.split('---\r\n', 2)[2], text.split('---\r\n', 2)[2])
        self.assertIn('tags: [手工]\r\n', revised)
        self.assertIn('[[Mathmap/canvas/canvas-测试.canvas]]', revised)
        self.assertNotIn('old.canvas', revised)
        path = self.fx.root / 'properties.md'
        path.write_bytes(revised.encode())
        self.assertEqual(note_properties(path)['canvas'], ['[[Mathmap/canvas/canvas-测试.canvas]]'])

    def test_links_keep_aliases_anchors_code_and_rebase_moved_canvas(self):
        old, new = 'Mathmap/canvas/旧.canvas', 'Mathmap/canvas/章节/canvas-新.canvas'
        text = '[入口](%E6%97%A7.canvas#节点) [[Mathmap/canvas/旧.canvas|我的名称]] `[[Mathmap/canvas/旧.canvas]]`'
        revised = rewrite_links(text, 'Mathmap/canvas/索引.md', {old: new})
        self.assertIn('[[Mathmap/canvas/章节/canvas-新.canvas|我的名称]]', revised)
        self.assertIn('`[[Mathmap/canvas/旧.canvas]]`', revised)
        rebased = rewrite_links('[知识](../知识点/定义.md)', old, {old: new}, new)
        self.assertIn('../../%E7%9F%A5%E8%AF%86%E7%82%B9/', rebased)

    def test_rename_preserves_manual_geometry_and_replays_without_changes(self):
        old_paths = self.legacy()
        path = self.fx.vault / next(iter(old_paths.values()))
        data = json.loads(path.read_bytes())
        data['nodes'][0]['x'] = -9876
        data['nodes'].append({'id': 'my-note', 'type': 'text', 'text': '手工批注', 'x': -2000, 'y': 1000, 'width': 200, 'height': 100})
        path.write_bytes(encoded(data))
        before = copy.deepcopy(data)
        plan = CanvasNamingPlan(self.fx.vault)
        self.assertEqual(len(plan.redirects), 3)
        self.assertTrue(plan.lesson_links)
        new = plan.redirects[str(path.relative_to(self.fx.vault))]
        plan.apply()
        revised = json.loads((self.fx.vault / new).read_bytes())
        self.assertEqual([(n['id'], n['x'], n['y']) for n in revised['nodes']], [(n['id'], n['x'], n['y']) for n in before['nodes']])
        self.assertEqual(revised['edges'], before['edges'])
        self.assertFalse(CanvasNamingPlan(self.fx.vault).report()['writes'])
        self.assertFalse(CanvasPlan(self.fx.vault).report()['changes'])
        self.assertFalse(self.fx.plan().report()['changes'])

    def test_race_prevents_all_writes(self):
        self.legacy()
        plan = CanvasNamingPlan(self.fx.vault)
        old = next(iter(plan.redirects))
        path = self.fx.vault / old
        path.write_text(path.read_text() + ' ')
        with self.assertRaisesRegex(RuntimeError, 'changed after'):
            plan.apply()
        self.assertTrue(path.is_file())
        self.assertFalse((self.fx.vault / plan.redirects[old]).exists())

    def test_failure_restores_original_names_and_registry(self):
        self.legacy()
        plan = CanvasNamingPlan(self.fx.vault)
        registry_before = (self.fx.vault / REGISTRY).read_bytes()
        from repair_canvas_links import _atomic_write_bytes
        failed = False
        def failing(path, raw):
            nonlocal failed
            if path == self.fx.vault.resolve() / REGISTRY and not failed:
                failed = True
                raise OSError('injected failure')
            return _atomic_write_bytes(path, raw)
        with patch('repair_canvas_links._atomic_write_bytes', side_effect=failing):
            with self.assertRaisesRegex(OSError, 'injected'):
                plan.apply()
        self.assertEqual((self.fx.vault / REGISTRY).read_bytes(), registry_before)
        self.assertTrue(all((self.fx.vault / p).is_file() for p in plan.redirects))
        self.assertFalse(any((self.fx.vault / p).exists() for p in plan.redirects.values()))

    def test_properties_only_uses_detail_and_preserves_authored_canvas_bytes(self):
        canvas = CanvasPlan(self.fx.vault, ['book-a'])
        canvas.apply()
        paths = canvas.state['sources']['book-a']['scope_paths']
        chapter, detail = paths['chapter'], paths['section']
        note = 'Mathmap/知识串联/教材A/函数课时.md'
        text = ('---\nsource_id: book-a\norganizer_role: lesson-unit\n'
                'source_organizer_key: chapter\nknowledge_id: ' + self.fixture.book.units['k']['id'] + '\n'
                'title: K\ntags: [手工]\ncanvas: ["[[' + chapter + ']]"]\n---\n手工教学内容。\n')
        path = self.fx.vault / note
        path.write_text(text)
        registry = json.loads((self.fx.vault / REGISTRY).read_bytes())
        registry['files'][note] = digest(text.encode())
        registry['owners'][note] = ['book-a']
        (self.fx.vault / REGISTRY).write_bytes(encoded(registry))
        detail_path = self.fx.vault / detail
        data = json.loads(detail_path.read_bytes())
        data['nodes'][0]['x'] = -2468
        detail_path.write_bytes(encoded(data))
        canvases_before = {p: (self.fx.vault / p).read_bytes() for p in paths.values()}
        plan = CanvasNamingPlan(self.fx.vault, properties_only=True)
        self.assertFalse(plan.redirects)
        self.assertEqual(plan.link_changes, [{'path': note, 'before': ['[[' + chapter + ']]'], 'after': ['[[' + detail + ']]']}])
        self.assertFalse(any(p.endswith('.canvas') for p in plan.outputs))
        plan.apply()
        self.assertEqual(path.read_text(), set_canvas_property(text, [detail]))
        self.assertEqual(canvases_before, {p: (self.fx.vault / p).read_bytes() for p in paths.values()})
        self.assertFalse(CanvasNamingPlan(self.fx.vault, properties_only=True).report()['writes'])
        generation = CanvasPlan(self.fx.vault)
        self.assertNotIn(note, generation.outputs)
        generation.apply()
        self.assertFalse(CanvasPlan(self.fx.vault).report()['changes'])


class LessonCanvasResolutionTests(unittest.TestCase):
    def setUp(self):
        self.graph = {'nodes': [
            {'key': 'book', 'layer': 'organizer', 'parent_key': None},
            {'key': 'section', 'layer': 'organizer', 'parent_key': 'book'},
            {'key': 'detail', 'layer': 'organizer', 'parent_key': 'section'},
            {'key': 'sibling', 'layer': 'organizer', 'parent_key': 'section'},
        ]}
        self.record = {'units': {
            'k': {'id': 'K-one', 'kind': 'knowledge', 'owners': ['section', 'detail']},
            'other': {'id': 'K-other', 'kind': 'knowledge', 'owners': ['sibling']},
        }}
        self.paths = {'book': '一层/canvas-全书.canvas',
                      'section': '三层/canvas-直线的倾斜角与斜率.canvas',
                      'detail': '四层/canvas-直线的倾斜角与斜率.canvas',
                      'sibling': '四层/canvas-两条直线的关系.canvas'}
        self.props = {'organizer_role': 'lesson-unit', 'source_organizer_key': 'section',
                      'knowledge_id': 'K-one', 'title': '直线的倾斜角与斜率'}

    def targets(self, **kwargs):
        return lesson_targets(self.props, self.record, self.graph, self.paths, self.paths['book'], **kwargs)

    def test_same_named_section_never_masks_its_knowledge_detail(self):
        self.assertEqual(self.targets(), [self.paths['detail']])

    def test_every_knowledge_identity_in_composed_lesson_must_be_covered(self):
        self.props['knowledge_ids'] = ['K-one', 'K-other']
        self.assertEqual(self.targets(), [self.paths['section']])

    def test_same_named_sibling_without_lesson_knowledge_is_rejected(self):
        self.paths['sibling'] = '更深层/canvas-直线的倾斜角与斜率.canvas'
        self.assertEqual(self.targets(), [self.paths['detail']])

    def test_shared_identity_in_different_branches_requires_review(self):
        self.record['units']['k']['owners'].append('sibling')
        self.props['title'] = '共同主题'
        with self.assertRaisesRegex(ValueError, 'Ambiguous lesson Canvas'):
            self.targets()

    def test_retired_identity_keeps_valid_source_map(self):
        self.props['knowledge_id'] = 'retired'
        self.props['source_organizer_key'] = 'detail'
        self.props['title'] = '保留的教学编排'
        self.assertEqual(self.targets(current_targets=['来源图谱/已有图.canvas']), ['来源图谱/已有图.canvas'])

    def test_retired_identity_can_use_existing_exact_source_scope(self):
        self.props['knowledge_id'] = 'retired'
        self.props['source_organizer_key'] = 'detail'
        detail = self.paths.pop('detail')
        self.assertEqual(self.targets(extra_scopes={'detail': detail}, current_targets=[self.paths['section']]), [detail])


if __name__ == '__main__':
    unittest.main()
