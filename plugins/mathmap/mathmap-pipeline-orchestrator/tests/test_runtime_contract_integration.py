"""One small real Book -> Linker -> Curator replay fixture, plus policy synchronization."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

MATHMAP_PLUGINS = Path(__file__).resolve().parents[2]
for directory in ('mathmap-pipeline-orchestrator/scripts', 'mathmap-linker-agent/scripts',
                  'mathmap-linker-agent/tests', 'book-cardification/scripts',
                  'mathmap-curator-agent/scripts'):
    sys.path.insert(0, str(MATHMAP_PLUGINS / directory))
for rel in ('弃用/book-llmwiki-chunks-agent/scripts', '弃用/book-llmwiki-chunks-agent/tests'):
    sys.path.insert(0, str(MATHMAP_PLUGINS.parent / rel))

from contract_audit import audit_documents, sync_documents
from test_import_book_chunks import _produce_sample_chunk_package
from import_book_chunks import BookChunksImport
from backlink_sync import run_backlink_sync


class TestRuntimeContractIntegration(unittest.TestCase):
    def test_book_import_and_curator_metadata_replay_share_one_frozen_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chunks = _produce_sample_chunk_package(root)
            vault = root / 'vault'
            (vault / 'Mathmap').mkdir(parents=True)
            initial = BookChunksImport(vault, chunks)
            unit = initial.units['LC_slope']
            dest = unit['destination']
            existing = initial.outputs[dest].decode().replace('高中选择性必修 第一册·人教A版数学', '既有来源')
            (vault / dest).parent.mkdir(parents=True, exist_ok=True)
            (vault / dest).write_text(existing)
            sha = hashlib.sha256((vault / dest).read_bytes()).hexdigest()
            registry = vault / 'Mathmap/.mathmap-linker/import-registry.json'
            registry.parent.mkdir()
            registry.write_text(json.dumps({'version':1,'files':{dest:sha},'sources':{},'owners':{dest:['other-book']}}))
            review = {'shared_bindings':{'LC_slope':{'id':unit['global_id'],'destination':dest,'sha256':sha}}}
            imported = BookChunksImport(vault, chunks, merge_review=review)
            self.assertFalse(imported.report()['errors'])
            imported.apply()
            updated = run_backlink_sync(vault, apply=True, backup_dir=root/'backup', sync_registry=True)
            self.assertTrue(updated['applied'])
            self.assertEqual(run_backlink_sync(vault)['files_to_update'], 0)
            replay = BookChunksImport(vault, chunks)
            # Current active-note manifests are refreshed once after registered metadata updates.
            if replay.report()['changes']:
                self.assertTrue(all(c['destination'].endswith('/sources/rja-test-ch2.json') for c in replay.report()['changes']))
                replay.apply()
            report = BookChunksImport(vault, chunks).report()
            self.assertFalse(report['errors'])
            self.assertFalse(report['conflicts'])
            self.assertEqual(report['summary']['create'] + report['summary']['update'], 0)
            self.assertEqual((vault/dest).read_text().count('## 高中选择性必修 第一册·人教A版数学'), 1)
            self.assertIn('既有来源', (vault/dest).read_text())

    def test_generated_policy_sync_preserves_other_text_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = root/'agent.md'
            agent.write_text('Agent custom instructions.\n')
            vault = root/'vault'
            (vault/'Mathmap').mkdir(parents=True)
            (vault/'AGENTS.md').write_text('# Vault\nUser note.\n- **唯一生成引擎**：只有 `mathmap-curator-agent` 允许生成，其他严禁产出。\n')
            (vault/'Mathmap/AGENTS.md').write_text('Curator 独占 L1–L4+ 全层级画布构建、手工布局保护与质检\n')
            self.assertFalse(audit_documents(vault, agent_document=agent)['passed'])
            sync_documents(vault, root/'backup', agent_document=agent)
            self.assertTrue(audit_documents(vault, agent_document=agent)['passed'])
            self.assertIn('User note.', (vault/'AGENTS.md').read_text())
            self.assertIn('Agent custom instructions.', agent.read_text())
            self.assertNotIn('只有 `mathmap-curator-agent`', (vault/'AGENTS.md').read_text())


if __name__ == '__main__':
    unittest.main()
