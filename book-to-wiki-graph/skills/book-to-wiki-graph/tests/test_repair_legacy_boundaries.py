from __future__ import annotations

import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import repair_legacy_boundaries as repair


class LegacyBoundaryRepairTests(unittest.TestCase):
    def fixture(self, root: Path) -> tuple[Path, Path, Path]:
        source = root / "source.md"
        source.write_text("# Book\n观察小车的运动。\n\n![](images/figure.jpg)\n\n点动成线。\n", encoding="utf-8")
        book = root / "book"
        a = "原子层/情景引入/a.md"
        b = "原子层/知识点/b.md"
        c = "原子层/概念/点.md"
        o = "组织层/book.md"
        notes = {
            a: '---\ntitle: "观察"\natom_key: "a"\natom_type: "scenario"\nsource_range: [2, 4]\ntags:\n  - "手工标签"\n---\n\n# 观察\n\n观察小车的运动。\n\n![](../../资源/figure.jpg)\n',
            b: '---\ntitle: "点动成线"\natom_key: "b"\natom_type: "knowledge"\nsource_range: [6, 6]\n---\n\n# 点动成线\n\n[[点]]动成线。\n',
            c: '---\ntitle: "点"\nderived_from: "原子层/知识点/b.md"\ndefined_in_file: "原子层/知识点/b.md"\n---\n\n点。\n',
            o: '---\ntitle: "Book"\nchildren_count: 2\ndirect_atom_count: 2\ndescendant_atom_count: 2\n---\n\n![观察](../原子层/情景引入/a.md)\n![点](../原子层/知识点/b.md)\n',
        }
        for path, content in notes.items():
            p = book / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        manifest = {
            "schema_version": 1, "source_markdown": str(source), "source_markdown_sha256": repair.digest(source.read_bytes()),
            "review": {"status": "passed"}, "nodes": [
                {"key": "book", "layer": "organizer", "filename": o, "children": ["a", "b"]},
                {"key": "a", "layer": "atom", "category": "scenario", "parent_key": "book", "filename": a, "source_range": [2, 4]},
                {"key": "b", "layer": "atom", "category": "knowledge", "parent_key": "book", "filename": b, "source_range": [6, 6]},
                {"key": "derived", "layer": "atom", "category": "concept", "coverage_role": "derived", "derived_from_key": "b", "filename": c, "source_range": [6, 6]},
            ], "source_order": ["a", "b"], "relations": [{"from_key": "a", "to_key": "b"}],
            "concepts": [{"evidence": [{"atom_key": "a"}]}], "atom_concept_links": [{"atom_key": "a"}],
        }
        mp = book / "book-graph.json"
        mp.write_bytes(repair.json_bytes(manifest))
        review = {
            "schema_version": 1, "kind": "legacy-boundary-review", "reviewer": {"type": "codex-agent"},
            "manifest_sha256": repair.digest(mp.read_bytes()), "source_markdown_sha256": repair.digest(source.read_bytes()),
            "decisions": [{"action": "merge", "atom_keys": ["a", "b"], "survivor_key": "b", "category": "knowledge", "title": "点的运动", "source_range": [2, 6], "reason": "观察情境、图像和归纳结论共同组成完整教学过程。", "confidence": .99}],
        }
        rp = root / "review.json"
        rp.write_bytes(repair.json_bytes(review))
        return book, mp, rp

    def test_dry_run_and_apply_preserve_source_coverage_images_and_manual_tags(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book, manifest, review = self.fixture(root)
            before = {p.relative_to(book).as_posix(): p.read_bytes() for p in book.rglob("*") if p.is_file()}
            plan, contents = repair.build_plan(book, manifest, review)
            self.assertEqual(before, {p.relative_to(book).as_posix(): p.read_bytes() for p in book.rglob("*") if p.is_file()})
            repair.apply_plan(book, plan, contents, root / "backup")
            output = repair.load(manifest)
            self.assertEqual(output["source_order"], ["b"])
            self.assertEqual(next(n for n in output["nodes"] if n["key"] == "b")["source_range"], [2, 6])
            self.assertEqual(output["concepts"][0]["evidence"][0]["atom_key"], "b")
            self.assertEqual(output["relations"], [])
            note = (book / "原子层/知识点/b.md").read_text()
            self.assertIn("[[点]]动成线。", note)
            self.assertIn("../../资源/figure.jpg", note)
            self.assertIn("手工标签", note)
            self.assertNotIn("# 点动成线", note)
            self.assertFalse((book / "原子层/情景引入/a.md").exists())
            org = (book / "组织层/book.md").read_text()
            self.assertEqual(org.count("!["), 1)
            self.assertIn("children_count: 1", org)
            self.assertEqual((root / "backup/原子层/情景引入/a.md").read_bytes(), before["原子层/情景引入/a.md"])

    def test_manual_prose_edit_and_stale_plan_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book, manifest, review = self.fixture(root)
            plan, contents = repair.build_plan(book, manifest, review)
            note = book / "原子层/知识点/b.md"
            note.write_text(note.read_text() + "手工注释\n")
            with self.assertRaisesRegex(repair.RepairError, "changed since plan"):
                repair.apply_plan(book, plan, contents, root / "backup")
            with self.assertRaisesRegex(repair.RepairError, "Manual/non-source"):
                repair.build_plan(book, manifest, review)

    def test_cross_owner_and_explicit_problem_boundary_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book, manifest, review = self.fixture(root)
            doc = repair.load(manifest)
            doc["nodes"][2]["parent_key"] = "other"
            manifest.write_bytes(repair.json_bytes(doc))
            audit = repair.load(review)
            audit["manifest_sha256"] = repair.digest(manifest.read_bytes())
            review.write_bytes(repair.json_bytes(audit))
            with self.assertRaisesRegex(repair.RepairError, "ownership"):
                repair.build_plan(book, manifest, review)
            doc["nodes"][2]["parent_key"] = "book"
            source = Path(doc["source_markdown"])
            source.write_text(source.read_text().replace("点动成线。", "2. 点动成线。"))
            doc["source_markdown_sha256"] = repair.digest(source.read_bytes())
            manifest.write_bytes(repair.json_bytes(doc))
            audit["manifest_sha256"] = repair.digest(manifest.read_bytes())
            audit["source_markdown_sha256"] = repair.digest(source.read_bytes())
            review.write_bytes(repair.json_bytes(audit))
            with self.assertRaisesRegex(repair.RepairError, "explicit example/question"):
                repair.build_plan(book, manifest, review)

    def test_source_heading_text_survives_and_manual_heading_is_not_ignored(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book, manifest, review = self.fixture(root)
            doc = repair.load(manifest)
            source = Path(doc["source_markdown"])
            source.write_text(source.read_text().replace("观察小车的运动。", "## 观察小车的运动。"))
            note = book / "原子层/情景引入/a.md"
            note.write_text(note.read_text().replace("观察小车的运动。", "## 观察小车的运动。"))
            doc["source_markdown_sha256"] = repair.digest(source.read_bytes())
            manifest.write_bytes(repair.json_bytes(doc))
            audit = repair.load(review)
            audit["manifest_sha256"] = repair.digest(manifest.read_bytes())
            audit["source_markdown_sha256"] = repair.digest(source.read_bytes())
            review.write_bytes(repair.json_bytes(audit))
            _, contents = repair.build_plan(book, manifest, review)
            output = contents["原子层/知识点/b.md"].decode()
            self.assertIn("观察小车的运动。", output)
            self.assertNotIn("## 观察小车", output)
            note.write_text(note.read_text() + "\n## 用户的手工标注\n")
            with self.assertRaisesRegex(repair.RepairError, "Manual/non-source"):
                repair.build_plan(book, manifest, review)

    def test_mid_apply_error_restores_all_originals(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book, manifest, review = self.fixture(root)
            before = {p.relative_to(book).as_posix(): p.read_bytes() for p in book.rglob("*") if p.is_file()}
            plan, contents = repair.build_plan(book, manifest, review)
            real_replace = repair.os.replace
            calls = 0
            def fail_second(source, target):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated disk failure")
                return real_replace(source, target)
            with patch.object(repair.os, "replace", side_effect=fail_second):
                with self.assertRaisesRegex(OSError, "simulated disk failure"):
                    repair.apply_plan(book, plan, contents, root / "backup")
            self.assertEqual(before, {p.relative_to(book).as_posix(): p.read_bytes() for p in book.rglob("*") if p.is_file()})

    def test_reviewed_resegment_preserves_complete_questions_and_refuses_ambiguous_endpoints(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book = root / "book"
            book.mkdir()
            source = root / "source.md"
            source.write_text("# Book\n1. 观察小车的运动。\n\n![](images/first.jpg)\n(1) 说明理由。\n\n2. 比较运动轨迹。\n\n![](images/second.jpg)\n")
            files = {"a": "原子层/情景引入/a.md", "b": "原子层/知识点/b.md", "c": "原子层/知识点/c.md"}
            bodies = {"a": "1. 观察小车的运动。", "b": "![](../../资源/first.jpg)\n(1) 说明理由。\n\n2. 比较运动轨迹。", "c": "![](../../资源/second.jpg)"}
            ranges = {"a": [2, 2], "b": [4, 7], "c": [9, 9]}
            nodes = [{"key": "book", "layer": "organizer", "filename": "组织层/book.md", "children": ["a", "b", "c"]}]
            for key in files:
                path = book / files[key]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f'---\ntitle: "{key}"\natom_key: "{key}"\n---\n\n# {key}\n\n{bodies[key]}\n')
                nodes.append({"key": key, "layer": "atom", "title": key, "parent_key": "book", "category": "scenario" if key == "a" else "knowledge", "filename": files[key], "source_range": ranges[key]})
            org = book / "组织层/book.md"
            org.parent.mkdir()
            org.write_text('---\ntitle: "Book"\n---\n\n' + "\n".join(f'![{key}](../{path})' for key, path in files.items()) + "\n")
            manifest = book / "book-graph.json"
            doc = {"source_markdown": str(source), "source_markdown_sha256": repair.digest(source.read_bytes()), "nodes": nodes, "source_order": ["a", "b", "c"], "relations": []}
            manifest.write_bytes(repair.json_bytes(doc))
            review = root / "review.json"
            audit = {"schema_version": 1, "kind": "legacy-boundary-review", "manifest_sha256": repair.digest(manifest.read_bytes()), "source_markdown_sha256": repair.digest(source.read_bytes()), "reviewer": {"type": "codex-agent"}, "decisions": [{"action": "resegment", "atom_keys": ["a", "b", "c"], "outputs": [{"survivor_key": "a", "source_range": [2, 5], "category": "exercise", "title": "小车运动", "reason": "第一道题的完整题干与图像、全部子问必须保留。", "confidence": .99}, {"survivor_key": "c", "source_range": [7, 9], "category": "exercise", "title": "运动轨迹", "reason": "第二道题的完整题干与相关配图应当共同保留。", "confidence": .99}]}]}
            review.write_bytes(repair.json_bytes(audit))
            plan, contents = repair.build_plan(book, manifest, review)
            repaired = json.loads(contents["book-graph.json"])
            self.assertEqual(repaired["source_order"], ["a", "c"])
            self.assertIn("说明理由", contents["原子层/习题/a.md"].decode())
            self.assertNotIn("2. 比较", contents["原子层/习题/a.md"].decode())
            self.assertIn("2. 比较", contents["原子层/习题/c.md"].decode())
            self.assertIn("../../资源/second.jpg", contents["原子层/习题/c.md"].decode())
            self.assertEqual(plan["resegmented_groups"], 1)
            doc["concepts"] = [{"evidence": [{"atom_key": "b"}]}]
            manifest.write_bytes(repair.json_bytes(doc))
            audit["manifest_sha256"] = repair.digest(manifest.read_bytes())
            review.write_bytes(repair.json_bytes(audit))
            with self.assertRaisesRegex(repair.RepairError, "semantic endpoints"):
                repair.build_plan(book, manifest, review)


if __name__ == "__main__":
    unittest.main()
