import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from source_explanations import ExplanationPlan, audit, digest, encoded, get_yaml_map
from explanation_projection import CATALOG, restore_lesson_for_replay


class SourceExplanations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.vault = Path(temp.name).resolve()
        self.root = self.vault / "Mathmap"
        self.source = self.vault / "staging"
        self.source.mkdir()
        self.lesson = "知识串联/课时.md"
        self.k = "知识点/定理.md"
        self.cor = "知识点/推论.md"
        self.a = "习题/解析/A1.md"
        for path, text in [(self.lesson, "原序\n![[定理]]\n例题\n"),
                           (self.a, '---\nkind: "answer"\n---\n按推论求角。\n'),
                           (self.k, '---\nkind: "knowledge"\nid: "K1"\nknowledge_number: 194\n---\n手写注释\n'),
                           (self.cor, '---\nkind: "knowledge"\nid: "K2"\n---\n推论\n')]:
            dst = self.root / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(text)
        self.text = "---\nlocal_id: LK\n---\n\n定理的完整说明。\n\n用推论求角。\n\n![图](figure.png)\n"
        self.src = self.source / "知识.md"
        self.src.write_text(self.text)
        (self.source / "figure.png").write_bytes(b"img")
        self.review_path = self.vault / "review.json"
        self.entry = {"local_id": "LK", "file": "知识.md", "sha256": digest(self.src.read_bytes()),
                      "title": "定理", "chapter": "第一章", "focus": "理解与应用",
                      "relations": [{"kind": "explains", "target": self.k, "target_id": "K1", "reason": "定理条件一致"},
                                    {"kind": "applies", "target": self.cor, "target_id": "K2", "reason": "求角",
                                     "anchor": "angle", "quote": "用推论求角。"}],
                      "lessons": [{"path": self.lesson, "occurrence": "![[定理]]", "sha256": digest("![[定理]]")}],
                      "answers": [{"path": self.a, "target": self.cor, "quote": "按推论求角。", "reason": "用了推论",
                                   "sha256": digest("按推论求角。"), "anchor": "angle"}]}
        self.review = {"schema_version": "source-explanation-review/v1", "status": "passed", "subject": "math",
                       "source_id": "teacher-2026", "source_label": "教师讲义", "source_root": str(self.source),
                       "entries": [self.entry]}

    def plan(self):
        self.review_path.write_bytes(encoded(self.review))
        return ExplanationPlan(self.vault, self.review_path)

    def test_two_editions_replay_and_targeted_evidence_update(self):
        first = self.plan()
        self.assertFalse((self.root / CATALOG).exists())
        first.apply()
        self.assertEqual(self.plan().report()["changes"], [])
        self.review.update(source_id="edition2", source_label="另一讲义")
        self.entry.update(lessons=[], answers=[])
        self.plan().apply()
        self.assertEqual(len(get_yaml_map((self.root / self.k).read_text())["来源讲解"]), 2)
        # A changed paragraph needs review, but the unchanged corollary can be retained.
        self.src.write_text(self.text.replace("完整说明", "另一种说明"))
        self.entry.update(sha256=digest(self.src.read_bytes()), retain_anchors=["angle"])
        self.entry["relations"].pop()
        self.plan().apply()
        self.assertEqual(audit(self.vault)["errors"], [])
        self.assertIn("手写注释", (self.root / self.k).read_text())
        self.assertEqual(self.plan().report()["changes"], [])
        self.assertIn("![[定理]]", restore_lesson_for_replay(
            self.root, "Mathmap", self.lesson, (self.root / self.lesson).read_text()))
        self.src.write_text(self.text.replace("用推论求角。", "改变的推论"))
        self.entry["sha256"] = digest(self.src.read_bytes())
        with self.assertRaisesRegex(ValueError, "继承"):
            self.plan()

    def test_rollback_and_stale_consumer(self):
        p = self.plan()
        import source_explanations as se
        real = se._atomic_write_bytes
        def write(path, data):
            if path == self.root / self.a:
                raise OSError("test failure")
            real(path, data)
        with patch.object(se, "_atomic_write_bytes", write), self.assertRaises(OSError):
            p.apply()
        self.assertFalse((self.root / CATALOG).exists())
        self.assertEqual((self.root / self.lesson).read_text(), "原序\n![[定理]]\n例题\n")
        (self.root / self.lesson).write_text("我刚改过")
        with self.assertRaisesRegex(ValueError, "目标变化"):
            p.apply()

    def test_unreviewed_identity_and_damaged_anchor_fail(self):
        self.entry["relations"][0]["target_id"] = "K2"
        with self.assertRaisesRegex(ValueError, "身份"):
            self.plan()
        self.entry["relations"][0]["target_id"] = "K1"
        p = self.plan()
        p.apply()
        page = self.root / p.report()["mappings"][0]["path"]
        page.write_text(page.read_text().replace("^angle", "^wrong"))
        self.assertEqual(audit(self.vault)["status"], "failed")
        with self.assertRaises(ValueError):
            self.plan()

    def test_standard_book_reimport_keeps_projected_lesson_and_registered_hashes(self):
        from test_import_book_chunks import _produce_sample_chunk_package
        from import_book_chunks import BookChunksImport
        from urllib.parse import unquote
        import re
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            chunks = _produce_sample_chunk_package(base)
            vault = base / "vault"
            (vault / "Mathmap").mkdir(parents=True)
            book = BookChunksImport(vault, chunks)
            book.apply()
            unit = book.units["LK_slope_def"]
            kz = unit["destination"].removeprefix("Mathmap/")
            lesson = book.report()["active_lessons"][0]["path"]
            body = (vault / lesson).read_text()
            occurrence = next(m[0] for m in re.finditer(r"!\[[^\]]*\]\([^)]+\)", body)
                              if Path(kz).name in unquote(m[0]))
            entry = dict(local_id=unit["local_id"], file=unit["path"], sha256=digest((chunks / unit["path"]).read_bytes()),
                         title=unit["title"], chapter="第二章", focus="斜率定义",
                         relations=[dict(kind="explains", target=kz, target_id=unit["global_id"], reason="来源讲解")],
                         lessons=[dict(path=lesson.removeprefix("Mathmap/"), occurrence=occurrence, sha256=digest(occurrence))])
            self.review.update(source_root=str(chunks), source_id=book.sid, entries=[entry])
            self.review_path.write_bytes(encoded(self.review))
            ExplanationPlan(vault, self.review_path).apply()
            replay = BookChunksImport(vault, chunks).report()
            self.assertFalse(replay["errors"] or replay["conflicts"] or replay["changes"], replay)

    def test_wiki_and_curator_resolve_each_projection(self):
        self.plan().apply()
        from link_audit import run_link_audit
        self.assertEqual(run_link_audit(self.vault)["broken_anchor_count"], 0)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/mathmap-wiki/scripts"))
        from mathmap_wiki import compile_graph, warehouse
        graph, pages, result = compile_graph(warehouse(self.root))
        self.assertTrue(result["passed"], result)
        self.assertEqual(pages["K1"]["source_explanations"][0]["label"], "教师讲义｜理解与应用")
