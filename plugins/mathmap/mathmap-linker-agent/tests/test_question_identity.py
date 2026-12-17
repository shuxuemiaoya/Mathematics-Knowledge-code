from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from question_identity import signature, stem
from import_book_graph import BookImport, frontmatter


class QuestionIdentityTests(unittest.TestCase):
    def test_answer_and_source_do_not_define_question(self):
        first = "---\nid: \"Q070000000001\"\n---\n\n1. 求 $f(2)$。\n\n![](解析/A070000000001.md)\n\n## 相关知识点\n\n暂无。\n\n> 来源：甲\n"
        second = "---\nid: \"Q070000000002\"\n---\n\n2、求 $f(2)$。\n\n![](解析/A070000000002.md)\n\n## 相关知识点\n\n暂无。\n\n> 来源：乙\n"
        self.assertEqual(signature(first), signature(second))
        self.assertEqual(stem(first), "求 $f(2)$。")
        self.assertNotEqual(signature(first), signature(second.replace("f(2)", "f(3)")))

    def test_diagrams_are_part_of_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "one.png").write_bytes(b"figure one")
            (root / "two.png").write_bytes(b"figure two")
            first = "观察下图求值。\n\n![](one.png)\n\n## 相关知识点\n"
            second = first.replace("one.png", "two.png")
            self.assertNotEqual(signature(first, root / "Q1.md"), signature(second, root / "Q2.md"))
            self.assertIsNone(signature(first))

    def test_reviewed_reuse_keeps_both_answers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            relative = 'Mathmap/习题/Q070000000001.md'
            target = root / relative
            target.parent.mkdir(parents=True)
            def page(answer, source):
                props = {'id':'Q070000000001', 'kind':'question', 'subject_code':'070',
                         'chapter_classifications':[], 'question_type_classifications':[],
                         'answer_ids':[answer], 'knowledge_points':[],
                         'knowledge_point_scopes':[], '相关知识点':[], '来源':[source],
                         'solution_status':'provided'}
                return frontmatter(props) + '求 $f(2)$。\n\n![](%E8%A7%A3%E6%9E%90/' + answer + '.md)\n'
            first = page('A070000000001', '甲')
            target.write_text(first)
            plan = BookImport.__new__(BookImport)
            plan.vault = root
            plan.pending_bound_questions = {relative: page('A070000000002', '乙').encode()}
            plan.outputs = {}
            plan.reviewed_shared_paths = set()
            plan._merge_bound_questions()
            merged = plan.outputs[relative].decode()
            self.assertIn('A070000000001', merged)
            self.assertIn('A070000000002', merged)
            self.assertIn('来源: ["甲", "乙"]', merged)
            self.assertNotIn('## 相关知识点', merged)
            self.assertNotIn('> 来源：', merged)
            self.assertIn(relative, plan.reviewed_shared_paths)
