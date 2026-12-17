from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from concept_extraction import merge_and_materialize_concepts
from finalize_knowledge import article_body, finalize, knowledge_reviewed_summary
from mathmap_registry import sha256_text


class FinalizeKnowledgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name)
        self.article = "Mathmap/知识点/知识点-样例.md"
        self.path = self.vault / self.article
        self.path.parent.mkdir(parents=True)
        self.body = "设 $s$ 为路程，$t>0$ 为用时。平均速度为 $s/t$。"
        self.text = '---\nid: "K1"\nkind: "knowledge"\ntitle: "样例"\n---\n\n' + self.body + "\n"
        self.path.write_text(self.text)
        self.review = {"kp_file": self.article, "article_sha256": sha256_text(self.body),
                       "focus": {"text": "$v=s/t$（$t>0$）", "excerpt": self.body},
                       "concepts": [{"title": "平均速度", "category": "公式", "excerpt": self.body,
                                     "source": "教材", "definition": self.body}]}

    def test_typed_notes_and_one_focus_are_replayable(self):
        preview = finalize(self.vault, [self.review])
        self.assertEqual(len(preview["changed_paths"]), 3)
        self.assertEqual(knowledge_reviewed_summary(self.vault, self.article)["status"], "pending")
        finalize(self.vault, [self.review], apply=True)
        summary = knowledge_reviewed_summary(self.vault, self.article)
        self.assertEqual(summary["focus"]["path"], "Mathmap/概念或公式/重点/重点-样例.md")
        self.assertEqual(summary["concepts"][0]["path"], "Mathmap/概念或公式/公式/公式-平均速度.md")
        self.assertEqual(self.path.read_text(), self.text)
        self.assertEqual(finalize(self.vault, [self.review])["changed_paths"], [])
        self.path.write_text(self.text.replace("平均速度", "平均速率"))
        self.assertEqual(knowledge_reviewed_summary(self.vault, self.article)["status"], "stale")

    def test_evidence_and_scope_are_checked_before_writing(self):
        definition = self.review["concepts"][0]
        with self.assertRaisesRegex(ValueError, "quoted from the article"):
            finalize(self.vault, [{**self.review, "concepts": [{**definition, "excerpt": "其他文章"}]}], apply=True)
        with self.assertRaisesRegex(ValueError, "One review and one focus"):
            finalize(self.vault, [self.review, self.review], apply=True)
        self.assertFalse((self.vault / "Mathmap/概念或公式").exists())

    def test_title_only_and_legacy_links_do_not_substitute_for_article_review(self):
        merge_and_materialize_concepts(self.vault, [{"title": "旧条目", "source": "教材", "definition": "旧定义。",
                                                     "kp_file": self.article}], link_knowledge=False)
        self.assertEqual(knowledge_reviewed_summary(self.vault, self.article)["concepts"], [])
        self.path.write_text(self.text.replace(self.body, "# 样例\n\n[[其他知识点]]"))
        self.assertEqual(knowledge_reviewed_summary(self.vault, self.article)["status"], "needs-body")
        with self.assertRaisesRegex(ValueError, "no teaching body"):
            finalize(self.vault, [self.review], apply=True)

    def test_training_tail_and_standalone_focus_with_no_extracted_terms(self):
        tail = "\n\n<!-- BEGIN mathmap-knowledge-contribution:source -->\n派生练习\n"
        self.path.write_text(self.text + tail)
        self.assertEqual(article_body(self.path.read_text()), self.body)
        finalize(self.vault, [{**self.review, "concepts": []}], apply=True)
        summary = knowledge_reviewed_summary(self.vault, self.article)
        self.assertEqual(summary["status"], "reviewed")
        self.assertEqual(summary["concepts"], [])
        focus_path = self.vault / summary["focus"]["path"]
        focus_path.write_text(focus_path.read_text().replace("s/t", "t/s"))
        self.assertEqual(knowledge_reviewed_summary(self.vault, self.article)["status"], "stale")
        with self.assertRaisesRegex(ValueError, "unreviewed content"):
            finalize(self.vault, [{**self.review, "concepts": []}], apply=True)
