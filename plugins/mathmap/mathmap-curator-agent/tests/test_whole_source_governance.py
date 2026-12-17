import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import content_audit
import curator_core
import schema_audit


class WholeSourceGovernance(unittest.TestCase):
    def fixture(self, root, change=None):
        mathmap = root / "Mathmap"
        path = "知识串联/测试/阅读与思考 回归与相关.md"
        metadata = {
            "id": "source:reading:unit",
            "organizer_role": "lesson-unit",
            "source_id": "book1",
            "source_organizer_key": "reading",
            "knowledge_id": "Ka",
            "knowledge_ids": ["Ka", "Kb"],
            "title": "阅读与思考 回归与相关",
            "presentation": "whole-source",
        }

        def write_note(relative, properties, body):
            text = "---\n" + "".join(
                f"{key}: {json.dumps(value, ensure_ascii=False)}\n"
                for key, value in properties.items()
            ) + "---\n\n" + body + "\n"
            note = mathmap / relative
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(text)
            return text

        destinations = {}
        for kid, local_id, title in [("Ka", "a", "回归"), ("Kb", "b", "相关")]:
            relative = f"知识点/知识点-{title}.md"
            write_note(relative, {"id": kid, "kind": "knowledge", "title": title}, "教材正文。")
            destinations[local_id] = {
                "global_id": kid, "kind": "knowledge", "destination": f"Mathmap/{relative}"
            }

        text = write_note(path, metadata, "教材以史料、实验数据和结论阐述回归与相关两种统计思想的形成过程。")
        lesson = {
            "path": path,
            "lesson_key": "reading",
            "title": metadata["title"],
            "is_extension": True,
            "section": None,
            "presentation": "whole-source",
            "teaching_sequence": [],
            "knowledge_local_ids": ["a", "b"],
        }
        active = {"path": f"Mathmap/{path}", "sha256": curator_core.sha256_text(text)}
        record = {
            "source_id": "book1", "source_format": "book-chunks-v2",
            "active_lessons": [active], "lessons": [lesson],
            "local_to_global_paths": {path: f"Mathmap/{path}"},
            "local_to_global_ids": {"a": "Ka", "b": "Kb"}, "units": destinations,
        }
        if change == "other-mode":
            lesson["presentation"] = "atom-embeds"
        elif change == "drift":
            active["sha256"] = "bad"
        elif change == "wrong-parent":
            destinations["b"]["destination"] = destinations["a"]["destination"]

        if change != "no-record":
            source = mathmap / ".mathmap-linker/sources/book1.json"
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps(record, ensure_ascii=False))
        return curator_core.VaultIndex(root), path

    def test_registered_complete_reading_keeps_prose_and_all_retrieval_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            index, path = self.fixture(Path(directory))
            self.assertEqual(content_audit._audit_lesson(index, path), [])
            plans, anomalies, _ = schema_audit.plan_property_updates(index, scopes=[path])
            self.assertEqual(anomalies, [])
            self.assertFalse(any("knowledge_ids" in item.add_or_update for item in plans))

    def test_common_reading_has_its_own_source_and_needs_no_fake_k(self):
        with tempfile.TemporaryDirectory() as directory:
            index, relative = self.fixture(Path(directory))
            note = index.mathmap_root / relative
            props = curator_core.get_yaml_map(note.read_text())
            text = curator_core.update_frontmatter_keys(note.read_text(), {
                "knowledge_ids": [], "title": "科学漫步：实验史", "unit_role": "reading", "canvas_eligible": False},
                remove_keys={"knowledge_id"})
            note.write_text(text)
            source = index.linker_dir / "sources/book1.json"
            record = json.loads(source.read_text())
            record["layout_contract"] = "hierarchical-v1"
            record["lessons"][0].update(title="科学漫步：实验史", knowledge_local_ids=[])
            record["active_lessons"][0]["sha256"] = curator_core.sha256_text(text)
            source.write_text(json.dumps(record))
            self.assertEqual(content_audit._audit_lesson(index, relative), [])
            note.write_text(text + "未经审核的额外正文。")
            self.assertTrue(content_audit._audit_lesson(index, relative))

    def test_forged_or_drifted_whole_source_stays_blocked(self):
        for change in ("other-mode", "drift", "wrong-parent", "no-record"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                index, path = self.fixture(Path(directory), change)
                self.assertTrue(content_audit._audit_lesson(index, path)[0]["issues"][0].startswith("loose_inline_prose"))
                plans, anomalies, _ = schema_audit.plan_property_updates(index, scopes=[path])
                self.assertEqual(plans, [])
                self.assertEqual(anomalies, [{"type": "invalid_whole_source_lesson_binding", "rel": path}])

    def test_backlink_transaction_refreshes_verified_record_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            index, relative = self.fixture(root)
            path = index.mathmap_root / relative
            original = path.read_text()
            record_path = index.linker_dir / "sources/book1.json"
            record_bytes = record_path.read_bytes()
            import_path = index.linker_dir / "import-registry.json"
            import_path.write_text(json.dumps({"files": {
                f"Mathmap/{relative}": curator_core.sha256_text(original)
            }}))
            import_bytes = import_path.read_bytes()
            text = curator_core.update_frontmatter_keys(original, {"被引用": ["[[组织层/测试]]"]})
            transaction = curator_core.TransactionManager(root, root / "backup")
            transaction.write_text(path, text)
            self.assertEqual(transaction.sync_registries()["source_manifest_updated"], 1)
            self.assertEqual(content_audit._audit_lesson(index, relative), [])
            self.assertEqual(json.loads(record_path.read_bytes())["active_lessons"][0]["sha256"],
                             curator_core.sha256_text(text))
            transaction.rollback()
            self.assertEqual(record_path.read_bytes(), record_bytes)
            self.assertEqual(import_path.read_bytes(), import_bytes)
            self.assertEqual(path.read_text(), original)

    def test_changed_body_or_unverified_import_hash_does_not_refresh_record(self):
        for change in ("body", "import-hash"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                index, relative = self.fixture(root)
                path = index.mathmap_root / relative
                original = path.read_text()
                record_path = index.linker_dir / "sources/book1.json"
                record_bytes = record_path.read_bytes()
                import_path = index.linker_dir / "import-registry.json"
                before = "unverified" if change == "import-hash" else curator_core.sha256_text(original)
                import_path.write_text(json.dumps({"files": {f"Mathmap/{relative}": before}}))
                text = curator_core.update_frontmatter_keys(original, {"被引用": ["[[组织层/测试]]"]})
                if change == "body":
                    text += "正文已变。\n"
                transaction = curator_core.TransactionManager(root, root / "backup")
                transaction.write_text(path, text)
                self.assertEqual(transaction.sync_registries()["source_manifest_updated"], 0)
                self.assertEqual(record_path.read_bytes(), record_bytes)
