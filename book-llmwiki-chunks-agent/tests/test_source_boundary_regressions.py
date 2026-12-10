"""Regressions from the spatial-vector source: recall, links and source boundaries."""
from __future__ import annotations
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from chunks_core import validate_v2_body, atomic_write_json, load_json, seal_artifact, sha256_file, sha256_text
from recall_scanner import scan_knowledge_body_signals, audit_semantics_gleaning
from extract_semantics import prepare_semantics_jobs, finalize_semantics
from materialize_chunks import inject_safe_inline_links
from inline_anchors import find_anchor_span
from chunk_book import _validate_lesson_layouts
from teaching_excerpts import validate_teaching_excerpts, pending_view_boundary_reviews

ANGLE = r'通常规定，$0 \leqslant \langle a,b\rangle \leqslant \pi$。这样，两个向量的夹角唯一确定，且 $\langle a,b\rangle=\langle b,a\rangle$。'
TIP = '空间向量是平面向量的推广，其表示方法以及一些相关概念与平面向量一致。'
COORDS = '记作 $A(x,y,z)$，其中 x 叫做点 A 的横坐标，y 叫做点 A 的纵坐标，z 叫做点 A 的竖坐标。'


class SpatialRecallTests(unittest.TestCase):
    def test_printing_square_and_angle_cues_reach_convention_review(self):
        for body in [r'①印刷用黑体 a，书写用 $\vec a$。', r'$a\cdot a$ 也记作 $a^2$。', ANGLE]:
            with self.subTest(body=body):
                sigs = scan_knowledge_body_signals(body, 'LK')
                self.assertTrue(sigs['convention_signals'])
                # Merely extracting some formula does not discharge the R review.
                audit = audit_semantics_gleaning('LK', body, [{'subtype': 'formula', 'excerpt': body}])
                self.assertTrue(audit['unaccounted_annotation_signals'])

    def test_promotion_remark_reaches_tip_review_and_requires_accounting(self):
        sigs = scan_knowledge_body_signals(TIP, 'LK')
        self.assertTrue(sigs['tip_analogy_signals'])
        self.assertFalse(audit_semantics_gleaning('LK', TIP, [])['gleaning_complete'])
        result = audit_semantics_gleaning('LK', TIP, [], extracted_annotations=[{'kind': 'tip', 'excerpt': TIP}])
        self.assertTrue(result['gleaning_complete'])

    def test_broad_coordinate_card_cannot_silently_cover_three_named_definitions(self):
        signals = scan_knowledge_body_signals(COORDS, 'LK')
        clauses = [s for s in signals['concept_definition_signals'] if s['cue'] == 'parallel_definition_clause']
        self.assertEqual(len(clauses), 3)
        for signal, term in zip(clauses, ['横坐标', '纵坐标', '竖坐标']):
            self.assertIn(term, signal['excerpt'])
        for excerpt in [COORDS, '坐标', '横坐标']:
            audit = audit_semantics_gleaning('LK', COORDS, [{'subtype': 'concept', 'excerpt': excerpt}])
            pending = [s for s in audit['unaccounted_concept_signals'] if s['cue'] == 'parallel_definition_clause']
            self.assertGreaterEqual(len(pending), 2)
        audit = audit_semantics_gleaning('LK', COORDS,
            [{'subtype': 'concept', 'excerpt': term} for term in ['横坐标', '纵坐标', '竖坐标']])
        self.assertFalse(audit['unaccounted_concept_signals'])

    def test_math_commas_do_not_create_fake_definition_clauses(self):
        body = r'向量 $p=(x,y,z)$ 叫做坐标向量。'
        sigs = scan_knowledge_body_signals(body, 'LK')
        self.assertFalse(any(s['cue'] == 'parallel_definition_clause' for s in sigs['concept_definition_signals']))

    def test_cue_can_be_explicitly_reviewed_as_prose_without_forcing_a_tip(self):
        body = '也就是说，结论可以直接使用。'
        sig = scan_knowledge_body_signals(body, 'LK')['tip_analogy_signals'][0]
        result = audit_semantics_gleaning('LK', body, [], [{'signal_id': sig['signal_id'],
            'disposition': 'prose_only', 'reason': '承接语，不包含独立提示。'}])
        self.assertTrue(result['gleaning_complete'])


class SemanticCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def artifacts(self, body, *, annotation=None, anchors=()):
        raw = self.root / 'book.raw.md'; raw.write_text(body + '\n')
        cf = self.root / 'chunk-final.json'
        atom = {'local_id': 'LK', 'canonical_local_id': 'LK', 'kind': 'knowledge',
                'title': '空间向量的记号', 'learning_objective': '能理解向量记号。',
                'lesson_key': 'l', 'scope_key': 'l', 'source_range': [1, 1]}
        atomic_write_json(cf, seal_artifact({'status': 'passed', 'paths': {'raw_markdown': str(raw)},
            'book': {'source_label': '教材'}, 'atoms': [atom],
            'conventions': [annotation] if annotation else [], 'tips': []}))
        review = {'schema_version': 'chunks-semantics-review/v2', 'review_method': 'llm',
            'chunk_final_sha256': sha256_file(cf), 'knowledge_semantics': [{'knowledge_local_id': 'LK',
            'focus': {'text': '向量记号', 'excerpt': body}, 'concepts': [], 'inline_anchors': list(anchors)}],
            'relations': []}
        path = self.root / 'semantics-review.json'; atomic_write_json(path, review)
        return cf, path

    def test_missing_convention_blocks_and_correct_R_passes_without_duplicate_formula(self):
        body = r'$a\cdot a$ 也记作 $a^2$。'
        cf, review = self.artifacts(body)
        with self.assertRaisesRegex(ValueError, 'D9_gleaning_unaccounted'):
            finalize_semantics(cf, review, self.root)
        job = load_json(self.root / 'gleaning-job.json')
        self.assertEqual(job['unaccounted_annotation_count'], 1)
        annotation = {'local_id': 'LR', 'title': '向量的平方记号', 'source_knowledge_ids': ['LK'],
                      'source_range': [1, 1], 'body': body}
        cf, review = self.artifacts(body, annotation=annotation)
        jobs = prepare_semantics_jobs(cf, self.root)
        self.assertEqual(jobs['conventions'][0]['excerpt'], body)
        final = finalize_semantics(cf, review, self.root)
        self.assertEqual(final['status'], 'passed')
        self.assertEqual(final['concepts'], [])

    def test_full_statement_survives_semantic_to_materialization_handoff(self):
        annotation = {'local_id': 'LR', 'title': '夹角范围规定', 'source_knowledge_ids': ['LK'],
                      'source_range': [1, 1], 'body': ANGLE}
        anchor = {'anchor_text': ANGLE, 'target_local_id': 'LR', 'anchor_scope': 'statement'}
        cf, review = self.artifacts(ANGLE, annotation=annotation, anchors=[anchor])
        final = finalize_semantics(cf, review, self.root)
        anchors = final['inline_anchors']['LK']
        self.assertEqual(anchors, [anchor])
        output, count = inject_safe_inline_links(ANGLE, anchors,
            from_rel='知识点/知识点-夹角.md', atom_paths={'LR': '约定与规定/约定-夹角范围.md'})
        self.assertEqual(count, 1)
        self.assertIn('[' + ANGLE + '](', output)

    def test_unsafe_or_missing_anchor_is_rejected_instead_of_silently_dropped(self):
        body = '已知一个向量。'
        for term in ['不存在的术语', '$p$']:
            cf, review = self.artifacts(body, anchors=[{'anchor_text': term, 'target_local_id': 'LK'}])
            with self.assertRaisesRegex(ValueError, 'inline_anchor_source'):
                finalize_semantics(cf, review, self.root)


class StatementLinkTests(unittest.TestCase):
    def test_entire_angle_convention_is_linked_with_math_bytes_preserved(self):
        output, count = inject_safe_inline_links(ANGLE,
            [{'anchor_text': ANGLE, 'target_local_id': 'LR', 'anchor_scope': 'statement'}],
            from_rel='知识点/知识点-夹角.md', atom_paths={'LR': '约定与规定/约定-夹角范围.md'})
        self.assertEqual(count, 1)
        self.assertTrue(output.startswith('[' + ANGLE + ']('))
        self.assertEqual(output.split('](', 1)[0][1:], ANGLE)

    def test_statement_link_cannot_rewrite_its_mathematical_content(self):
        with self.assertRaisesRegex(ValueError, 'preserve the exact source'):
            inject_safe_inline_links(ANGLE, [{'anchor_text': ANGLE, 'target_local_id': 'LR',
                'anchor_scope': 'statement', 'display_text': '另一条公式'}],
                from_rel='知识点/知识点-夹角.md', atom_paths={'LR': '约定与规定/约定-夹角范围.md'})

    def test_partial_math_existing_link_and_code_are_not_wrapped(self):
        for body, term in [(r'记作 $a^2$。', '记作 $a'),
                           ('[通常规定](note.md)', '通常规定'),
                           ('`通常规定`', '通常规定')]:
            self.assertIsNone(find_anchor_span(body, term, 'statement'))
        self.assertIsNone(find_anchor_span(ANGLE, ANGLE))


class LayoutBoundaryTests(unittest.TestCase):
    def records(self):
        return [{'local_id': lid, 'canonical_local_id': lid, 'kind': 'knowledge',
                 'lesson_key': 'l', 'source_range': [line, line]}
                for lid, line in [('LKtheorem', 10), ('LKbasis', 12)]]

    def validate(self, blocks, groups=()):
        errors = []
        _validate_lesson_layouts({'l': blocks}, self.records(), [], {}, errors, continuity_groups=groups)
        return errors

    def test_continuous_theorem_and_basis_cannot_be_separated_by_a_heading(self):
        embeds = [{'type': 'embed', 'local_id': k} for k in ['LKtheorem', 'LKbasis']]
        group = [{'lesson_key': 'l', 'local_ids': ['LKtheorem', 'LKbasis'],
                  'rationale': '基底定义紧接基本定理，构成连续讲解。'}]
        self.assertEqual(self.validate(embeds, group), [])
        split = [embeds[0], {'type': 'heading', 'level': 3, 'text': '另一段'}, embeds[1]]
        self.assertTrue(any(e['gate'] == 'lesson_continuity' for e in self.validate(split, group)))

    def test_declared_continuity_without_any_layout_is_rejected(self):
        errors = []
        _validate_lesson_layouts(None, self.records(), [], {}, errors,
            continuity_groups=[{'lesson_key': 'l', 'local_ids': ['LKtheorem', 'LKbasis'], 'rationale': '连续讲解'}])
        self.assertTrue(any(e['gate'] == 'lesson_continuity' for e in errors))

    def test_short_definition_tail_requires_individual_critic_review(self):
        chunk = {'granularity_advisories': [{'kind': 'micro_stub_teaching_view_advisory', 'view_local_id': 'LXtail'}]}
        self.assertEqual(pending_view_boundary_reviews(chunk, {'status': 'passed'}), ['LXtail'])
        merge = {'view_boundary_verdicts': [{'view_local_id': 'LXtail', 'decision': 'merge', 'rationale': '定义应接回上文。'}]}
        self.assertEqual(pending_view_boundary_reviews(chunk, merge), ['LXtail'])
        keep = {'view_boundary_verdicts': [{'view_local_id': 'LXtail', 'decision': 'keep',
            'rationale': '对照源文，活动在此结束，该片段自身具有明确对象、条件及独立的结论。'}]}
        self.assertEqual(pending_view_boundary_reviews(chunk, keep), [])

    def test_reordered_duplicate_and_other_lesson_embeds_are_rejected(self):
        embeds = [{'type': 'embed', 'local_id': k} for k in ['LKtheorem', 'LKbasis']]
        self.assertTrue(any(e['gate'] == 'lesson_layouts_source_order' for e in self.validate(embeds[::-1])))
        self.assertTrue(any('duplicate_embed' in e['detail'] for e in self.validate(embeds + embeds)))
        errors = []
        _validate_lesson_layouts({'other': embeds}, self.records(), [], {}, errors)
        self.assertTrue(any('other_lesson' in e['detail'] for e in errors))

    def test_caption_cannot_be_relabelled_as_a_knowledge_card(self):
        self.assertIn('caption_only_is_not_independent_knowledge', validate_v2_body('knowledge', '图1.1-8'))
        self.assertNotIn('caption_only_is_not_independent_knowledge',
                         validate_v2_body('knowledge', '![](image.jpg)\n图1.1-8'))

    def test_caption_only_view_rejected_but_picture_with_caption_stays_valid(self):
        for caption_only in [True, False]:
            lines = ['图1.1-8'] if caption_only else ['![](image.jpg)', '图1.1-8']
            atom = {'local_id': 'LK', 'kind': 'knowledge', 'lesson_key': 'l', 'source_range': [1, len(lines)]}
            view = {'local_id': 'LX', 'knowledge_local_id': 'LK', 'lesson_key': 'l',
                'source_ranges': [[1, len(lines)]], 'source_sha256': sha256_text('\n'.join(lines)),
                'rationale': '按源图位置呈现。'}
            dec = {'teaching_excerpts': [view], 'lesson_layouts': {'l': [{'type': 'embed', 'local_id': 'LX'}]}}
            errors = []
            validate_teaching_excerpts(dec, [atom], [], lines, [], [], errors)
            if caption_only:
                self.assertTrue(any('caption_only_view' in e['detail'] for e in errors))
            else:
                self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
