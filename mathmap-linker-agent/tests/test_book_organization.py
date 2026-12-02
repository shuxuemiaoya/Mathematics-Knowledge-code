from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import test_six_folder_import as fixtures
from import_book_graph import body, link
from generate_organization_layer import compile_layer
from book_organization import rewrite, BEGIN, END
import consolidate_book_organization as consolidation


class BookOrganizationTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests('runTest')
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        graph = json.loads((self.fx.source / 'book-graph.json').read_text())
        children = graph['nodes'][0]['children']
        graph['nodes'][0]['children'] = ['chapter']
        for node in graph['nodes'][1:]:
            node['parent_key'] = 'standard'
        graph['nodes'].extend([
            {'key': 'chapter', 'title': '第二章', 'layer': 'organizer', 'parent_key': 'root',
             'children': ['circle'], 'filename': '组织层/书/第二章.md'},
            {'key': 'circle', 'title': '2.4 圆的方程', 'layer': 'organizer', 'parent_key': 'chapter',
             'children': ['standard'], 'filename': '组织层/书/2.4 圆的方程.md'},
            {'key': 'standard', 'title': '2.4.1 圆的标准方程', 'layer': 'organizer', 'parent_key': 'circle',
             'children': children, 'filename': '组织层/书/2.4.1 圆的标准方程.md'},
        ])
        for name in ['第二章', '2.4 圆的方程', '2.4.1 圆的标准方程']:
            self.fx.write('组织层/书/' + name + '.md', '来源组织。')
        self.fx.write('book-graph.json', json.dumps(graph))
        self.fx.seal()
        self.importer = self.fx.plan()
        self.importer.apply()
        self.vault = self.fx.vault
        self.old = self.importer.views[('circle', 'knowledge')]
        self.book = 'Mathmap/组织层/教材A.md'
        page = self.vault / self.book
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text('---\nsource_id: "book-a"\n---\n# 教材 A\n\n手工导读与 #标签。\n\n' + BEGIN + '\n旧导航\n' + END + '\n\n手工结语。\n')
        self.manual = 'Mathmap/笔记.md'
        (self.vault / self.manual).write_text('---\n所属组织: ["[[' + self.old + ']]"]\n---\n\n' + link(self.manual, self.old, '圆 $r>0$') + '\n\n`[[' + self.old + ']]`\n')
        self.canvas = 'Mathmap/手工图.canvas'
        (self.vault / self.canvas).write_text(json.dumps({'nodes': [
            {'id': 'n', 'type': 'file', 'file': self.old, 'x': -120, 'y': 47, 'width': 300, 'height': 200}], 'edges': []}))

    def test_complete_structure_and_retirement_preserve_reading_and_layout(self):
        proposal = consolidation.plan(self.vault)
        book = proposal['writes'][self.book]
        self.assertIn('## 第二章', book)
        self.assertIn('### 2.4 圆的方程', book)
        self.assertIn('#### 2.4.1 圆的标准方程', book)
        self.assertIn('手工导读与 #标签。', book)
        self.assertIn('手工结语。', book)
        self.assertIn(self.old, proposal['retirements'])
        before = {u['destination']: body((self.vault / u['destination']).read_text()) for u in self.importer.units.values()}
        archive = self.vault / 'Mathmap/.mathmap-linker/source-archives/book-a.zip'
        frozen = archive.read_bytes()
        consolidation.apply(self.vault, json.loads(consolidation.packed(proposal)), self.fx.root / 'book-backup')
        self.assertFalse((self.vault / self.old).exists())
        for name, content in before.items():
            self.assertEqual(body((self.vault / name).read_text()), content)
        self.assertEqual(archive.read_bytes(), frozen)
        manual = (self.vault / self.manual).read_text()
        self.assertIn(self.book + '#2.4 圆的方程', manual)
        self.assertIn('`[[' + self.old + ']]`', manual)
        node = json.loads((self.vault / self.canvas).read_bytes())['nodes'][0]
        self.assertEqual((node['x'], node['y'], node['width'], node['height']), (-120, 47, 300, 200))
        self.assertEqual(node['file'], self.book)
        self.assertEqual(node['subpath'], '#2.4 圆的方程')
        self.assertEqual(consolidation.plan(self.vault)['writes'], {})
        self.assertEqual(consolidation.plan(self.vault)['retirements'], {})
        self.assertEqual(self.fx.plan().report()['changes'], [])
        self.assertEqual(compile_layer(self.vault / 'Mathmap')[Path('组织层/教材A.md')], (self.vault / self.book).read_bytes())

    def test_generator_exposes_deep_structure_before_migration(self):
        files = compile_layer(self.vault / 'Mathmap')
        book = files[Path('组织层/教材A.md')].decode()
        self.assertIn('#### 2.4.1 圆的标准方程', book)
        self.assertNotIn(link(self.book, self.old, 'unused').partition('](')[2], book)

    def test_literal_code_is_preserved_while_live_yaml_links_move(self):
        redirects = {self.old: {'destination': self.book, 'anchor': '2.4 圆的方程'}}
        text = (self.vault / self.manual).read_text()
        result = rewrite(text, self.manual, redirects)
        self.assertIn('[[' + self.book + '#2.4 圆的方程]]', result)
        self.assertIn('圆 $r>0$', result)
        self.assertIn('`[[' + self.old + ']]`', result)

    def test_stale_input_and_forged_retirement_are_blocked(self):
        proposal = consolidation.plan(self.vault)
        forged = copy.deepcopy(proposal)
        forged['retirements']['Mathmap/知识点/不应删除.md'] = next(iter(proposal['retirements'].values()))
        with self.assertRaisesRegex(ValueError, 'stale or forged'):
            consolidation.apply(self.vault, consolidation.sealed(forged), self.fx.root / 'bad-backup')
        old = self.vault / self.old
        old.write_text(old.read_text() + '\n新增手工说明。\n')
        with self.assertRaisesRegex(ValueError, 'stale or forged'):
            consolidation.apply(self.vault, proposal, self.fx.root / 'stale-backup')
        self.assertIn('新增手工说明。', old.read_text())

    def test_generated_canvas_proof_survives_record_consolidation(self):
        from generate_canvas_layer import CanvasPlan
        CanvasPlan(self.vault, ['book-a']).apply()
        proposal = consolidation.plan(self.vault)
        consolidation.apply(self.vault, proposal, self.fx.root / 'canvas-book-backup')
        self.assertEqual(CanvasPlan(self.vault, ['book-a']).report()['changes'], [])

    def test_failure_after_retirement_restores_notes_and_registry(self):
        proposal = consolidation.plan(self.vault)
        names = set(proposal['writes']) | set(proposal['retirements'])
        before = {n: (self.vault / n).read_bytes() if (self.vault / n).is_file() else None for n in names}
        write = consolidation._atomic_write_bytes
        failed = False

        def fail_registry(path, content):
            nonlocal failed
            if str(path).endswith('import-registry.json') and not failed:
                failed = True
                raise OSError('injected registry failure')
            return write(path, content)

        with patch.object(consolidation, '_atomic_write_bytes', side_effect=fail_registry):
            with self.assertRaisesRegex(OSError, 'injected'):
                consolidation.apply(self.vault, proposal, self.fx.root / 'rollback-backup')
        for name, raw in before.items():
            path = self.vault / name
            self.assertEqual(path.read_bytes() if path.is_file() else None, raw)


if __name__ == '__main__':
    unittest.main()
