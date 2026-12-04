"""Safety regressions for an explicit, hash-bound published chunks migration."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from import_book_chunks import BookChunksImport
import reviewed_chunks_migration as migration


SID = 'fixture-legacy-book'
KID = 'K00000000000001'
HID = 'H00000000000001'
OLD_K = 'Mathmap/知识点/斜率.md'
OLD_H = 'Mathmap/概念或公式/重点/斜率.md'
NEW_K = 'Mathmap/知识点/知识点-斜率.md'
NEW_H = 'Mathmap/概念或公式/重点/重点-斜率.md'
OLD_ORG = 'Mathmap/组织层/测试体系.md'


def sha(data):
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def packed(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def seal_chunks(report):
    report = {k: v for k, v in report.items() if k != 'artifact_sha256'}
    report['artifact_sha256'] = sha(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n')
    return report


def put(root, path, data):
    p = root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data.encode() if isinstance(data, str) else data)


def make_fixture(root):
    vault, chunks = root / 'vault', root / 'chunks'
    vault.mkdir()
    chunks.mkdir()
    kbody = '在平面直角坐标系中，斜率表示直线的倾斜程度。'
    hbody = '斜率表示直线的倾斜程度。'
    put(chunks, '知识点/知识点-斜率.md', '---\nid: "LK_new"\nkind: "knowledge"\ntitle: "斜率"\nlearning_objective: "理解斜率"\n---\n\n' + kbody + '\n')
    put(chunks, '概念或公式/重点/重点-斜率.md', '---\nid: "LH_new"\nkind: "focus"\ntitle: "斜率"\n知识点: "[[知识点/知识点-斜率.md]]"\n---\n\n' + hbody + '\n')
    put(chunks, '组织层/测试体系.md', '---\ntitle: "测试体系"\n---\n\n# 测试体系\n\n![](../知识点/知识点-斜率.md)\n')
    inventory = {p.relative_to(chunks).as_posix(): sha(p.read_bytes()) for p in chunks.rglob('*') if p.is_file()}
    report = {
        'schema_version': 'book-chunks-report/v1', 'canvas_included': False,
        'quality_audit': {'status': 'passed'}, 'naming_policy': 'prefixed-bound-v2',
        'body_immutability': 'strict-verbatim', 'engine_version': 'v3-llm-gleaning',
        'book': {'source_id': SID, 'source_label': '测试教材', 'system_name': '测试体系', 'subject_code': '070', 'inventory_sha256': sha(json.dumps(inventory, sort_keys=True))},
        'inventory': inventory,
        'atoms': [
            {'local_id': 'LK_new', 'kind': 'knowledge', 'title': '斜率', 'learning_objective': '理解斜率', 'path': '知识点/知识点-斜率.md', 'body_sha256': sha(kbody)},
            {'local_id': 'LH_new', 'kind': 'focus', 'title': '斜率', 'path': '概念或公式/重点/重点-斜率.md', 'knowledge_local_id': 'LK_new', 'body_sha256': sha(hbody)},
        ],
        'lessons': [], 'exercise_pages': [],
        'organization_page': {'path': '组织层/测试体系.md'},
        'concept_ownership': {'LK_new': {'focus_local_id': 'LH_new', 'concept_local_ids': []}},
        'article_reviews': {'LK_new': {'focus': {'excerpt': hbody}, 'concepts': []}},
    }
    report = seal_chunks(report)
    put(chunks, 'chunking-report.json', packed(report))
    put(chunks, 'chunking-report.md', 'Synthetic migration fixture.\n')
    old_k = '---\nid: "' + KID + '"\nkind: "knowledge"\ntitle: "斜率"\nknowledge_number: 17\nlearning_objective: "理解斜率"\n教师标签: ["保留"]\n---\n\n' + kbody + '\n'
    old_h = '---\nid: "' + HID + '"\nkind: "focus"\ntitle: "斜率"\nknowledge_id: "' + KID + '"\n---\n\n' + hbody + '\n'
    put(vault, OLD_K, old_k)
    put(vault, OLD_H, old_h)
    put(vault, OLD_ORG, '# 测试体系\n\n![](../知识点/斜率.md)\n')
    units = {
        'old-k': {'id': KID, 'group': 'old-k', 'kind': 'knowledge', 'title': '斜率', 'knowledge_number': 17, 'destination': OLD_K, 'pieces': []},
        'old-h': {'id': HID, 'group': 'old-h', 'kind': 'focus', 'title': '斜率', 'knowledge_id': KID, 'destination': OLD_H, 'pieces': []},
    }
    record = {'source_id': SID, 'source': '测试教材', 'atom_contract': 'source-independent/v2', 'units': units,
              'review': {'review_method': 'llm', 'status': 'passed', 'evidence': 'old-review-must-survive'},
              'knowledge_refinement': {'version': 1, 'lineage': ['old-lineage-must-survive']},
              'input_inventory': {'original.md': sha(kbody)}}
    source_path = f'Mathmap/.mathmap-linker/sources/{SID}.json'
    put(vault, source_path, packed(record))
    put(vault, 'Mathmap/.mathmap-linker/knowledge-number-ledger.json', packed({'version': 1, 'next_number': 18, 'assignments': {KID: {'number': 17, 'status': 'active'}}}))
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('original.md', kbody)
    put(vault, f'Mathmap/.mathmap-linker/source-archives/{SID}.zip', archive.getvalue())
    files = {p.relative_to(vault).as_posix(): sha(p.read_bytes()) for p in vault.rglob('*') if p.is_file()}
    registry = {'version': 1, 'files': files, 'owners': {path: [SID] for path in files}, 'sources': {SID: {'label': '测试教材', 'inventory_sha256': 'legacy-snapshot'}}}
    put(vault, 'Mathmap/.mathmap-linker/import-registry.json', packed(registry))
    return vault, chunks, report


class ReviewedChunksMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.vault, self.chunks, self.report = make_fixture(self.root)

    def baseline_review(self, *, keep_paths=False):
        baseline = migration.prepare(self.vault, SID, self.chunks)
        review = {
            'version': 1, 'kind': 'reviewed-chunks-migration-review',
            'status': 'passed', 'source_id': SID, 'baseline_sha256': baseline['artifact_sha256'],
            'review_method': 'llm', 'reason': 'Fixture review: retain both mathematical identities.',
            'groups': [
                {'action': 'replace', 'old_ids': [KID], 'new_local_ids': ['LK_new'],
                 'survivors': {'LK_new': KID}, 'reason': 'Same slope learning objective.',
                 'evidence': [{'excerpt': '斜率表示直线的倾斜程度。'}]},
                {'action': 'replace', 'old_ids': [HID], 'new_local_ids': ['LH_new'],
                 'survivors': {'LH_new': HID}, 'reason': 'Same focus, attached to same knowledge identity.',
                 'evidence': [{'excerpt': '斜率表示直线的倾斜程度。'}]},
            ],
            'retirements': [], 'redirects': {},
        }
        if keep_paths:
            review['identity_destinations'] = {'LK_new': OLD_K, 'LH_new': OLD_H}
        else:
            review['redirects'] = {OLD_K: NEW_K, OLD_H: NEW_H}
            review['retirements'] = [
                {'path': old, 'sha256': sha((self.vault / old).read_bytes()),
                 'reason': 'Move to reviewed prefixed filename, retaining identity.', 'redirect_to': new}
                for old, new in [(OLD_K, NEW_K), (OLD_H, NEW_H)]
            ]
        return baseline, review

    def migrate(self, *, keep_paths=False):
        baseline, review = self.baseline_review(keep_paths=keep_paths)
        proposal = migration.plan(self.vault, baseline, review)
        migration.apply(self.vault, proposal, self.root / 'backup')
        return proposal

    def snapshot(self):
        return {p.relative_to(self.vault).as_posix(): p.read_bytes() for p in self.vault.rglob('*') if p.is_file()}

    def test_ordinary_import_keeps_published_snapshot_guard(self):
        before = {p.relative_to(self.vault).as_posix(): p.read_bytes() for p in self.vault.rglob('*') if p.is_file()}
        with self.assertRaisesRegex(ValueError, '快照'):
            BookChunksImport(self.vault, self.chunks)
        after = {p.relative_to(self.vault).as_posix(): p.read_bytes() for p in self.vault.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_review_must_cover_every_old_and_new_identity(self):
        baseline, review = self.baseline_review()
        review['groups'].pop()
        with self.assertRaises(ValueError):
            migration.plan(self.vault, baseline, review)

    def test_review_must_be_llm_approved_and_hash_bound(self):
        baseline, review = self.baseline_review()
        for field, value in [('baseline_sha256', 'stale'), ('status', 'pending'), ('review_method', 'regex')]:
            with self.subTest(field=field):
                bad = copy.deepcopy(review)
                bad[field] = value
                with self.assertRaises(ValueError):
                    migration.plan(self.vault, baseline, bad)

    def test_input_chunk_change_invalidates_prepared_baseline(self):
        baseline, review = self.baseline_review()
        with (self.chunks / '知识点/知识点-斜率.md').open('a') as f:
            f.write('\nAdded after review.\n')
        with self.assertRaises(ValueError):
            migration.plan(self.vault, baseline, review)

    def test_stable_identity_number_manual_yaml_and_old_history_survive(self):
        self.migrate()
        text = (self.vault / NEW_K).read_text()
        self.assertIn(KID, text)
        self.assertIn('knowledge_number: 17', text)
        self.assertIn('教师标签', text)
        self.assertIn('保留', text)
        ledger = json.loads((self.vault / 'Mathmap/.mathmap-linker/knowledge-number-ledger.json').read_text())
        self.assertEqual(ledger['assignments'][KID]['number'], 17)
        self.assertEqual(ledger['next_number'], 18)
        self.assertFalse((self.vault / OLD_K).exists())
        # History may be retained inline or in a versioned migration history file;
        # the complete old source review must remain discoverable in either case.
        history = '\n'.join(p.read_text(errors='ignore') for p in (self.vault / 'Mathmap/.mathmap-linker').rglob('*.json'))
        self.assertIn('old-review-must-survive', history)
        self.assertIn('old-lineage-must-survive', history)

    def test_migration_replay_is_strictly_idempotent(self):
        self.migrate()
        before = self.snapshot()
        rep = BookChunksImport(self.vault, self.chunks).report()
        self.assertEqual(rep['errors'], [])
        self.assertEqual(rep['conflicts'], [])
        self.assertEqual(rep['summary']['create'], 0)
        self.assertEqual(rep['summary']['update'], 0)
        self.assertEqual(before, self.snapshot())

    def test_undeclared_superseded_old_path_is_rejected(self):
        baseline, review = self.baseline_review()
        review['retirements'] = []
        with self.assertRaises(ValueError):
            migration.plan(self.vault, baseline, review)

    def test_retirement_requires_exact_current_file_hash(self):
        baseline, review = self.baseline_review()
        review['retirements'][0]['sha256'] = 'incorrect'
        with self.assertRaises(ValueError):
            migration.plan(self.vault, baseline, review)

    def test_preexisting_manual_body_drift_is_never_replaced(self):
        with (self.vault / OLD_K).open('a') as f:
            f.write('\n教师批注：必须保留。\n')
        baseline, review = self.baseline_review()
        before = self.snapshot()
        with self.assertRaises(ValueError):
            migration.plan(self.vault, baseline, review)
        self.assertEqual(before, self.snapshot())

    def test_shared_source_owned_atom_cannot_be_retired(self):
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        registry['owners'][OLD_K].append('another-source')
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review()
        with self.assertRaises(ValueError):
            migration.plan(self.vault, baseline, review)

    def test_precise_external_reference_is_redirected_and_annotation_preserved(self):
        external = 'Mathmap/教师笔记.md'
        put(self.vault, external, '# 手工笔记\n\n![](知识点/斜率.md)\n\n教师批注原样保留。\n')
        self.migrate()
        text = (self.vault / external).read_text()
        self.assertIn('教师批注原样保留。', text)
        self.assertNotIn('![](知识点/斜率.md)', text)
        from urllib.parse import unquote
        self.assertIn('知识点/知识点-斜率.md', unquote(text))

    def test_canvas_referencing_retired_path_blocks_instead_of_being_rewritten(self):
        path = 'Mathmap/canvas/fixture.canvas'
        canvas = packed({'nodes': [{'id': 'manual-id', 'type': 'file', 'file': OLD_K,
                                    'x': 10, 'y': 20, 'width': 400, 'height': 300}], 'edges': []})
        put(self.vault, path, canvas)
        baseline, review = self.baseline_review()
        with self.assertRaises(ValueError):
            migration.plan(self.vault, baseline, review)
        self.assertEqual((self.vault / path).read_bytes(), canvas)

    def test_canvas_is_preserved_byte_for_byte_when_identity_path_is_kept(self):
        path = 'Mathmap/canvas/fixture.canvas'
        canvas = packed({'nodes': [{'id': 'manual-id', 'type': 'file', 'file': OLD_K,
                                    'x': 10, 'y': 20, 'width': 400, 'height': 300}], 'edges': []})
        put(self.vault, path, canvas)
        self.migrate(keep_paths=True)
        self.assertEqual((self.vault / path).read_bytes(), canvas)
        rep = BookChunksImport(self.vault, self.chunks).report()
        self.assertEqual(rep['summary']['create'], 0)
        self.assertEqual(rep['summary']['update'], 0)

    def test_apply_refuses_changes_since_planning(self):
        baseline, review = self.baseline_review()
        proposal = migration.plan(self.vault, baseline, review)
        put(self.vault, OLD_K, (self.vault / OLD_K).read_bytes() + b'\nmanual change\n')
        before = self.snapshot()
        with self.assertRaises((ValueError, RuntimeError)):
            migration.apply(self.vault, proposal, self.root / 'backup')
        self.assertEqual(before, self.snapshot())

    def test_transaction_failure_restores_all_original_bytes(self):
        baseline, review = self.baseline_review()
        proposal = migration.plan(self.vault, baseline, review)
        before = self.snapshot()
        native = migration._atomic_write_bytes
        calls = []

        def fail_once(path, data):
            calls.append(Path(path))
            # Fault during the third target write, after earlier writes landed.
            target_calls = [p for p in calls if p.is_relative_to(self.vault.resolve())]
            if len(target_calls) == 3:
                raise OSError('Injected transaction failure')
            return native(path, data)

        with patch.object(migration, '_atomic_write_bytes', side_effect=fail_once):
            with self.assertRaises(OSError):
                migration.apply(self.vault, proposal, self.root / 'backup')
        self.assertEqual(before, self.snapshot())

    def test_external_vault_reference_blocks_without_writing_outside_scope(self):
        external = '高中/教师笔记.md'
        put(self.vault, external, '![](../Mathmap/知识点/斜率.md)\n\n教师批注。\n')
        baseline, review = self.baseline_review()
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'external-vault'):
            migration.plan(self.vault, baseline, review)
        self.assertEqual(before, self.snapshot())

    def test_multiline_yaml_replacement_preserves_raw_custom_block(self):
        text = (self.vault / OLD_K).read_text().replace('教师标签: ["保留"]', '教师标签:\n  - "保留"')
        put(self.vault, OLD_K, text)
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        registry['files'][OLD_K] = sha(text)
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review()
        proposal = migration.plan(self.vault, baseline, review)
        migration.apply(self.vault, proposal, self.root / 'backup')
        self.assertIn('教师标签:\n  - \"保留\"', (self.vault / NEW_K).read_text())
        self.assertEqual(BookChunksImport(self.vault, self.chunks).report()['summary']['update'], 0)

    def test_shared_keep_retains_complete_bytes_and_multiline_teacher_yaml(self):
        text = (self.vault / OLD_K).read_text().replace('教师标签: ["保留"]', '教师标签:\n  - "保留"')
        put(self.vault, OLD_K, text)
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        registry['files'][OLD_K] = sha(text)
        registry['owners'][OLD_K].append('another-source')
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review(keep_paths=True)
        review['groups'][0]['action'] = 'keep'
        proposal = migration.plan(self.vault, baseline, review)
        migration.apply(self.vault, proposal, self.root / 'backup')
        self.assertEqual((self.vault / OLD_K).read_bytes(), text.encode())
        registry = json.loads(registry_path.read_text())
        self.assertEqual(set(registry['owners'][OLD_K]), {SID, 'another-source'})
        repeat = BookChunksImport(self.vault, self.chunks).report()
        self.assertEqual(repeat['summary']['create'], 0)
        self.assertEqual(repeat['summary']['update'], 0)

    def test_shared_keep_cannot_hide_non_equivalent_body(self):
        text = (self.vault / OLD_K).read_text() + '\n另一来源必须保留的定义变体。\n'
        put(self.vault, OLD_K, text)
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        registry['files'][OLD_K] = sha(text)
        registry['owners'][OLD_K].append('another-source')
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review(keep_paths=True)
        review['groups'][0]['action'] = 'keep'
        with self.assertRaisesRegex(ValueError, 'keep source body differs'):
            migration.plan(self.vault, baseline, review)

    def test_registered_organizer_annotation_is_not_silently_erased(self):
        raw = (self.vault / OLD_ORG).read_bytes() + '\n教师批注：保留教学顺序。\n'.encode()
        put(self.vault, OLD_ORG, raw)
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        registry['files'][OLD_ORG] = sha(raw)
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review()
        with self.assertRaisesRegex(ValueError, 'annotation-preserving'):
            migration.plan(self.vault, baseline, review)

    def test_resealed_forged_plan_is_recompiled_and_rejected(self):
        baseline, review = self.baseline_review()
        proposal = migration.plan(self.vault, baseline, review)
        proposal['writes'][0]['path'] = 'Mathmap/任意文件.md'
        proposal = migration.seal(proposal)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'does not match'):
            migration.apply(self.vault, proposal, self.root / 'backup')
        self.assertEqual(before, self.snapshot())

    def test_qa_id_and_bound_answer_and_counters_survive(self):
        qid, aid = 'Q070000000009', 'A070000000009-01'
        qpath, apath = f'Mathmap/习题/{qid}.md', f'Mathmap/习题/解析/{aid}.md'
        qbody, abody = '求直线的斜率。', '斜率为1。'
        put(self.vault, qpath, f'---\nid: "{qid}"\nkind: "question"\n---\n\n{qbody}\n')
        put(self.vault, apath, f'---\nid: "{aid}"\nkind: "answer"\nquestion_id: "{qid}"\n---\n\n{abody}\n')
        qlocal, alocal = '习题/LQ_local.md', '习题/解析/LA_local.md'
        put(self.chunks, qlocal, '---\nid: "LQ_local"\nkind: "question"\n---\n\n' + qbody + '\n')
        put(self.chunks, alocal, '---\nid: "LA_local"\nkind: "answer"\n---\n\n' + abody + '\n')
        report = json.loads((self.chunks / 'chunking-report.json').read_text())
        report['atoms'].extend([
            {'local_id': 'LQ_local', 'kind': 'question', 'title': '例1', 'path': qlocal, 'answer_local_ids': ['LA_local'], 'knowledge_local_ids': ['LK_new']},
            {'local_id': 'LA_local', 'kind': 'answer', 'title': '例1解析', 'path': alocal, 'question_local_id': 'LQ_local'},
        ])
        for name in [qlocal, alocal]:
            report['inventory'][name] = sha((self.chunks / name).read_bytes())
        report['book']['inventory_sha256'] = sha(json.dumps(report['inventory'], sort_keys=True))
        put(self.chunks, 'chunking-report.json', packed(seal_chunks(report)))
        source_path = self.vault / f'Mathmap/.mathmap-linker/sources/{SID}.json'
        source = json.loads(source_path.read_text())
        source['units'].update({'old-q': {'id': qid, 'kind': 'question', 'destination': qpath},
                                'old-a': {'id': aid, 'kind': 'answer', 'destination': apath}})
        source_path.write_bytes(packed(source))
        ledger_rel = 'Mathmap/.mathmap-linker/exercise-number-ledger.json'
        put(self.vault, ledger_rel, packed({'version': 1, 'subjects': {'070': {'next_question': 10, 'next_answer': 1}},
              'assignments': {'question:old': {'id': qid, 'kind': 'question', 'subject_code': '070', 'status': 'active'},
                              'answer:old': {'id': aid, 'kind': 'answer', 'question_id': qid, 'subject_code': '070', 'status': 'active'}}}))
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        for name in [qpath, apath, ledger_rel, source_path.relative_to(self.vault).as_posix()]:
            registry['files'][name] = sha((self.vault / name).read_bytes())
            registry['owners'][name] = [SID]
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review()
        for gid, lid in [(qid, 'LQ_local'), (aid, 'LA_local')]:
            review['groups'].append({'action': 'replace', 'old_ids': [gid], 'new_local_ids': [lid],
                 'survivors': {lid: gid}, 'reason': 'Same reviewed exercise identity.', 'evidence': [{'excerpt': qbody}]})
        proposal = migration.plan(self.vault, baseline, review)
        migration.apply(self.vault, proposal, self.root / 'backup')
        ledger = json.loads((self.vault / ledger_rel).read_text())
        self.assertEqual(ledger['subjects']['070'], {'next_question': 10, 'next_answer': 1})
        self.assertIn(qid, (self.vault / qpath).read_text())
        self.assertIn(qid, (self.vault / apath).read_text())
        self.assertIn(aid, (self.vault / apath).read_text())
        replay = BookChunksImport(self.vault, self.chunks).report()
        self.assertEqual(replay['summary']['update'], 0)

    def test_split_keeps_primary_id_and_allocates_only_new_child_number(self):
        name = '知识点/知识点-斜率应用.md'
        put(self.chunks, name, '---\nid: "LK_child"\nkind: "knowledge"\ntitle: "斜率应用"\n---\n\n斜率可用于确定直线方向。\n')
        report_path = self.chunks / 'chunking-report.json'
        report = json.loads(report_path.read_text())
        report['atoms'].append({'local_id': 'LK_child', 'kind': 'knowledge', 'title': '斜率应用', 'path': name})
        report['inventory'][name] = sha((self.chunks / name).read_bytes())
        report['book']['inventory_sha256'] = sha(json.dumps(report['inventory'], sort_keys=True))
        report_path.write_bytes(packed(seal_chunks(report)))
        baseline, review = self.baseline_review()
        review['groups'][0].update(action='split', new_local_ids=['LK_new', 'LK_child'])
        proposal = migration.plan(self.vault, baseline, review)
        migration.apply(self.vault, proposal, self.root / 'backup')
        ledger = json.loads((self.vault / 'Mathmap/.mathmap-linker/knowledge-number-ledger.json').read_text())
        self.assertEqual(ledger['assignments'][KID]['number'], 17)
        self.assertEqual(ledger['next_number'], 19)
        self.assertEqual(sorted(v['number'] for v in ledger['assignments'].values()), [17, 18])
        self.assertEqual(BookChunksImport(self.vault, self.chunks).report()['summary']['update'], 0)

    def test_merge_keeps_selected_survivor_and_retires_old_number_without_reuse(self):
        old_id, old_path = 'K00000000000002', 'Mathmap/知识点/旧斜率补充.md'
        put(self.vault, old_path, f'---\nid: "{old_id}"\nkind: "knowledge"\n---\n\n旧斜率补充。\n')
        source_path = self.vault / f'Mathmap/.mathmap-linker/sources/{SID}.json'
        source = json.loads(source_path.read_text())
        source['units']['old-k2'] = {'id': old_id, 'kind': 'knowledge', 'destination': old_path}
        source_path.write_bytes(packed(source))
        ledger_path = self.vault / 'Mathmap/.mathmap-linker/knowledge-number-ledger.json'
        ledger = json.loads(ledger_path.read_text())
        ledger['assignments'][old_id] = {'number': 18, 'status': 'active'}
        ledger['next_number'] = 19
        ledger_path.write_bytes(packed(ledger))
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        for path in [old_path, source_path.relative_to(self.vault).as_posix(), ledger_path.relative_to(self.vault).as_posix()]:
            registry['files'][path] = sha((self.vault / path).read_bytes())
            registry['owners'][path] = [SID]
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review()
        review['groups'][0].update(action='merge', old_ids=[KID, old_id])
        review['retirements'].append({'path': old_path, 'sha256': sha((self.vault / old_path).read_bytes()),
                                      'redirect_to': NEW_K, 'reason': 'Reviewed merge retains primary identity.'})
        review['redirects'][old_path] = NEW_K
        proposal = migration.plan(self.vault, baseline, review)
        migration.apply(self.vault, proposal, self.root / 'backup')
        ledger = json.loads(ledger_path.read_text())
        self.assertEqual(ledger['assignments'][KID], {'number': 17, 'status': 'active'})
        self.assertEqual(ledger['assignments'][old_id], {'number': 18, 'status': 'retired'})
        self.assertEqual(ledger['next_number'], 19)
        self.assertEqual(BookChunksImport(self.vault, self.chunks).report()['summary']['update'], 0)


if __name__ == '__main__':
    unittest.main()

