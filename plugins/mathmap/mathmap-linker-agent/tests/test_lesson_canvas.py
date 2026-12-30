"""The published view is organized by lesson, even when knowledge atoms are shared."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fuse_master_canvas import audit_master_canvas, fuse_master_canvas
from subject_profiles import MATH_VIEW_MASTER, master_canvas_rel
from lesson_canvas import LessonProjection


class LessonCanvasTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name).resolve()
        self.mm = self.vault / "KnowledgeGraph"
        self.master = self.mm / MATH_VIEW_MASTER
        self.book = self.mm / "知识串联/北师大/第三单元"
        self.book.mkdir(parents=True)
        self.org = self.mm / "组织层/北师大.md"
        self.org.parent.mkdir()
        self.paths = []
        for title, role in [("捐书", "lesson-unit"), ("合计", "lesson-unit"),
                            ("小结", "summary-unit"), ("课内片段", "source-exposition-view")]:
            note = self.book / (title + ".md")
            note.write_text(f'---\nid: "{title}"\norganizer_role: "{role}"\nknowledge_ids: ["K1"]\n---\n')
            self.paths.append(note.relative_to(self.vault).as_posix())
        self.org.write_text("\n".join(f"[[{path}]]" for path in self.paths))

    def test_chapter_order_shared_atom_fragment_and_unit(self):
        result = fuse_master_canvas(self.vault, apply=True)
        self.assertEqual(result["lesson_covered"], 3)
        self.assertEqual(result["edge_count"], 2)
        self.assertFalse((self.mm / "canvas/miaomathmap.canvas").exists())
        self.assertIn("BSBSRJA/miaomathmap.canvas", (self.mm / "canvas/索引.md").read_text())
        data = json.loads(self.master.read_bytes())
        cards = [n for n in data["nodes"] if "mathmap_file" in n]
        self.assertEqual([n["mathmap_file"] for n in cards], self.paths[:3])
        self.assertTrue(audit_master_canvas(self.vault)["gate_passed"])
        cards[0]["x"] += 3
        self.master.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        self.assertEqual(fuse_master_canvas(self.vault)["status"], "no_changes")
        extra = self.mm / "知识串联/人教A/函数/定义.md"
        extra.parent.mkdir(parents=True)
        extra.write_text('---\norganizer_role: "lesson-unit"\n---\n')
        self.assertEqual(fuse_master_canvas(self.vault, apply=True)["lesson_covered"], 4)
        self.assertIn(cards[0], json.loads(self.master.read_bytes())["nodes"])
        self.assertTrue(audit_master_canvas(self.vault)["gate_passed"])

    def test_reject_atom_duplicate_wrong_order_and_missing_detail(self):
        fuse_master_canvas(self.vault, apply=True)
        raw = self.master.read_bytes()
        for issue in ("atom", "duplicate", "order", "missing"):
            with self.subTest(issue=issue):
                data = json.loads(raw)
                cards = [n for n in data["nodes"] if "mathmap_file" in n]
                if issue == "atom":
                    cards[0]["text"] += "\n[[KnowledgeGraph/讲解性知识点/三位数连加运算与估算]]"
                elif issue == "duplicate":
                    cards[0].update({k: cards[1][k] for k in ("text", "mathmap_file", "mathmap_lesson_id")})
                elif issue == "order":
                    data["edges"].pop()
                else:
                    cards[0]["text"] += "\n[课时详图](四层/不存在.canvas)"
                self.master.write_text(json.dumps(data))
                before = self.master.read_bytes()
                self.assertFalse(audit_master_canvas(self.vault)["gate_passed"])
                with self.assertRaises(ValueError):
                    fuse_master_canvas(self.vault, apply=True)
                self.assertEqual(before, self.master.read_bytes())

    def test_ambiguous_summary_and_example_links(self):
        source = {"active_lessons": [{"path": p} for p in self.paths[:2]],
                  "units": {"k": {"global_id": "K1", "destination": "讲解性知识点/连加.md"}}}
        projection = LessonProjection(self.mm, source, {}, {})
        canvas = "KnowledgeGraph/canvas/BSBSRJA/四层/北师大/canvas-捐书.canvas"
        support = "\n![[KnowledgeGraph/总结性知识点/连加]]\n[[KnowledgeGraph/习题/Q1]]"
        node = {"type": "text", "text": "[[KnowledgeGraph/讲解性知识点/连加]]" + support}
        with self.assertRaises(ValueError):
            projection.project({"nodes": [node]}, canvas)
        projection.assignments[canvas].add(self.paths[0])
        projection.project({"nodes": [node]}, canvas)
        self.assertEqual(node["mathmap_file"], self.paths[0])
        self.assertTrue(node["text"].endswith(support))

    def test_physics_target_unchanged(self):
        (self.vault / ".kg-vault.json").write_text('{"subject":"physics"}')
        self.assertEqual(master_canvas_rel(self.vault), "canvas/miaophysicsmap.canvas")
