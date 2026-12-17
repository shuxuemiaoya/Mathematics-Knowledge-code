from __future__ import annotations

import copy
import json
import unittest

import test_six_folder_import as fixtures
from import_book_graph import link
from mathmap_registry import sha256_bytes
from organization_presentation import metadata_navigation, clean_type_page, props
import repair_source_organization as repair


class OrganizationPresentationTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests('runTest')
        self.fx.setUp()

    def tearDown(self):
        self.fx.tearDown()

    def add_source_exercises(self):
        filename = '组织层/书/习题1.1.md'
        self.fx.write(filename, '## 复习巩固\n\n保留来源练习要求。\n\n![第1题](../../原子层/习题/E.md)\n')
        graph = json.loads((self.fx.source / 'book-graph.json').read_text())
        root = graph['nodes'][0]
        root['children'].remove('e')
        root['children'].append('homework')
        next(n for n in graph['nodes'] if n['key'] == 'e')['parent_key'] = 'homework'
        graph['nodes'].append({'key': 'homework', 'title': '习题1.1', 'layer': 'organizer',
            'parent_key': 'root', 'children': ['e'], 'filename': filename, 'heading_ranges': [[8, 8]]})
        self.fx.write('book-graph.json', json.dumps(graph))
        self.fx.seal()

    def test_membership_is_source_specific_metadata_and_keeps_manual_content(self):
        owner = 'Mathmap/知识点/圆.md'
        text = '---\nid: "K1"\n---\n# 圆\n\n讲解与 #手工标签。\n\n## 所属组织\n\n- [圆 $r>0$](../知识串联/教材甲/圆.md)\n\n## 手工批注\n\n原样保留。\n'
        result = metadata_navigation(text, owner)
        self.assertNotIn('## 所属组织', result)
        self.assertEqual(props(result)['所属组织'], ['[[Mathmap/知识串联/教材甲/圆.md]]'])
        self.assertIn('## 手工批注\n\n原样保留。', result)
        self.assertIn('讲解与 #手工标签。', result)

    def test_question_links_with_math_labels_embed_but_code_stays_literal(self):
        owner = 'Mathmap/题型/圆.md'
        q = 'Mathmap/习题/Q070000000001.md'
        ordinary = link(owner, q, '例 $A(2,-3)$')
        text = '# 圆\n\n- ' + ordinary + '\n\n`' + ordinary + '`\n\n上级：[书](书.md)\n\n## 同一组织的其他视图\n\n- [知识串联](../知识串联/圆.md)\n'
        result = clean_type_page(text, owner, {q})
        self.assertIn('![](../%E4%B9%A0%E9%A2%98/Q070000000001.md)', result)
        self.assertIn('`' + ordinary + '`', result)
        self.assertNotIn('上级：', result)
        self.assertNotIn('同一组织', result)

    def test_fresh_import_preserves_source_exercise_file_and_prose(self):
        self.add_source_exercises()
        importer = self.fx.plan()
        self.assertFalse(importer.errors, importer.errors)
        path = importer.views[('homework', 'question')]
        self.assertTrue(path.endswith('/习题1.1.md'))
        text = importer.outputs[path].decode()
        self.assertIn('## 复习巩固\n\n保留来源练习要求。', text)
        self.assertIn(importer.units['e']['id'], text)
        self.assertNotIn('上级：', text)
        root_text = importer.outputs[importer.views[('root', 'question')]].decode()
        self.assertNotIn(importer.units['q']['id'], root_text)
        importer.apply()
        self.assertEqual(self.fx.plan().report()['changes'], [])

    def test_migration_preserves_atoms_and_is_idempotent(self):
        self.add_source_exercises()
        importer = self.fx.plan()
        importer.apply()
        name = importer.units['k']['destination']
        path = self.fx.vault / name
        path.write_text(path.read_text() + '\n## 所属组织\n\n- [教材A](../题型/教材A/教材A.md)\n\n## 私人笔记\n\n不要删除。\n')
        before = {u['destination']: (self.fx.vault / u['destination']).read_bytes()
                  for u in importer.units.values() if u['kind'] in {'question', 'answer'}}
        proposal = repair.plan(self.fx.vault)
        repair.apply(self.fx.vault, json.loads(repair.packed(proposal)), self.fx.root / 'organization-backup')
        self.assertIn('不要删除。', path.read_text())
        self.assertNotIn('## 所属组织', path.read_text())
        self.assertFalse(path.read_text().endswith('\n\n'))
        for n, raw in before.items():
            self.assertEqual((self.fx.vault / n).read_bytes(), raw)
        self.assertEqual(repair.plan(self.fx.vault)['writes'], {})
        self.assertEqual(self.fx.plan().report()['changes'], [])

    def test_whole_mixed_exercise_page_needs_model_review_and_keeps_knowledge_item(self):
        self.add_source_exercises()
        filename = '组织层/书/习题1.1.md'
        self.fx.write(filename, '## 复习题\n\n![第1题](../../原子层/习题/E.md)\n\n![探究项](../../原子层/知识点/K.md)\n')
        graph = json.loads((self.fx.source / 'book-graph.json').read_text())
        graph['nodes'][0]['children'].remove('k')
        next(n for n in graph['nodes'] if n['key'] == 'k')['parent_key'] = 'homework'
        next(n for n in graph['nodes'] if n['key'] == 'homework')['children'].append('k')
        self.fx.write('book-graph.json', json.dumps(graph))
        self.fx.review['exercise_page_review'] = {'homework': {'review_method': 'llm',
            'sha256': sha256_bytes((self.fx.source / filename).read_bytes()),
            'reason': '原复习题中的概念探究与计算题同属完整题组，保留原页及全部成员。'}}
        self.fx.seal()
        importer = self.fx.plan()
        page = importer.outputs[importer.views[('homework', 'question')]].decode()
        self.assertIn(importer.units['k']['destination'].split('/')[-1], page)
        self.assertIn(importer.units['e']['id'], page)
        self.assertFalse(importer.errors, importer.errors)

    def test_migration_rejects_stale_or_forged_writes(self):
        self.fx.plan().apply()
        proposal = repair.plan(self.fx.vault)
        bad = copy.deepcopy(proposal)
        bad['writes']['outside.md'] = 'not authorized'
        with self.assertRaisesRegex(ValueError, 'stale or forged'):
            repair.apply(self.fx.vault, repair.sealed(bad), self.fx.root / 'bad-backup')
        record = self.fx.vault / 'Mathmap/.mathmap-linker/sources/book-a.json'
        record.write_text(record.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'stale or forged'):
            repair.apply(self.fx.vault, proposal, self.fx.root / 'stale-backup')


if __name__ == '__main__':
    unittest.main()
