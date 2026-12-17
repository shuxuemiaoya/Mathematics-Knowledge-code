"""Audited source-only context and chronological teaching views of unchanged knowledge identities.

All boundaries and placements are authored by the LLM review. This module only
checks exact source ownership, digests, coverage and the declared presentation.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from chunks_core import (ACTIVITY_HEADING_RAW_RE, is_caption_only, normalize_atom_ranges,
                         sha256_text, slice_source_ranges,
                         strip_leading_activity_marker, validate_katex)


def source_lines(atom, lines, excluded=()):
    excluded = set(excluded)
    return {i for a, b in normalize_atom_ranges(atom) for i in range(a, b + 1)
            if i not in excluded and lines[i - 1].strip()}


def context_text(item, lines):
    a, b = item['source_range']
    text = '\n'.join(lines[a - 1:b])
    lo, hi = item['char_range']
    return text[lo:hi]


def knowledge_body(atom, lines, *, skip_lines=(), strip_heading_prefix_lines=()):
    """Use the identical source slicing rule for semantic evidence and materialization."""
    owned = strip_leading_activity_marker(slice_source_ranges(
        lines, normalize_atom_ranges(atom), skip_lines=set(skip_lines),
        strip_heading_prefix_lines=set(strip_heading_prefix_lines)))
    contexts = [context_text(c, lines) for c in atom.get('context_source_ranges', [])]
    return '\n\n'.join([*contexts, owned]).strip()


def validate_knowledge_contexts(atoms, lines, excluded, errors):
    """Contexts never participate in primary coverage, and must belong to one explicit P."""
    by_id = {a.get('local_id'): a for a in atoms}
    result = {}
    for atom in atoms:
        if atom.get('kind') != 'knowledge':
            continue
        kid = atom['local_id']
        contexts = atom.get('context_source_ranges') or []
        review = atom.get('independence_review') or {}
        required = review.get('required_context_sha256') or []
        local_errors = []
        def fail(msg):
            local_errors.append({'gate': 'D2_source_context', 'local_id': kid, 'detail': msg})
        if review.get('context_required') and not contexts:
            fail('required_source_context_missing')
        normalized = []
        for c in contexts:
            if not isinstance(c, dict):
                fail('context_must_be_object'); continue
            parent = by_id.get(c.get('source_parent_problem_id'))
            if not parent or parent.get('kind') != 'problem':
                fail('context_parent_must_be_problem'); continue
            if (parent.get('lesson_key') != atom.get('lesson_key') or
                parent.get('scope_key') != atom.get('scope_key')):
                fail('context_parent_must_share_reviewed_teaching_scope'); continue
            sr, cr = c.get('source_range'), c.get('char_range')
            if (not isinstance(sr, list) or len(sr) != 2 or
                not all(type(n) is int for n in sr) or not 1 <= sr[0] <= sr[1] <= len(lines)):
                fail('context_source_range_invalid'); continue
            if not all(any(a <= n <= b for a, b in normalize_atom_ranges(parent))
                       for n in range(sr[0], sr[1] + 1)):
                fail('context_outside_parent_problem'); continue
            raw = '\n'.join(lines[sr[0] - 1:sr[1]])
            if (not isinstance(cr, list) or len(cr) != 2 or
                not all(type(n) is int for n in cr) or not 0 <= cr[0] < cr[1] <= len(raw)):
                fail('context_character_range_invalid'); continue
            exact = raw[cr[0]:cr[1]]
            if c.get('excerpt') != exact or c.get('excerpt_sha256') != sha256_text(exact):
                fail('context_excerpt_or_digest_mismatch'); continue
            if c.get('role') != 'givens' or not c.get('rationale'):
                fail('context_requires_givens_review'); continue
            if (re.search(r'[?？]|如何|怎样|为什么|是否|请问|试问|求证|求出', exact) or
                any(ACTIVITY_HEADING_RAW_RE.match(x) for x in exact.splitlines())):
                fail('context_contains_question_or_activity'); continue
            if validate_katex(exact):
                fail('context_math_is_not_closed'); continue
            normalized.append(dict(c))
        hashes = [c['excerpt_sha256'] for c in normalized]
        if required and Counter(hashes) != Counter(required):
            fail('required_mathematical_conditions_not_fully_preserved')
        errors.extend(local_errors)
        result[kid] = normalized
    return result


def validate_teaching_excerpts(dec, atoms, tips, lines, excluded, strip_headers, errors, structure=None):
    """An interrupted K is allowed only with complete, source-ordered actual presentation."""
    declarations = dec.get('teaching_excerpts') or []
    consumptions = dec.get('tip_consumptions') or []
    if not declarations and not consumptions:
        return {'views': [], 'tip_consumptions': [], 'approved_knowledge_ids': set(), 'audit': [], 'exclusive_coverage': {}}
    by_id = {a['local_id']: a for a in atoms}
    ks = {k: a for k, a in by_id.items() if a['kind'] == 'knowledge'}
    ts = {t['local_id']: t for t in tips}
    owner = {}
    for a in atoms:
        for n in source_lines(a, lines, excluded): owner[n] = a
    views, used_ids, by_k, tip_by_k = [], set(by_id) | set(ts), defaultdict(list), defaultdict(list)
    bad_parents = set()
    audit = []
    def fail(k, msg):
        bad_parents.add(k)
        errors.append({'gate': 'D5_teaching_excerpts', 'local_id': k, 'detail': msg})
    def ranges_of(obj, k, exclusive=False):
        ranges = obj.get('source_ranges')
        if not isinstance(ranges, list) or not ranges:
            fail(k, 'missing_source_ranges'); return None
        if any(not isinstance(r, list) or len(r) != 2 or not all(type(n) is int for n in r)
               or not 1 <= r[0] <= r[1] <= len(lines) for r in ranges):
            fail(k, 'invalid_source_ranges'); return None
        owned = source_lines(ks[k], lines, excluded)
        selected = [n for a, b in ranges for n in range(a, b + 1)
                    if n not in set(excluded) and lines[n - 1].strip()]
        if (not selected or selected != sorted(selected) or len(selected) != len(set(selected)) or
            (not exclusive and not set(selected) <= owned) or
            (exclusive and any(n in owner for n in selected))):
            fail(k, 'view_or_tip_outside_parent_or_overlapping'); return None
        if exclusive:
            scopes=[sc['range'] for sc in (structure or {}).get('scopes',[]) if sc.get('lesson_key')==obj.get('lesson_key')]
            if not scopes or not all(any(a<=n<=b for a,b in scopes) for n in selected):
                fail(k,'exclusive_tip_outside_declared_lesson_scope'); return None
        return ranges, selected
    whole_source_keys = {ext["key"] for chapter in (structure or {}).get("chapters", [])
                         for ext in chapter.get("extension_units", [])
                         if ext.get("presentation") == "whole-source"}
    for view in declarations:
        if view.get("lesson_key") in whole_source_keys:
            fail(str(view.get("knowledge_local_id")), "whole_source_reading_must_not_have_views")
            continue
        k = view.get('knowledge_local_id')
        if k not in ks:
            fail(str(k), 'unknown_parent_knowledge'); continue
        vid = view.get('local_id')
        if not isinstance(vid, str) or not vid.startswith('LX') or vid in used_ids:
            fail(k, 'missing_duplicate_or_non_view_identity'); continue
        used_ids.add(vid)
        r = ranges_of(view, k)
        if not r: continue
        ranges, selected = r
        if view.get('lesson_key') != ks[k].get('lesson_key') or not view.get('rationale'):
            fail(k, 'view_lesson_or_review_missing'); continue
        raw = slice_source_ranges(lines, ranges, skip_lines=set(excluded),
                                  strip_heading_prefix_lines=set(strip_headers))
        if view.get('source_sha256') != sha256_text(raw):
            fail(k, 'view_source_digest_mismatch'); continue
        if is_caption_only(raw):
            fail(k, "caption_only_view_must_stay_with_its_figure")
            continue
        if validate_katex(raw) or any(ACTIVITY_HEADING_RAW_RE.match(x) for x in raw.splitlines()):
            fail(k, 'view_math_unclosed_or_swallowed_activity'); continue
        envelope = range(min(selected), max(selected) + 1)
        if any(n in owner and owner[n]['kind'] in {'problem','question','answer'} for n in envelope):
            fail(k, 'view_jumps_over_problem_question_or_answer'); continue
        if any(ACTIVITY_HEADING_RAW_RE.match(lines[n-1]) for n in envelope):
            fail(k, 'view_crosses_activity_heading'); continue
        v = {**view, 'kind': 'exposition-view', 'organizer_role': 'source-exposition-view',
             'source_range': list(ranges[0]), 'source_body_sha256': sha256_text(raw),
             'source_line_numbers': selected}
        views.append(v); by_k[k].append((v, selected))
    normalized_consumptions = []
    for use in consumptions:
        k, tid = use.get('knowledge_local_id'), use.get('tip_local_id')
        if k not in ks or tid not in ts:
            fail(str(k), 'unknown_tip_consumption_parent_or_tip'); continue
        mode=use.get('source_ownership')
        if mode not in {'knowledge-owned','exclusive'}:
            fail(k,'tip_consumption_requires_explicit_source_ownership'); continue
        r = ranges_of(use, k, exclusive=mode=='exclusive')
        if not r: continue
        ranges, selected = r; tip = ts[tid]
        if (k not in tip.get('source_knowledge_ids', []) or
            use.get('lesson_key') != ks[k].get('lesson_key') or
            tip.get('lesson_key') not in (None, use.get('lesson_key'))):
            fail(k, 'tip_not_bound_to_this_knowledge_and_lesson'); continue
        tip_ranges = tip.get('source_ranges') or ([tip['source_range']] if tip.get('source_range') else [])
        if not set(selected) <= {n for a,b in tip_ranges for n in range(a,b+1)}:
            fail(k, 'tip_consumption_not_in_tip_source_evidence'); continue
        raw = slice_source_ranges(lines, ranges, skip_lines=set(excluded),
                                  strip_heading_prefix_lines=set(strip_headers))
        if (use.get('source_excerpt') != raw or use.get('source_sha256') != sha256_text(raw) or
            use.get('tip_body_sha256') != sha256_text(tip['body'].strip()) or not use.get('rationale')):
            fail(k, 'tip_consumption_digest_or_review_mismatch'); continue
        u = {**use, 'source_line_numbers': selected}; normalized_consumptions.append(u);tip_by_k[k].append((u, selected))
    requested = set(by_k) | set(tip_by_k)
    exclusive_coverage={}
    for k, uses in tip_by_k.items():
        for u, nums in uses:
            if u['source_ownership']=='exclusive':
                for n in nums:
                    if n in exclusive_coverage:fail(k,'exclusive_tip_source_overlap')
                    exclusive_coverage[n]=u['tip_local_id']
    layouts = dec.get('lesson_layouts') or {}
    view_map = {v['local_id']: v for v in views}
    tip_anchors = {u["tip_local_id"]:min(nums) for uses in tip_by_k.values() for u,nums in uses}
    for k in sorted(requested):
        lesson = ks[k].get('lesson_key'); blocks = layouts.get(lesson, [])
        embeds = [b.get('local_id') for b in blocks if b.get('type') == 'embed']
        owned_uses=[(u,nums) for u,nums in tip_by_k[k] if u['source_ownership']=='knowledge-owned']
        coverage = Counter(n for _, nums in by_k[k] + owned_uses for n in nums)
        replaces_k=bool(by_k[k] or owned_uses)
        expected = source_lines(ks[k], lines, excluded)
        if replaces_k and (set(coverage) != expected or any(n != 1 for n in coverage.values()) or not by_k[k]):
            fail(k, 'knowledge_lines_must_be_covered_exactly_once_by_views_and_bound_tips')
        if replaces_k and k in embeds:
            fail(k, 'full_knowledge_must_not_be_embedded_with_its_teaching_views')
        for v, nums in by_k[k]:
            all_layout_ids = [b.get('local_id') for blocks in layouts.values() for b in blocks if b.get('type')=='embed']
            if embeds.count(v['local_id']) != 1 or all_layout_ids.count(v['local_id']) != 1:
                fail(k, 'each_teaching_view_must_be_embedded_exactly_once')
        for u, nums in tip_by_k[k]:
            if embeds.count(u['tip_local_id']) != 1:
                fail(k, 'consumed_tip_must_be_embedded_exactly_once')
            tip_anchors[u['tip_local_id']] = min(nums)
        # Check the actual declared sequence, rather than sorting it into validity.
        anchors=[]
        for lid in embeds:
            if lid in view_map:
                anchors.append((lid, min(source_lines(view_map[lid], lines, excluded))))
            elif lid in tip_anchors:
                anchors.append((lid, tip_anchors[lid]))
            elif lid in by_id and by_id[lid]['kind'] in {'knowledge','problem','question'}:
                anchors.append((lid, min(source_lines(by_id[lid], lines, excluded))))
        if any(a[1] > b[1] for a,b in zip(anchors,anchors[1:])):
            fail(k, 'actual_lesson_layout_is_not_in_source_order')
        audit.append({'knowledge_local_id': k, 'lesson_key':lesson,
                      'view_ids':[v['local_id'] for v,_ in by_k[k]],
                      'consumed_tip_ids':[u['tip_local_id'] for u,_ in tip_by_k[k]],
                      'owned_nonblank_line_count':len(expected),
                      'presentation_line_count':len(coverage),
                      'actual_layout_source_anchors':anchors})
    approved = set(by_k) - bad_parents
    valid_tip_ids={u['tip_local_id'] for k,uses in tip_by_k.items() if k not in bad_parents for u,_ in uses}
    exclusive_coverage={n:tid for n,tid in exclusive_coverage.items() if tid in valid_tip_ids}
    return {'views':views, 'tip_consumptions':normalized_consumptions,
            'approved_knowledge_ids':approved, 'audit':audit, 'exclusive_coverage':exclusive_coverage}


def pending_view_boundary_reviews(chunk, review):
    """A short-fragment warning needs an explicit Critic decision, not a global 'passed'."""
    required = {a['view_local_id'] for a in chunk.get('granularity_advisories', [])
                if a.get('kind') == 'micro_stub_teaching_view_advisory'}
    kept = {v.get('view_local_id') for v in (review.get('view_boundary_verdicts') or [])
            if isinstance(v, dict) and v.get('decision') == 'keep' and str(v.get('rationale') or '').strip()}
    return sorted(required - kept)
