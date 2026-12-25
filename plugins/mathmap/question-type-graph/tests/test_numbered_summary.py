import json
import tempfile
import unittest
from pathlib import Path
from question_type_graph.summary_units import bind_units, render
from question_type_graph.common import ConfigurationError


class NumberedSummaryTests(unittest.TestCase):
    def test_one_source_file_with_inline_detail_and_bound_example(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            graph = root / "book"
            section = graph / "1.1"
            section.mkdir(parents=True)
            raw = root / "raw.md"
            raw.write_text("定义\n特别提醒\n例3-4 下列结论正确的是\n")
            entry = {"key": "K3", "output": "1.1/知识点3 共线向量与共面向量.md", "title": "共线向量与共面向量"}
            (root / "hierarchy-manifest.json").write_text(json.dumps({"source_markdown": str(raw), "entries": [entry]}))
            q = section / "例题/Q123.md"
            q.parent.mkdir()
            q.write_text("例 3-4")
            (root / "question-type-manifest.json").write_text(json.dumps({"questions": [
                {"id": "K3:q4", "output": str(q), "number": "3-4", "source_note_key": "K3"}]}))
            profile = {"title": "教材帮", "paths": {"staging_root": str(root), "vault_root": str(root),
                                                     "graph_root": str(graph)}}
            unit = {"entry": "K3", "number": 3, "section": "1.1", "pdf_pages": [12], "printed_pages": ["003"],
                    "examples": ["3-4"], "blocks": [{"lines": [1, 2]}, {"example": "3-4"}]}
            adapter = {"knowledge": {"summary_units": [unit]}}
            render(profile, adapter)
            render(profile, adapter)
            text = (graph / entry["output"]).read_text()
            self.assertIn('知识属性: "总结"', text)
            self.assertIn('定义\n特别提醒', text)
            self.assertIn('![[book/1.1/例题/Q123.md]]', text)
            self.assertEqual(len(list(graph.rglob("*.md"))), 2)
            unit["examples"].append("3-5")
            with self.assertRaisesRegex(ConfigurationError, "原图例号"):
                render(profile, adapter)
            self.assertEqual((graph / entry["output"]).read_text(), text)

    def test_clean_next_book_binds_new_lines_and_pages_without_a_manual_unit(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hierarchy = {"entries": [{"key": "s", "title": "1.1 测试"},
                                     {"key": "u", "parent": "s", "title": "知识点 2 线性运算",
                                      "start_line": 2, "end_line": 5}]}
            content = {"questions": [{"number": "2-3", "source_note_key": "u",
                                      "source_markdown_line": 4, "source_end_line": 4}]}
            (root / "hierarchy-coverage-manifest.json").write_text(json.dumps(
                {"notes": [{"key": "u", "source_line_map": [2, 3, 4, 5]}]}))
            (root / "source-provenance-index.json").write_text(json.dumps(
                {"sources": [{"role": "combined", "line_map": {"2": [{"source_page": 12}]}}]}))
            result = bind_units({"printed_page_offset": -9}, hierarchy, content, root,
                                ["节", "知识点 2 线性运算", "注意", "例2-3 如图", "解析"])
            self.assertEqual(result[0]["blocks"], [{"lines": [3, 3]}, {"example": "2-3"}])
            self.assertEqual(result[0]["printed_pages"], ["003"])

    def test_inherit_knowledge_item_question_type(self):
        from question_type_graph.content import resolve_question_type

        note_entry = {"key": "k-1-1", "role": "knowledge-item", "title": "1 函数的基本概念 ★★★"}
        qtype_off, prov_off = resolve_question_type("k-1-1:q:1:10", "k-1-1", "1", {}, note_entry, note_entry, {"content": {}})
        self.assertIsNone(qtype_off)
        self.assertIsNone(prov_off)
        qtype_on, prov_on = resolve_question_type(
            "k-1-1:q:1:10",
            "k-1-1",
            "1",
            {},
            note_entry,
            note_entry,
            {"content": {"inherit_knowledge_item_question_type": True}},
        )
        self.assertEqual((qtype_on, prov_on), ("函数的基本概念", "source"))
