from __future__ import annotations

import copy
import json
import shutil
import unittest
from unittest.mock import patch
from urllib.parse import quote

import test_six_folder_import as fixtures
from canvas_migration_utils import digest, encoded
from update_atom_titles import TitlePlan, FilenameCleanupPlan


class AtomTitleUpdatesTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests(); self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.book = self.fx.plan(); self.book.apply()
        self.old = self.book.units['p']['destination']
        self.new_title = '思考-温度与时间的关系'
        self.new = 'Mathmap/问题袋/' + self.new_title + '.md'
        self.source = self.fx.vault / '课本/教材'
        shutil.copytree(self.fx.source, self.source)
        path = self.source / 'book-graph.json'
        graph = json.loads(path.read_text()); n = next(n for n in graph['nodes'] if n['key'] == 'p'); n['title'] = self.new_title
        path.write_text(json.dumps(graph))
        self.review = {'kind': 'source-title-update-review', 'status': 'passed', 'version': 1,
            'graph_sha256': {'book-a': digest(path.read_bytes())},
            'sources': {'book-a': '课本/教材'}, 'names': [{'source_id': 'book-a', 'id': self.book.units['p']['id'],
                'node_key': 'p', 'title': self.new_title, 'reason': '标题对应温度随时间变化的问题正文。',
                'record_sha256': digest((self.fx.vault / 'Mathmap/.mathmap-linker/sources/book-a.json').read_bytes()),
                'page_sha256': digest((self.fx.vault / self.old).read_bytes()),
                'source_graph_sha256': digest(path.read_bytes()),
                'source_file_sha256': digest((self.source / n['filename']).read_bytes())}]}

    def plan(self): return TitlePlan(self.fx.vault, self.review)

    def test_title_path_and_links_update_with_stable_identity_and_frozen_archive(self):
        archive = self.fx.vault / 'Mathmap/.mathmap-linker/source-archives/book-a.zip'
        before_archive = archive.read_bytes()
        personal = self.fx.vault / 'Mathmap/个人批注.md'
        personal.write_text('---\n引出知识点: ["[[' + self.old + ']]"]\n---\n\n[P](' + quote(self.old.removeprefix('Mathmap/'), safe='/') + ')\n\n个人思路保留。\n')
        plan = self.plan(); plan.apply()
        self.assertFalse((self.fx.vault / self.old).exists())
        page = (self.fx.vault / self.new).read_text()
        self.assertIn(self.book.units['p']['id'], page)
        self.assertIn('温度随时间变化，会得到怎样的函数？', page)
        self.assertIn(self.new, personal.read_text())
        self.assertIn('[思考-温度与时间的关系]', personal.read_text())
        self.assertIn('个人思路保留。', personal.read_text())
        self.assertEqual(archive.read_bytes(), before_archive)
        self.assertFalse(self.plan().report()['writes'])
        self.assertFalse(self.fx.plan().report()['changes'])

    def test_canvas_elements_and_manual_note_content_are_preserved(self):
        p = self.fx.vault / 'Mathmap/canvas/个人.canvas'
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {'nodes': [{'id': 'n', 'type': 'text', 'text': '[P](../' + quote(self.old.removeprefix('Mathmap/'), safe='/') + ')\n\n自定义批注', 'x': -900, 'y': 600, 'width': 500, 'height': 400, 'color': '4'}], 'edges': []}
        p.write_bytes(encoded(data)); self.plan().apply()
        actual = json.loads(p.read_text())
        self.assertEqual(actual['nodes'][0]['x'], -900)
        self.assertEqual(actual['nodes'][0]['color'], '4')
        self.assertIn('自定义批注', actual['nodes'][0]['text'])
        self.assertIn(quote(self.new_title), actual['nodes'][0]['text'])

    def test_review_staleness_unknown_destination_and_race_block_writes(self):
        plan = self.plan()
        (self.fx.vault / self.old).write_text((self.fx.vault / self.old).read_text() + '\n手工修改。')
        with self.assertRaisesRegex(RuntimeError, 'changed after'): plan.apply()
        self.assertFalse((self.fx.vault / self.new).exists())
        with self.assertRaisesRegex(ValueError, 'changed since title review'): self.plan()

    def test_unreviewed_target_collision_is_protected(self):
        (self.fx.vault / self.new).write_text('另一个数学身份。')
        with self.assertRaisesRegex(ValueError, 'already exists'): self.plan()
        self.assertEqual((self.fx.vault / self.new).read_text(), '另一个数学身份。')

    def test_path_only_cleanup_keeps_knowledge_title_and_id(self):
        old = self.book.units['k']['destination']
        new = 'Mathmap/知识点/知识点-K.md'
        graph_path = self.source / 'book-graph.json'
        graph = json.loads(graph_path.read_text())
        node = next(n for n in graph['nodes'] if n['key'] == 'k')
        record = self.fx.vault / 'Mathmap/.mathmap-linker/sources/book-a.json'
        review = copy.deepcopy(self.review)
        review['names'] = [{'source_id': 'book-a', 'id': self.book.units['k']['id'],
            'node_key': 'k', 'title': self.book.units['k']['title'],
            'filename': '知识点-K.md', 'reason': 'Remove the legacy number from the path.',
            'record_sha256': digest(record.read_bytes()),
            'page_sha256': digest((self.fx.vault / old).read_bytes()),
            'source_graph_sha256': digest(graph_path.read_bytes()),
            'source_file_sha256': digest((self.source / node['filename']).read_bytes())}]
        plan = TitlePlan(self.fx.vault, review)
        plan.apply()
        self.assertFalse((self.fx.vault / old).exists())
        page = (self.fx.vault / new).read_text()
        self.assertIn(self.book.units['k']['id'], page)
        self.assertIn('title: "K"', page)
        self.assertFalse(TitlePlan(self.fx.vault, review).report()['writes'])

    def test_bulk_filename_cleanup_rewrites_links_and_replays(self):
        old = self.book.units['k']['destination']
        target = 'Mathmap/知识点/知识点-K.md'
        plan = FilenameCleanupPlan(self.fx.vault)
        self.assertIn(target, [row['after'] for row in plan.renames])
        plan.apply()
        self.assertFalse((self.fx.vault / old).exists())
        moved = (self.fx.vault / target).read_text()
        self.assertIn('定义：f(x)=x。', moved)
        self.assertIn(self.book.units['k']['id'], moved)
        self.assertIn(quote('问题-P.md'), moved)
        self.assertNotIn('P--P148de9c5a7a44d.md', moved)
        self.assertFalse(FilenameCleanupPlan(self.fx.vault).report()['writes'])
        self.assertFalse(self.fx.plan().report()['changes'])

    def test_private_alias_and_literal_code_are_retained(self):
        p = self.fx.vault / 'Mathmap/私人链接.md'
        raw = quote(self.old.removeprefix('Mathmap/'), safe='/')
        p.write_text('[我的温度问题](' + raw + ')\n\n```md\n[P](' + raw + ')\n```\n')
        self.plan().apply()
        text = p.read_text()
        self.assertIn('[我的温度问题]', text)
        self.assertIn('```md\n[P](' + raw + ')\n```', text)

    def test_partial_write_failure_restores_files(self):
        import update_atom_titles as module
        plan = self.plan()
        def snapshot():
            return {str(p.relative_to(self.fx.vault)): p.read_bytes() for p in (self.fx.vault / 'Mathmap').rglob('*') if p.is_file() and 'backups' not in p.parts}
        before = snapshot()
        real_write = module._atomic_write_bytes
        calls, failed = 0, False
        def failing_write(path, data):
            nonlocal calls, failed
            if 'backups' not in path.parts:
                calls += 1
                if calls == 2 and not failed:
                    failed = True
                    raise OSError('simulated storage failure')
            return real_write(path, data)
        with patch.object(module, '_atomic_write_bytes', failing_write):
            with self.assertRaisesRegex(OSError, 'storage failure'): plan.apply()
        self.assertEqual(snapshot(), before)
