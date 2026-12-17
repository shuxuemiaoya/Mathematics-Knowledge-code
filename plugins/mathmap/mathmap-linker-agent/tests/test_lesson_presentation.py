from __future__ import annotations

import copy
import json
import os
import unittest
from unittest.mock import patch

import test_six_folder_import as fixtures
from import_book_graph import frontmatter, link
from audit_book_import import audit
import repair_lesson_presentation as repair


class LessonPresentationTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SixFolderImportTests('runTest')
        self.fx.setUp()
        self.importer = self.fx.plan()
        self.importer.apply()
        self.vault = self.fx.vault
        self.lesson = 'Mathmap/知识串联/教材A/函数课时.md'
        self.k = self.importer.units['k']['destination']
        self.q = self.importer.units['q']['destination']
        self.p = self.importer.units['p']['destination']
        self.e = self.importer.units['e']['destination']
        text = frontmatter({'source_id': 'book-a', 'title': '函数课时', 'organizer_role': 'lesson-unit'})
        text += '# 函数课时\n\n## 知识讲解\n\n' + link(self.lesson, self.k, '', embed=True)
        text += '\n\n## 后置问题\n\n' + link(self.lesson, self.p, '', embed=True)
        text += '\n\n## 先修知识\n\n- ' + link(self.lesson, self.k, '对应关系')
        text += '\n\n## 本节例题与练习\n\n- ' + link(self.lesson, self.e, '独立练习')
        text += '\n- ' + link(self.lesson, self.q, '示范')
        text += '\n\n## 手工教学备注\n\n保留教师补充与 #标签。\n'
        (self.vault / self.lesson).write_text(text)
        self.baseline = repair.prepare(self.vault)
        self.review = {'kind': 'lesson-presentation-review', 'status': 'passed', 'review_method': 'llm',
            'baseline_sha256': self.baseline['artifact_sha256'], 'lessons': {self.lesson: {
                'examples': [self.q], 'teaching_order': [self.k, self.q, self.p], 'exercise_order': [self.e],
                'reason': '保留讲解及示范的连读关系，独立练习留在练习区；不改变原子边界。'}}}

    def tearDown(self):
        self.fx.tearDown()

    def test_reviewed_composition_preserves_atoms_manual_text_and_reimport(self):
        proposal = repair.plan(self.vault, self.baseline, self.review)
        before = {p: (self.vault / p).read_bytes() for p in self.baseline['expected']
                  if p.startswith(('Mathmap/知识点/', 'Mathmap/问题袋/', 'Mathmap/习题/'))}
        text = proposal['writes'][self.lesson]
        self.assertIn('先修知识: ["[[' + self.k + ']]"]', text)
        self.assertNotIn('## 先修知识', text)
        self.assertNotIn('本节例题与练习', text)
        self.assertIn('保留教师补充与 #标签。', text)
        self.assertLess(text.index('### 例题'), text.index('### 后置问题'))
        practice = text.split('## 本节练习')[1]
        self.assertNotIn(os.path.basename(self.q), practice)
        self.assertIn(os.path.basename(self.e), practice)
        backup = self.fx.root / 'lesson-backup'
        repair.apply(self.vault, json.loads(repair.packed(proposal)), backup)
        for name, raw in before.items():
            self.assertEqual((self.vault / name).read_bytes(), raw)
        self.assertTrue((backup / self.lesson).is_file())
        self.assertEqual(repair.prepare(self.vault)['lessons'], [])
        checked = audit(self.vault, 'book-a', source=self.fx.source)
        self.assertTrue(checked['passed'], checked['errors'])
        self.assertEqual(self.fx.plan().report()['changes'], [])

    def test_no_model_review_or_lost_member_blocks_plan(self):
        review = copy.deepcopy(self.review)
        review.pop('review_method')
        with self.assertRaisesRegex(ValueError, 'model-reviewed'):
            repair.plan(self.vault, self.baseline, review)
        review = copy.deepcopy(self.review)
        review['lessons'][self.lesson]['teaching_order'].remove(self.q)
        with self.assertRaisesRegex(ValueError, 'every teaching component'):
            repair.plan(self.vault, self.baseline, review)
        review = copy.deepcopy(self.review)
        review['lessons'][self.lesson]['exercise_order'] = []
        with self.assertRaisesRegex(ValueError, 'every independent exercise'):
            repair.plan(self.vault, self.baseline, review)

    def test_atom_change_or_forged_plan_cannot_overwrite_current_files(self):
        proposal = repair.plan(self.vault, self.baseline, self.review)
        forged = copy.deepcopy(proposal)
        forged['writes'][self.k] = 'unauthorized rewrite'
        with self.assertRaisesRegex(ValueError, 'forged'):
            repair.apply(self.vault, repair.sealed(forged), self.fx.root / 'forged-backup')
        target = self.vault / self.q
        target.write_text(target.read_text() + '\n用户补充。\n')
        with self.assertRaisesRegex(ValueError, 'stale'):
            repair.apply(self.vault, proposal, self.fx.root / 'stale-backup')
        self.assertIn('用户补充。', target.read_text())

    def test_failed_write_rolls_back_lesson_and_registry(self):
        proposal = repair.plan(self.vault, self.baseline, self.review)
        before = {name: (self.vault / name).read_bytes() for name in proposal['writes']}
        write = repair._atomic_write_bytes
        count = 0

        def fail_second(path, data):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError('injected write failure')
            write(path, data)

        with patch.object(repair, '_atomic_write_bytes', side_effect=fail_second):
            with self.assertRaisesRegex(OSError, 'injected'):
                repair.apply(self.vault, proposal, self.fx.root / 'rollback-backup')
        for name, raw in before.items():
            self.assertEqual((self.vault / name).read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
