"""Example-led lessons preserve Q/A identity and source-order teaching roles."""
from __future__ import annotations
import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from chunks_core import atomic_write_json, seal_artifact, sha256_file, split_frontmatter, parse_simple_yaml
from materialize_chunks import materialize_chunks
from canvas_core import VaultIndex
from canvas_updater import build_lesson_canvas_update, build_full_scope_canvases


class ExampleLedLessonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def materialize(self, *, custom=False, following_knowledge=False):
        lines = ["# Chapter", "## Section", "### 方程的应用",
                 "例 1 求点的轨迹。", "解：消去参数得到所求轨迹。", "你还有其他证明方法吗？",
                 "例 2 证明直线平行。", "证明：比较坐标可得结论。",
                 "将坐标代入方程可以验证轨迹上的点。" if following_knowledge else "练习",
                 "练习" if following_knowledge else "1. 求另一个轨迹。", "1. 求另一个轨迹。"]
        raw = self.root / "book.raw.md"; raw.write_text("\n".join(lines) + "\n")
        book = {"source_id": "example-led", "source_label": "教材", "system_name": "Book",
                "subject_code": "070", "book_title": "Whole book"}
        structure = {"status": "passed", "book": book, "source": {"path": str(raw), "sha256": sha256_file(raw)},
            "raw_markdown_sha256": sha256_file(raw), "paths": {"raw_markdown": str(raw)},
            "chapters": [{"key": "chapter", "title": "Chapter", "heading_lines": [1], "sections": [{"key": "sec",
                "title": "Section", "heading_lines": [2], "lessons": [{"key": "app", "title": "方程的应用",
                    "learning_objective": "运用方程研究轨迹和几何关系。", "heading_lines": [3], "content_range": [4,11]}]}]}]}
        atoms = []
        def atom(id, kind, line, **props):
            atoms.append({"local_id": id, "canonical_local_id": id, "kind": kind, "title": id,
                "scope_key": "sec", "lesson_key": "app", "source_range": [line,line], **props})
        atom("LQ070000000001", "question", 4, question_role="worked-example", knowledge_local_ids=[])
        atom("LA070000000001-01", "answer", 5, question_canonical_id="LQ070000000001")
        atom("LP_follow", "problem", 6, activity_prefix="思考", title="其他证明方法", placement="post-problem")
        atom("LQ070000000002", "question", 7, question_role="worked-example", knowledge_local_ids=[])
        atom("LA070000000002-01", "answer", 8, question_canonical_id="LQ070000000002")
        if following_knowledge:atom("LK_following", "knowledge", 9, title="坐标验证", learning_objective="会用坐标验证轨迹。")
        atom("LQ070000000003", "question", 11 if following_knowledge else 10, question_role="lesson-practice", knowledge_local_ids=[])
        sf = self.root / "structure-final.json"; atomic_write_json(sf, seal_artifact(structure))
        cf = self.root / "chunk-final.json"
        decisions = {"status": "passed", "structure_final_sha256": sha256_file(sf), "atoms": atoms,
                     "conventions": [], "tips": [], "excluded_lines": [1,2,3,10] if following_knowledge else [1,2,3,9,11]}
        if custom:
            ids = ["LQ070000000001", "LP_follow", "LQ070000000002"] + (["LK_following"] if following_knowledge else [])
            decisions["lesson_layouts"] = {"app": [{"type": "heading", "level": 2, "text": "知识讲解"}] +
                [{"type": "embed", "local_id": id} for id in ids]}
        atomic_write_json(cf, seal_artifact(decisions))
        sem = self.root / "semantics-final.json"
        relations = [{"type": "motivates", "from_local_id": "LQ070000000001", "to_local_id": "LK_following",
                      "evidence": {"rationale": "原例引出后文独立的坐标验证方法。"}}] if following_knowledge else []
        atomic_write_json(sem, seal_artifact({"status": "passed", "chunk_final_sha256": sha256_file(cf),
            "concepts": [], "focuses": [], "concept_ownership": {}, "relations": relations}))
        output = self.root / "output"
        idx = materialize_chunks(sf, cf, sem, output)
        return output, idx

    def test_chronological_zero_K_lesson_keeps_follow_up_after_examples(self):
        output, idx = self.materialize()
        lesson = idx["lessons"][0]
        self.assertEqual(lesson["knowledge_local_ids"], [])
        self.assertEqual(lesson["leading_problem_ids"], [])
        self.assertEqual([x["role"] for x in lesson["teaching_sequence"]], ["worked-example", "post-problem", "worked-example"])
        text = unquote((output / lesson["path"]).read_text())
        self.assertNotIn("## 情境引入与思考", text)
        self.assertLess(text.index("LQ070000000001"), text.index("其他证明方法"))
        self.assertEqual(list((output / "知识点").glob("*.md")), [])
        question = unquote((output / "习题/LQ070000000001.md").read_text())
        self.assertIn("解析/LA070000000001-01.md", question)
        self.assertNotIn("解：", question)

    def test_custom_zero_K_layout_keeps_follow_up_out_of_leading_problems(self):
        _, idx = self.materialize(custom=True)
        lesson = idx["lessons"][0]
        self.assertEqual(lesson["knowledge_local_ids"], [])
        self.assertEqual(lesson["leading_problem_ids"], [])
        self.assertEqual([x["role"] for x in lesson["teaching_sequence"]], ["worked-example", "post-problem", "worked-example"])

    def test_example_motivates_real_following_K_without_copying_its_own_QA(self):
        output, idx = self.materialize(following_knowledge=True)
        q = (output / "习题/LQ070000000001.md").read_text()
        fm, _ = split_frontmatter(q)
        props = parse_simple_yaml(fm)
        self.assertEqual(props["引出知识点"], ["[[知识点/知识点-坐标验证.md]]"])
        self.assertEqual(props["相关知识点"], [])
        k = (output / "知识点/知识点-坐标验证.md").read_text()
        self.assertNotIn("例 1", k)
        self.assertNotIn("解：", k)

    def canvas_fixture(self):
        mm = self.root / "Mathmap"
        def note(rel, text):
            p = mm / rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text);return p
        note("习题/Q070000000001.md", '---\nid: "Q070000000001"\nkind: "question"\nquestion_role: "worked-example"\n---\n例1求轨迹。\n')
        note("习题/Q070000000002.md", '---\nid: "Q070000000002"\nkind: "question"\nquestion_role: "worked-example"\n---\n例2证明平行。\n')
        note("问题袋/思考-其他证法.md", '---\nid: "Pfollow"\nkind: "problem"\n引出知识点: []\n---\n还有其他证法吗？\n')
        lesson = note("知识串联/Book/Chapter/Section/方程的应用.md", '---\norganizer_role: "lesson-unit"\nsource_id: "book"\nsource_organizer_key: "app"\ntitle: "方程的应用"\nknowledge_ids: []\n---\n# 方程的应用\n\n## 知识讲解\n![[Mathmap/习题/Q070000000001]]\n![[Mathmap/问题袋/思考-其他证法]]\n![[Mathmap/习题/Q070000000002]]\n')
        return mm, lesson

    def test_zero_K_teaching_canvas_uses_LLM_example_topology_without_fake_K(self):
        mm, lesson = self.canvas_fixture();index = VaultIndex(self.root);index.load_atom_ids()
        q1,q2,p = "习题/Q070000000001.md", "习题/Q070000000002.md", "问题袋/思考-其他证法.md"
        data, _ = build_lesson_canvas_update(index, lesson, mm / "canvas/四层/Book/canvas-方程的应用.canvas",
            lesson_spec={"columns": [[q1],[p],[q2]], "edges": [{"from": q1,"to": p},{"from": p,"to": q2}]})
        self.assertEqual(len(data["edges"]), 2)
        self.assertNotIn("知识点/", json.dumps(data,ensure_ascii=False))
        self.assertTrue(any("Q070000000001" in n.get("text", "") for n in data["nodes"]))

    def test_full_scope_keeps_L3_entry_and_L4_for_zero_K_formal_lesson(self):
        mm, _ = self.canvas_fixture()
        build_full_scope_canvases(self.root, "Book", apply=True, backup_dir=self.root / "backup")
        l3 = mm / "canvas/三层/Book/canvas-Section.canvas"
        l4 = mm / "canvas/四层/Book/canvas-方程的应用.canvas"
        self.assertTrue(l4.is_file())
        self.assertIn("canvas-方程的应用.canvas", unquote(l3.read_text()))
        self.assertFalse((mm / "知识点").exists())

    def test_practice_only_source_still_has_no_lesson_canvas(self):
        (self.root / "Mathmap/题型/练习集").mkdir(parents=True)
        with self.assertRaises(FileNotFoundError):build_full_scope_canvases(self.root, "Book", apply=False)


if __name__ == "__main__":unittest.main()
