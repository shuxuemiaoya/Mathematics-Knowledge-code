#!/usr/bin/env python3
"""Hash-bound, fail-closed migration from published sources to reviewed chunks.

This is an isolated proposal. Normal imports retain the changed-snapshot guard.
Migration requires a complete LLM-reviewed old/new identity manifest. Canvas files
are never mutated; retirement of a Canvas target is rejected until Curator acts.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from link_to_mathmap import _atomic_write_bytes

BASELINE = 'reviewed-chunks-migration-baseline'
REVIEW = 'reviewed-chunks-migration-review'
PLAN = 'reviewed-chunks-migration-plan'


def sha(data):
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def packed(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def seal(value):
    value = {k: v for k, v in value.items() if k != 'artifact_sha256'}
    value['artifact_sha256'] = sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')))
    return value


def verify(value, kind):
    if value.get('version') != 1 or value.get('kind') != kind or seal(value).get('artifact_sha256') != value.get('artifact_sha256'):
        raise ValueError('Missing or stale sealed ' + kind)


def local(vault, relative):
    path = (vault / relative).resolve()
    if not path.is_relative_to(vault.resolve()) or Path(relative).is_absolute():
        raise ValueError('Migration path escapes vault: ' + str(relative))
    return path


def digest(path):
    if path.is_symlink():
        raise ValueError('Migration does not follow symbolic links: ' + str(path))
    return sha(path.read_bytes()) if path.is_file() else None


def _load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def frontmatter_blocks(frontmatter):
    """Retain complete top-level YAML blocks without parsing custom values."""
    if frontmatter is None:
        return [], []
    leading, blocks, current, seen = [], [], None, set()
    for line in frontmatter.splitlines():
        match = re.match(r"^([^\s:#][^:]*):(?:[ \t].*|)$", line)
        if match:
            key = match.group(1)
            if key in seen or key.strip() != key or key.startswith(('"', "'", '{', '[')):
                raise ValueError('Unsupported or duplicate YAML key')
            seen.add(key)
            current = [key, [line]]
            blocks.append(current)
        elif line and not line[0].isspace() and not line.lstrip().startswith('#'):
            raise ValueError('Unsupported top-level YAML structure')
        elif current is None:
            leading.append(line)
        else:
            current[1].append(line)
    return leading, [(key, '\n'.join(lines)) for key, lines in blocks]


def render_preserved_frontmatter(props, old_frontmatter):
    """New managed values win; every other old block stays byte-for-byte."""
    from import_book_chunks import _render_frontmatter
    leading, blocks = frontmatter_blocks(old_frontmatter)
    rendered = _render_frontmatter(props)
    extra = list(leading)
    for key, raw in blocks:
        if key not in props:
            extra.append(raw)
        else:
            first, *continuations = raw.splitlines()
            # Retain standalone comments attached to a managed property. Inline
            # comments on a replaced value require explicit author resolution.
            if re.search(r'\s#', first):
                raise ValueError('Managed YAML value has an inline comment requiring explicit preservation')
            extra.extend(line for line in continuations if line.lstrip().startswith('#'))
    if not extra:
        return rendered
    prefix = rendered.rsplit('---', 1)[0].rstrip('\n')
    return prefix + '\n' + '\n'.join(extra) + '\n---\n\n'


def _properties(frontmatter, path):
    # Only managed scalar fields need parsed values. Complete custom and
    # multiline metadata is separately retained by render_preserved_frontmatter.
    from import_book_chunks import _parse_yaml_map
    frontmatter_blocks(frontmatter)
    return _parse_yaml_map(frontmatter)


def _organizer_envelope(vault, baseline, review, path):
    from import_book_chunks import _split_frontmatter
    policy = review.get('organizer_merges', {}).get(path)
    if not policy:
        return None
    file = local(vault, path)
    if not file.is_file() or policy.get('sha256') != digest(file) or not policy.get('reason'):
        raise ValueError('Organizer merge lacks current hash and review reason: ' + path)
    registry = _load(local(vault, baseline['registry_path']))
    if registry['files'].get(path) != digest(file):
        raise ValueError('Organizer merge cannot overwrite unknown registry drift: ' + path)
    body = _split_frontmatter(file.read_text(encoding='utf-8-sig'))[1].strip()
    mode = policy.get('mode')
    if mode == 'managed-block':
        begin, end = policy.get('begin'), policy.get('end')
        if (not isinstance(begin, str) or not isinstance(end, str) or not begin or not end
                or body.count(begin) != 1 or body.count(end) != 1):
            raise ValueError('Organizer managed markers must be unique existing boundaries: ' + path)
        left, right = body.index(begin) + len(begin), body.index(end)
        if left > right:
            raise ValueError('Organizer managed boundaries are reversed: ' + path)
        return {'mode': mode, 'prefix': body[:left] + '\n\n', 'suffix': '\n\n' + body[right:],
                'old_body_sha256': sha(body), 'old_file_sha256': digest(file)}
    if mode == 'reviewed-generated-body':
        # This explicitly bounded old body is source-generated. Any known
        # contribution marker must have a lossless managed-block policy instead.
        if ('mathmap-knowledge-contribution:' in body or policy.get('generated_body_sha256') != sha(body)
                or policy.get('annotations_reviewed_absent') is not True):
            raise ValueError('Whole organizer replacement has annotations or lacks exact body review: ' + path)
        return {'mode': mode, 'prefix': '', 'suffix': '', 'old_body_sha256': sha(body), 'old_file_sha256': digest(file)}
    raise ValueError('Unsupported organizer merge policy: ' + path)


def prepare(vault, source_id, chunk_root, output='Mathmap'):
    vault, chunk_root = Path(vault).resolve(), Path(chunk_root).resolve()
    target = local(vault, output)
    if target == vault or not target.is_dir():
        raise ValueError('Migration requires an existing bounded Mathmap directory')
    registry_path = f'{output}/.mathmap-linker/import-registry.json'
    source_path = f'{output}/.mathmap-linker/sources/{source_id}.json'
    registry, source = _load(local(vault, registry_path)), _load(local(vault, source_path))
    if source_id not in registry.get('sources', {}) or source.get('source_id') != source_id:
        raise ValueError('Published source identity is missing or inconsistent')
    report_path = chunk_root / 'chunking-report.json'
    report = _load(report_path)
    if report.get('book', {}).get('source_id') != source_id:
        raise ValueError('New chunks must retain the published source_id')
    if report['book'].get('inventory_sha256') == registry['sources'][source_id].get('inventory_sha256'):
        raise ValueError('Unchanged snapshots use ordinary import, not migration')
    inventory = {}
    for path in sorted(chunk_root.rglob('*')):
        if path.is_file():
            if path.is_symlink():
                raise ValueError('Chunk package contains a symbolic link')
            inventory[path.relative_to(chunk_root).as_posix()] = sha(path.read_bytes())
    expected = {}
    # Freeze every possible Markdown/Canvas referrer. This is read-only and
    # prevents an unobserved reference being added between plan and apply.
    for path in sorted(vault.rglob('*')):
        relative_parts = path.relative_to(vault).parts
        if (not path.is_file() or '.git' in relative_parts
                or '.mathmap-linker/backups/' in path.as_posix()):
            continue
        rel = path.relative_to(vault).as_posix()
        if path.suffix in {'.md', '.canvas'} or rel in registry.get('files', {}):
            expected[rel] = digest(path)
    for rel in [registry_path, source_path, f'{output}/.mathmap-linker/knowledge-number-ledger.json',
                f'{output}/.mathmap-linker/exercise-number-ledger.json',
                f'{output}/.mathmap-linker/source-archives/{source_id}.zip']:
        expected[rel] = digest(local(vault, rel))
    old_units = {}
    for key, unit in source.get('units', {}).items():
        identifier = unit.get('global_id') or unit.get('id')
        if not identifier or not unit.get('destination'):
            raise ValueError('Published unit lacks identity or destination: ' + key)
        slim = {'id': identifier, 'kind': unit['kind'], 'destination': unit['destination']}
        if identifier in old_units and old_units[identifier] != slim:
            raise ValueError('Published identity has incompatible duplicate units: ' + identifier)
        old_units[identifier] = slim
    for identity in old_units.values():
        if identity['kind'] == 'knowledge':
            for container in ['concept-ownership', 'article-reviews']:
                name = f"{output}/.mathmap-linker/{container}/{identity['id']}.json"
                expected[name] = digest(local(vault, name))
    owned = {name: owners for name, owners in registry.get('owners', {}).items() if source_id in owners}
    for name in owned:
        expected.setdefault(name, digest(local(vault, name)))
    return seal({'version': 1, 'kind': BASELINE, 'source_id': source_id, 'output': output,
                 'chunk_root': str(chunk_root), 'report_sha256': sha(report_path.read_bytes()),
                 'chunk_inventory': inventory, 'old_inventory_sha256': registry['sources'][source_id]['inventory_sha256'],
                 'new_inventory_sha256': report['book']['inventory_sha256'],
                 'registry_path': registry_path, 'source_path': source_path,
                 'expected': expected, 'owned': owned, 'old_units': old_units})



def rebase_protected_fragment(text, old_owner, new_owner, redirects):
    """Mechanically retain annotation links when a reviewed identity moves."""
    import posixpath
    from integrate_sources import MD_RE, WIKI_RE, _markdown_destination, _prose_parts
    def md(match):
        raw, title = _markdown_destination(match.group(2))
        decoded = unquote(raw.strip().strip('<>'))
        if not decoded or decoded.startswith('#') or urlsplit(decoded).scheme:
            return match.group(0)
        name, sep, anchor = decoded.partition('#')
        resolved = posixpath.normpath(posixpath.join(str(Path(old_owner).parent), name))
        if resolved.startswith('../') or resolved.startswith('/'):
            raise ValueError('Protected annotation link escapes vault')
        target = redirects.get(resolved, resolved)
        relative = quote(posixpath.relpath(target, str(Path(new_owner).parent)), safe='/.-_')
        return match.group(1)+relative+(('#'+anchor) if sep else '')+title+match.group(3)
    def wiki(match):
        raw, alias_sep, alias = match.group(2).partition('|')
        name, anchor_sep, anchor = unquote(raw).partition('#')
        target = redirects.get(name)
        if target is None:
            matches = [value for old, value in redirects.items() if Path(old).stem == Path(name).stem]
            if '/' not in name and len(matches) == 1:
                target = matches[0]
        if target is None:
            return match.group(0)
        return match.group(1)+'[['+target+(('#'+anchor) if anchor_sep else '')+(('|'+alias) if alias_sep else '')+']]'
    return ''.join(part if protected else WIKI_RE.sub(wiki, MD_RE.sub(md, part))
                   for protected, part in _prose_parts(text))



def _existing_concept_bindings(vault, baseline, review, atoms):
    """Only existing C identities proved by this source's old K ownership may bind."""
    from import_book_chunks import _split_frontmatter, _parse_yaml_map
    bindings = {}
    for lid, entry in review.get('existing_concept_bindings', {}).items():
        if lid not in atoms or atoms[lid]['kind'] != 'concept_formula' or not entry.get('reason'):
            raise ValueError('Existing concept binding has unknown role or lacks semantic review')
        path, gid, kid = entry.get('destination'), entry.get('id'), entry.get('source_knowledge_id')
        if (kid not in baseline['old_units'] or baseline['old_units'][kid]['kind'] != 'knowledge'
                or not isinstance(path, str) or not local(vault, path).is_relative_to(local(vault, baseline['output']))
                or entry.get('sha256') != digest(local(vault, path)) or path not in baseline['expected']):
            raise ValueError('Existing concept is not bound to the frozen source ownership evidence')
        props = _parse_yaml_map(_split_frontmatter(local(vault, path).read_text(encoding='utf-8-sig'))[0])
        if props.get('id') != gid or props.get('kind') != 'concept_formula':
            raise ValueError('Existing concept identity/kind differs from reviewed binding')
        ownership_path = f"{baseline['output']}/.mathmap-linker/concept-ownership/{kid}.json"
        ownership = _load(local(vault, ownership_path))
        if not any(c.get('id') == gid and c.get('path') == path for c in ownership.get('concepts', [])):
            raise ValueError('Old source K does not directly own the reviewed existing concept')
        if path not in review.get('reviewed_current_versions', {}):
            raise ValueError('Existing concept needs a full current-version/source-section content review')
        bindings[lid] = {'id': gid, 'destination': path, 'provenance_knowledge_id': kid}
    if len({b['id'] for b in bindings.values()}) != len(bindings):
        raise ValueError('Distinct upstream concept identities cannot collapse without upstream entity alignment')
    return bindings


def _reviewed_current_versions(vault, baseline, review, atoms, existing_bindings=None):
    """Validate explicit current-version reviews; absence never relaxes drift checks."""
    from import_book_chunks import _split_frontmatter, _parse_yaml_map
    registry = _load(local(vault, baseline['registry_path']))
    reviewed, local_data = {}, {}
    bound_existing_paths = {item['destination'] for item in (existing_bindings or {}).values()}
    for path, entry in review.get('reviewed_current_versions', {}).items():
        file = local(vault, path)
        if (path not in baseline['owned'] and path not in bound_existing_paths) or (not file.is_file() or entry.get('sha256') != digest(file)
                or entry.get('review_method') != 'llm' or not entry.get('reason')
                or not entry.get('learning_objective_equivalence')
                or entry.get('non_source_annotations_reviewed') is not True):
            raise ValueError('Current-version replacement lacks complete exact-hash content review: ' + path)
        fm, old_body = _split_frontmatter(file.read_text(encoding='utf-8-sig'))
        old_body = old_body.strip()
        if entry.get('body_sha256') != sha(old_body):
            raise ValueError('Current-version mathematical body hash changed: ' + path)
        lid = entry.get('replacement_local_id')
        if lid not in atoms:
            raise ValueError('Current-version review lacks a replacement local identity: ' + path)
        new_file = Path(baseline['chunk_root']) / atoms[lid]['path']
        new_body = _split_frontmatter(new_file.read_text(encoding='utf-8-sig'))[1].strip()
        if (entry.get('upstream_body_sha256') != sha(new_body)
                or not entry.get('source_excerpt') or entry['source_excerpt'] not in new_body):
            raise ValueError('Current-version source evidence differs from frozen upstream: ' + path)
        owners = sorted(registry.get('owners', {}).get(path, []))
        if entry.get('owners') != owners:
            raise ValueError('Current-version ownership changed: ' + path)
        props = _parse_yaml_map(fm)
        old_sources = props.get('来源', [])
        fragments = entry.get('protected_fragments')
        if not isinstance(fragments, list) or any(not isinstance(x, str) or not x or old_body.count(x) != 1 for x in fragments):
            raise ValueError('Every protected annotation must be an exact unique old-body fragment: ' + path)
        begins = re.findall(r'<!-- BEGIN mathmap-knowledge-contribution:[^>]+ -->', old_body)
        for begin in begins:
            end = begin.replace('<!-- BEGIN ', '<!-- END ', 1)
            if old_body.count(begin) != 1 or old_body.count(end) != 1:
                raise ValueError('Malformed contribution block: ' + path)
            segment = old_body[old_body.index(begin):old_body.index(end)+len(end)]
            if segment not in fragments:
                raise ValueError('External contribution must be protected in full: ' + path)
        envelope = None
        incoming_label = _load(Path(baseline['chunk_root'])/'chunking-report.json')['book']['source_label']
        if old_sources and incoming_label not in old_sources:
            if entry.get('append_source_label') != incoming_label:
                raise ValueError('Other-source text cannot be replaced without an explicit append-source preservation review: ' + path)
            old_complete = old_body if len(old_sources) > 1 else '## ' + old_sources[0] + '\n\n' + old_body
            envelope = {'prefix': old_complete + '\n\n## ' + incoming_label + '\n\n', 'suffix': ''}
            old_sources = [*old_sources, incoming_label]
        elif isinstance(old_sources, list) and len(old_sources) > 1:
            label = _load(Path(baseline['chunk_root'])/'chunking-report.json')['book']['source_label']
            if entry.get('source_section_label') != label:
                raise ValueError('Multi-source prose requires explicit same-source section replacement: ' + path)
            headers = list(re.finditer(r'(?m)^## ([^\n]+)\n', old_body))
            if [m.group(1).strip() for m in headers] != old_sources or old_body[:headers[0].start()].strip():
                raise ValueError('Multi-source headings do not exactly match source attribution: ' + path)
            index = old_sources.index(label) if label in old_sources else -1
            if index < 0:
                raise ValueError('Cannot replace a missing source section: ' + path)
            start = headers[index].end()
            finish = headers[index+1].start() if index+1 < len(headers) else len(old_body)
            section = old_body[start:finish].strip()
            if entry.get('old_source_section_sha256') != sha(section):
                raise ValueError('Reviewed old source section changed: ' + path)
            envelope = {'prefix': old_body[:start]+'\n', 'suffix': ('\n\n'+old_body[finish:]) if finish < len(old_body) else ''}
        elif set(owners) - {baseline['source_id']} and entry.get('shared_body_review') != 'common-mathematics-no-other-source-prose':
            raise ValueError('Shared common mathematics requires an explicit provenance/content review: ' + path)
        if lid in local_data:
            raise ValueError('Two old current versions target the same new local identity')
        local_data[lid] = {'old_path': path, 'frontmatter': fm, 'protected_fragments': fragments,
                           'envelope': envelope, 'sources': old_sources if envelope else None}
        reviewed[path] = {**entry, 'file_history_path': f"{baseline['output']}/.mathmap-linker/source-history/{baseline['source_id']}/{baseline['old_inventory_sha256']}/current-files/{path}"}
    return reviewed, local_data


def _review_data(vault, baseline, review):
    from import_book_chunks import _parse_yaml_map, _split_frontmatter
    verify(baseline, BASELINE)
    if (review.get('version') != 1 or review.get('kind') != REVIEW or review.get('status') != 'passed'
            or review.get('source_id') != baseline['source_id'] or review.get('baseline_sha256') != baseline['artifact_sha256']
            or review.get('review_method') != 'llm' or not str(review.get('reason', '')).strip()):
        raise ValueError('Migration review is missing, incomplete, or bound to another baseline')
    if prepare(vault, baseline['source_id'], baseline['chunk_root'], baseline['output']) != baseline:
        raise ValueError('Migration baseline is stale; prepare and review again')
    report = _load(Path(baseline['chunk_root']) / 'chunking-report.json')
    atoms = {a['local_id']: a for a in report['atoms']}
    if len(atoms) != len(report['atoms']):
        raise ValueError('Duplicate new local identities')
    old = baseline['old_units']
    existing_bindings = _existing_concept_bindings(vault, baseline, review, atoms)
    current_versions, current_local_data = _reviewed_current_versions(vault, baseline, review, atoms, existing_bindings)
    old_seen, new_seen, bindings, id_destinations = [], [], {}, review.get('identity_destinations', {})
    actions = {}
    for group in review.get('groups', []):
        action, olds, news = group.get('action'), group.get('old_ids', []), group.get('new_local_ids', [])
        if (not isinstance(olds, list) or not isinstance(news, list) or not group.get('reason')
                or not isinstance(group.get('evidence'), list) or not group['evidence']):
            raise ValueError('Every migration group requires explicit identities, reason and evidence')
        shapes = {'keep': len(olds) == len(news) == 1, 'replace': len(olds) == len(news) == 1,
                  'split': len(olds) == 1 and len(news) > 1, 'merge': len(olds) > 1 and len(news) == 1,
                  'retire': bool(olds) and not news, 'retain-legacy': bool(olds) and not news, 'new': not olds and bool(news)}
        if not shapes.get(action, False):
            raise ValueError('Invalid migration group cardinality/action')
        if any(x not in old for x in olds) or any(x not in atoms for x in news):
            raise ValueError('Migration group contains unknown old/new identity')
        old_seen.extend(olds); new_seen.extend(news)
        survivors = group.get('survivors', {})
        if action in {'keep', 'replace', 'split', 'merge'} and len(survivors) != 1:
            raise ValueError('Each retained group must explicitly name one surviving old identity')
        if action in {'retire', 'retain-legacy', 'new'} and survivors:
            raise ValueError('New/retired groups cannot reuse an old identity')
        for lid, gid in survivors.items():
            if lid not in news or gid not in olds or atoms[lid]['kind'] != old[gid]['kind']:
                raise ValueError('Surviving identity must belong to its group and retain mathematical kind')
            bindings[lid] = {'id': gid}
        for lid in news:
            actions[lid] = action
            if lid in id_destinations:
                name = id_destinations[lid]
                dest = local(vault, name)
                if not dest.is_relative_to(local(vault, baseline['output'])) or dest.suffix != '.md':
                    raise ValueError('Identity destination escapes Mathmap or is not Markdown')
                bindings.setdefault(lid, {})['destination'] = name
    if Counter(old_seen) != Counter({x: 1 for x in old}) or Counter(new_seen) != Counter({x: 1 for x in atoms}):
        raise ValueError('Migration groups must cover every old identity and every new local identity exactly once')
    if set(id_destinations) - set(atoms):
        raise ValueError('Unknown identity destination mapping')
    for lid, existing_binding in existing_bindings.items():
        if lid in bindings or actions.get(lid) != 'new':
            raise ValueError('Existing external concept binding must be a newly linked local identity')
        bindings[lid] = existing_binding
    # Identity mapping is explicit; same-title or fuzzy similarity never reuses IDs.
    registry = _load(local(vault, baseline['registry_path']))
    preserved = {}
    preserved_frontmatter = {}
    organizer_envelopes = {}
    legacy_preservations = {}
    for entry in review.get('legacy_preservations', []):
        gid = entry.get('id')
        if (gid not in old or entry.get('path') != old[gid]['destination'] or not entry.get('reason')
                or entry.get('sha256') != digest(local(vault, entry['path']))
                or entry['path'] not in review.get('preserve_paths', [])):
            raise ValueError('Legacy preservation needs an exact existing identity/path/hash and reason')
        if gid in legacy_preservations:
            raise ValueError('Duplicate legacy preservation')
        legacy_preservations[gid] = dict(entry)
    retained_group_ids = {gid for group in review.get('groups', []) if group.get('action') == 'retain-legacy' for gid in group['old_ids']}
    if retained_group_ids != set(legacy_preservations):
        raise ValueError('Retain-legacy groups and explicit preservation records must agree')
    for lid, binding in bindings.items():
        gid = binding.get('id')
        if not gid:
            continue
        if lid in existing_bindings:
            existing_data = current_local_data[lid]
            preserved_frontmatter[binding['destination']] = existing_data['frontmatter']
            continue
        old_path = old[gid]['destination']
        file = local(vault, old_path)
        if not file.is_file():
            raise ValueError('Surviving old identity file is missing: ' + old_path)
        current = digest(file)
        keeping = actions[lid] == 'keep'
        if registry['files'].get(old_path) != current and not keeping and old_path not in current_versions:
            raise ValueError('Surviving old identity has unreviewed manual/registry drift: ' + old_path)
        # Shared identities require a separate cross-source contribution migration.
        # Replacing them would erase source variants, so this proposal blocks it.
        if set(registry.get('owners', {}).get(old_path, [])) - {baseline['source_id']} and not keeping and old_path not in current_versions:
            raise ValueError('Shared identity requires a cross-source contribution review: ' + old_path)
        if keeping:
            dest = binding.get('destination') or f"{baseline['output']}/{atoms[lid]['path']}"
            if dest != old_path:
                raise ValueError('Keep must explicitly retain the old destination')
            binding['preserve_existing'] = True
            # Exact bytes, including multiline teacher YAML and registered or
            # manual metadata, are retained. The importer separately verifies
            # the new source body against this existing note's complete body.
            continue
        old_front = _split_frontmatter(file.read_text(encoding='utf-8-sig'))[0]
        if old_front is None:
            raise ValueError('Surviving old note has no supported YAML frontmatter: ' + old_path)
        # The existing dependency-free parser supports JSON-valued single-line
        # YAML only. Reject complex/multiline YAML and comments rather than
        # silently dropping teacher metadata. A later dedicated YAML migration
        # can provide a lossless representation and regression coverage.
        props = _properties(old_front, old_path)
        dest = binding.get('destination') or f"{baseline['output']}/{atoms[lid]['path']}"
        preserved[dest] = props
        preserved_frontmatter[dest] = old_front
    # Preserve supported custom organizer properties too; body replacement has
    # a separate, stricter preservation check after mechanical link rewriting.
    organizers = [*report.get('lessons', []), *report.get('exercise_pages', []), report['organization_page']]
    for organizer in organizers:
        name = f"{baseline['output']}/{organizer['path']}"
        file = local(vault, name)
        if file.is_file():
            front = _split_frontmatter(file.read_text(encoding='utf-8-sig'))[0]
            preserved[name] = _properties(front, name)
            preserved_frontmatter[name] = front
            envelope = _organizer_envelope(vault, baseline, review, name)
            if envelope is not None:
                for part in ['prefix', 'suffix']:
                    envelope[part] = rebase_protected_fragment(envelope[part], name, name, review.get('redirects', {}))
                organizer_envelopes[name] = envelope
    ex_path = local(vault, f"{baseline['output']}/.mathmap-linker/exercise-number-ledger.json")
    ex_assignments = _load(ex_path).get('assignments', {}) if ex_path.is_file() else {}
    by_id = {item['id']: item for item in ex_assignments.values()}
    for lid, binding in bindings.items():
        kind, gid = atoms[lid]['kind'], binding.get('id')
        if kind not in {'question', 'answer'} or gid is None:
            continue
        item = by_id.get(gid)
        if not item or item.get('status') != 'active' or item.get('kind') != kind or item.get('subject_code') != report['book'].get('subject_code', '070'):
            raise ValueError('Surviving Q/A identity has no active compatible ledger assignment: ' + str(gid))
        if kind == 'answer':
            qlid = atoms[lid]['question_local_id']
            qgid = bindings.get(qlid, {}).get('id')
            # Legacy unbound A IDs need a separately reviewed numbering
            # migration. Never silently rebind an answer to another question.
            if not qgid or item.get('question_id') != qgid or not re.fullmatch('A' + re.escape(qgid[1:]) + r'-\d{2}', gid):
                raise ValueError('Surviving answer is not bound to its reviewed surviving question')
    metadata_baselines = {}
    for identity in old.values():
        if identity['kind'] != 'knowledge':
            continue
        for container in ['concept-ownership', 'article-reviews']:
            path = f"{baseline['output']}/.mathmap-linker/{container}/{identity['id']}.json"
            if baseline['expected'].get(path) is not None:
                if _load(local(vault, path)).get('knowledge_id') != identity['id']:
                    raise ValueError('Existing derivative metadata identity mismatch: ' + path)
                metadata_baselines[path] = baseline['expected'][path]
    system = report['book']['system_name']
    unit_paths = {item['destination'] for item in old.values()}
    historical_files = {}
    for path in baseline['owned']:
        in_source_view = any(path.startswith(f"{baseline['output']}/{prefix}/{system}/") for prefix in ['知识串联', '题型/按章节分类']) or path == f"{baseline['output']}/组织层/{system}.md"
        if path.endswith('.md') and (path in unit_paths or in_source_view) and baseline['expected'].get(path) is not None:
            historical_files[path] = {'path': f"{baseline['output']}/.mathmap-linker/source-history/{baseline['source_id']}/{baseline['old_inventory_sha256']}/current-files/{path}", 'sha256': baseline['expected'][path]}
    return {'version': 1, 'baseline_sha256': baseline['artifact_sha256'], 'review_sha256': sha(packed(review)),
            'report_sha256': baseline['report_sha256'], 'old_inventory_sha256': baseline['old_inventory_sha256'],
            'identity_bindings': bindings, 'preserved_properties': preserved,
            'preserved_frontmatter': preserved_frontmatter, 'organizer_envelopes': organizer_envelopes,
            'legacy_preservations': legacy_preservations, 'historical_files': historical_files, 'metadata_baselines': metadata_baselines,
            'reviewed_current_versions': current_versions, 'current_local_data': current_local_data,
            'reviewed_redirects': review.get('redirects', {}),
            'history': {'source_record': f"{baseline['output']}/.mathmap-linker/source-history/{baseline['source_id']}/{baseline['old_inventory_sha256']}.json",
                        'source_archive': f"{baseline['output']}/.mathmap-linker/source-history/{baseline['source_id']}/{baseline['old_inventory_sha256']}.zip"}}


def validate_context(vault, chunk_root, output, context):
    baseline, review = context['baseline'], context['review']
    if str(Path(chunk_root).resolve()) != baseline['chunk_root'] or output != baseline['output']:
        raise ValueError('Migration context is bound to another package or output')
    return _review_data(Path(vault).resolve(), baseline, review)


def _rewrite(text, owner, redirects, vault, basename_targets=None):
    """Exact resolved Markdown/Wiki/HTML targets only; protects math/code."""
    from integrate_sources import MD_RE, WIKI_RE, HTML_RE, REFERENCE_RE, _markdown_destination, _prose_parts

    def mapped(raw, wiki=False):
        decoded = unquote(raw.strip().strip('<>'))
        if not decoded or decoded.startswith('#') or urlsplit(decoded).scheme:
            return None
        name, sep, anchor = decoded.partition('#')
        candidates = []
        try:
            candidates.append((local(vault, str(Path(owner).parent / name))).relative_to(vault).as_posix())
        except ValueError:
            pass
        if wiki:
            candidates.insert(0, name if name.endswith('.md') else name + '.md')
            # Resolve basename wikilinks only when globally unambiguous.
            if '/' not in name:
                filename = Path(name).name if name.endswith('.md') else name + '.md'
                matches = basename_targets.get(filename, []) if basename_targets is not None else [p.relative_to(vault).as_posix() for p in vault.rglob(filename)]
                if len(matches) == 1:
                    candidates.insert(0, matches[0])
                elif any(p in redirects for p in matches):
                    raise ValueError('Ambiguous old basename wikilink: ' + raw)
        for candidate in candidates:
            if candidate in redirects:
                target = redirects[candidate]
                out = target if wiki else quote(os.path.relpath(target, str(Path(owner).parent)), safe='/.-_')
                return out + (('#' + anchor) if sep else '')
        return None

    def md(match):
        raw, title = _markdown_destination(match.group(2))
        target = mapped(raw)
        return match.group(1) + target + title + match.group(3) if target else match.group(0)

    def wiki(match):
        raw, sep, alias = match.group(2).partition('|')
        target = mapped(raw, True)
        return f"{match.group(1)}[[{target}{'|' + alias if sep else ''}]]" if target else match.group(0)

    def ref(match):
        target = mapped(match.group(2))
        return match.group(1) + target + match.group(3) if target else match.group(0)

    result = []
    for protected, part in _prose_parts(text):
        result.append(part if protected else WIKI_RE.sub(wiki, HTML_RE.sub(ref, REFERENCE_RE.sub(ref, MD_RE.sub(md, part)))))
    return ''.join(result)


def plan(vault, baseline, review):
    from import_book_chunks import BookChunksImport
    vault = Path(vault).resolve()
    data = _review_data(vault, baseline, review)
    importer = BookChunksImport(vault, Path(baseline['chunk_root']), output=baseline['output'],
                              migration_context={'baseline': baseline, 'review': review})
    if importer.errors or importer.conflicts:
        raise ValueError('Reviewed migration import conflicts: ' + json.dumps(importer.report(), ensure_ascii=False))
    outputs = dict(importer.outputs)
    if len({unit['destination'] for unit in importer.units.values()}) != len(importer.units):
        raise ValueError('Distinct migrated identities cannot share an output file')
    registry = importer.state
    old_registry = _load(local(vault, baseline['registry_path']))
    old_record = local(vault, baseline['source_path']).read_bytes()
    outputs[data['history']['source_record']] = old_record
    for path, current_review in data['reviewed_current_versions'].items():
        outputs[current_review['file_history_path']] = local(vault, path).read_bytes()
    for path, historical in data['historical_files'].items():
        outputs[historical['path']] = local(vault, path).read_bytes()
    for path in data['metadata_baselines']:
        history_path = f"{baseline['output']}/.mathmap-linker/source-history/{baseline['source_id']}/{baseline['old_inventory_sha256']}/current-metadata/{path}"
        outputs[history_path] = local(vault, path).read_bytes()
    old_archive = local(vault, f"{baseline['output']}/.mathmap-linker/source-archives/{baseline['source_id']}.zip")
    if old_archive.is_file():
        outputs[data['history']['source_archive']] = old_archive.read_bytes()
    preserve_paths = set(review.get('preserve_paths', []))
    retirements = {r['path']: r for r in review.get('retirements', [])}
    if len(retirements) != len(review.get('retirements', [])):
        raise ValueError('Duplicate retirement path')
    redirects = review.get('redirects', {})
    basename_targets = {}
    for name in baseline['expected']:
        if name.endswith('.md') and baseline['expected'][name] is not None:
            basename_targets.setdefault(Path(name).name, []).append(name)
    deletes = []
    external_rewrites = set()
    target = local(vault, baseline['output'])
    for path, entry in retirements.items():
        absolute = local(vault, path)
        if (not absolute.is_relative_to(target) or path not in baseline['owned'] or path in outputs
                or set(baseline['owned'][path]) != {baseline['source_id']}):
            raise ValueError('Only explicitly reviewed source-exclusive obsolete files may retire: ' + path)
        current = digest(absolute)
        if current is None or entry.get('sha256') != current or (old_registry['files'].get(path) != current and path not in data['reviewed_current_versions']) or not entry.get('reason'):
            raise ValueError('Retirement has missing/stale hash, manual drift, or reason: ' + path)
        if entry.get('redirect_to') != redirects.get(path):
            raise ValueError('Retirement and redirect target disagree: ' + path)
        if absolute.suffix == '.canvas':
            raise ValueError('Canvas retirement belongs to Curator')
        deletes.append(path)
    for old in baseline['old_units'].values():
        name = old['destination']
        if name not in outputs and name not in retirements and old['id'] not in data['legacy_preservations']:
            raise ValueError('Every superseded old unit path must be preserved by an output or explicitly retired: ' + name)
    # Old managed navigation cannot silently survive as an obsolete second tree.
    for path in baseline['owned']:
        if (path.endswith('.md') and baseline['expected'].get(path) is not None
                and path not in outputs and path not in retirements and path not in preserve_paths):
            raise ValueError('Old managed Markdown needs explicit preserve/retire decision: ' + path)
    if preserve_paths - set(baseline['owned']):
        raise ValueError('Preserve decisions contain paths outside the published source')
    for old, new in redirects.items():
        if old not in retirements or not isinstance(new, str) or new == old or new in redirects:
            raise ValueError('Redirect requires reviewed retirement and a final noncyclic target')
        new_path = local(vault, new)
        if not new_path.is_relative_to(target) or (new not in outputs and not new_path.is_file()):
            raise ValueError('Redirect target is missing or outside Mathmap')
    organizer_paths = {f"{baseline['output']}/{entry['path']}" for entry in
                       [*importer.chunk_report.get('lessons', []), *importer.chunk_report.get('exercise_pages', []), importer.chunk_report['organization_page']]}
    from import_book_chunks import _split_frontmatter
    from chunk_verbatim_guard import verify_verbatim_body
    for path in organizer_paths:
        absolute = local(vault, path)
        if not absolute.is_file() or path not in outputs:
            continue
        old_body = _split_frontmatter(absolute.read_text(encoding='utf-8-sig'))[1].strip()
        new_body = _split_frontmatter(outputs[path].decode())[1].strip()
        # Without a format-aware bounded-block merge, reject any non-link
        # organizer-body change instead of discarding registered annotations.
        if path in data['organizer_envelopes']:
            envelope = data['organizer_envelopes'][path]
            if not new_body.startswith(envelope['prefix'].strip()) or not new_body.endswith(envelope['suffix'].strip()):
                raise ValueError('Organizer protected envelope changed: ' + path)
            continue
        if not verify_verbatim_body(_rewrite(old_body, path, redirects, vault, basename_targets), new_body)[0]:
            raise ValueError('Organizer replacement needs an annotation-preserving bounded merge: ' + path)
    for path in sorted(baseline['expected']):
        if path in deletes or baseline['expected'][path] is None:
            continue
        absolute = local(vault, path)
        if absolute.suffix == '.canvas':
            canvas = _load(absolute)
            if any(str(node.get('file', '')).partition('#')[0] in deletes for node in canvas.get('nodes', [])):
                raise ValueError('Canvas still references a retired target; Curator must resolve or retain the old path: ' + path)
            continue
        if absolute.suffix != '.md':
            continue
        raw = outputs.get(path, absolute.read_bytes())
        rewritten = _rewrite(raw.decode('utf-8-sig'), path, redirects, vault, basename_targets).encode()
        if rewritten != raw:
            if not absolute.is_relative_to(target):
                raise ValueError('A retired target has an external-vault reference; retain the old destination or govern that scope first: ' + path)
            # The review authorizes only mechanical target changes, not prose.
            from chunk_verbatim_guard import verify_verbatim_body
            if not verify_verbatim_body(raw.decode('utf-8-sig'), rewritten.decode())[0]:
                raise ValueError('Reference redirect would mutate non-link content: ' + path)
            outputs[path] = rewritten
            if path not in importer.outputs:
                external_rewrites.add(path)
    # Retirement without a redirect is permitted only if no exact reference remains.
    no_redirect = {p for p in deletes if p not in redirects}
    for path in sorted(baseline['expected']):
        if path in deletes or not path.endswith('.md') or baseline['expected'][path] is None:
            continue
        raw = outputs.get(path, local(vault, path).read_bytes()).decode('utf-8-sig')
        sentinel = {p: f"{baseline['output']}/.migration-reference-check.md" for p in no_redirect}
        if _rewrite(raw, path, sentinel, vault, basename_targets) != raw:
            raise ValueError('Retired file still has a Markdown reference and no redirect: ' + path)
    # Reject manual/registry drift for every overwritten registered output. New
    # destinations are frozen now, and checked once more before any write.
    expected = dict(baseline['expected'])
    for path, raw in outputs.items():
        if path.endswith('.canvas'):
            raise ValueError('Migration may not generate or mutate Canvas')
        absolute = local(vault, path)
        current = digest(absolute)
        expected.setdefault(path, current)
        if current is not None and current != sha(raw) and path in old_registry['files'] and old_registry['files'][path] != current and path not in external_rewrites and path not in data['reviewed_current_versions'] and path not in data['metadata_baselines']:
            raise ValueError('Migration would overwrite manual/registry drift: ' + path)
        if current is not None and current != sha(raw) and path not in old_registry['files'] and path != baseline['registry_path'] and path not in external_rewrites and path not in data['reviewed_current_versions'] and path not in data['metadata_baselines']:
            raise ValueError('Migration would overwrite an unmanaged existing file: ' + path)
    for path in deletes:
        registry['files'].pop(path, None); registry['owners'].pop(path, None)
    # The persisted source record is authoritative for downstream catalogs.
    # Bind hashes after all reviewed mechanical redirects, including annotations.
    active_lessons = [{**entry, 'sha256': sha(outputs[entry['path']])}
                      for entry in importer._active_lesson_manifest()]
    exposition_views = [{**entry, 'sha256': sha(outputs[entry['path']])}
                        for entry in importer._exposition_manifest()]
    source_record = json.loads(outputs[baseline['source_path']])
    source_record['active_lessons'] = active_lessons
    source_record['exposition_views'] = exposition_views
    outputs[baseline['source_path']] = packed(source_record)
    retained = {binding.get('id') for binding in data['identity_bindings'].values()} | set(data['legacy_preservations'])
    for kind, ledger_rel in [('knowledge', 'knowledge-number-ledger.json'), ('question', 'exercise-number-ledger.json')]:
        path = f"{baseline['output']}/.mathmap-linker/{ledger_rel}"
        raw = outputs.get(path)
        if raw is None:
            continue
        ledger = json.loads(raw)
        for old_id, old in baseline['old_units'].items():
            if old_id in retained:
                continue
            if kind == 'knowledge' and old['kind'] == 'knowledge' and old_id in ledger['assignments']:
                ledger['assignments'][old_id]['status'] = 'retired'
            if kind == 'question' and old['kind'] in {'question', 'answer'}:
                for item in ledger['assignments'].values():
                    if item.get('id') == old_id:
                        item['status'] = 'retired'
        outputs[path] = packed(ledger)
    for path, raw in outputs.items():
        if path in external_rewrites:
            if path in registry['files']:
                registry['files'][path] = sha(raw)
            continue
        registry['files'][path] = sha(raw)
        registry['owners'][path] = sorted(set(registry['owners'].get(path, [])) | {baseline['source_id']})
    outputs[baseline['registry_path']] = packed(registry)
    expected[baseline['registry_path']] = baseline['expected'][baseline['registry_path']]
    changed = {p: raw for p, raw in outputs.items() if sha(raw) != expected.get(p)}
    return seal({'version': 1, 'kind': PLAN, 'source_id': baseline['source_id'], 'output': baseline['output'],
                 'baseline': baseline, 'review': review, 'expected': expected,
                 'writes': [{'path': p, 'sha256': sha(raw), 'content_base64': base64.b64encode(raw).decode()} for p, raw in sorted(changed.items())],
                 'deletes': [{'path': p, 'sha256': expected[p]} for p in sorted(deletes)],
                 'summary': {'create': sum(expected.get(p) is None for p in changed),
                             'update': sum(expected.get(p) is not None for p in changed), 'retire': len(deletes)},
                 'canvas_mutations': 0, 'history': data['history'], 'system_name': importer.system,
                 'active_lessons': active_lessons,
                 'exposition_views': exposition_views})


def _restore(path, data):
    """Independent rollback writer, deliberately not the injectable apply writer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.migration-rollback-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def apply(vault, migration_plan, backup):
    vault, backup = Path(vault).resolve(), Path(backup).resolve()
    verify(migration_plan, PLAN)
    if plan(vault, migration_plan['baseline'], migration_plan['review']) != migration_plan:
        raise ValueError('Migration plan does not match its bound baseline and review')
    target = local(vault, migration_plan['output'])
    affected = [e['path'] for e in migration_plan['writes']] + [e['path'] for e in migration_plan['deletes']]
    if backup.exists() or any(backup == local(vault, name) or backup.is_relative_to(local(vault, name)) for name in affected):
        raise ValueError('Backup must be new and independent of migration outputs')
    for name, expected in migration_plan['expected'].items():
        if digest(local(vault, name)) != expected:
            raise ValueError('Migration target changed after planning: ' + name)
    for name in affected:
        if not local(vault, name).is_relative_to(target):
            raise ValueError('Migration write/delete escapes Mathmap')
    originals = {name: local(vault, name).read_bytes() if local(vault, name).is_file() else None for name in affected}
    backup.mkdir(parents=True)
    (backup / 'plan.json').write_bytes(packed(migration_plan))
    for name, raw in originals.items():
        if raw is not None:
            path = backup / 'files' / name
            path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw)
    written = []
    try:
        for entry in migration_plan['writes']:
            name = entry['path']; raw = base64.b64decode(entry['content_base64'], validate=True)
            if sha(raw) != entry['sha256']:
                raise ValueError('Migration write content hash mismatch')
            written.append(name)
            _atomic_write_bytes(local(vault, name), raw)
        for entry in migration_plan['deletes']:
            written.append(entry['path']); local(vault, entry['path']).unlink()
    except BaseException:
        for name in reversed(written):
            path = local(vault, name)
            if originals[name] is None:
                path.unlink(missing_ok=True)
            else:
                _restore(path, originals[name])
        raise
    result = {'source_id': migration_plan['source_id'], 'applied': True, 'backup': str(backup),
              'summary': migration_plan['summary'], 'body_immutability_policy': 'preserve-chunks-verbatim/v1',
              'canvas_generated': False, 'errors': [], 'conflicts': [],
              'system_name': migration_plan.get('system_name'),
              'active_lessons': migration_plan.get('active_lessons', []),
              'exposition_views': migration_plan.get('exposition_views', [])}
    (backup / 'result.json').write_bytes(packed(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('prepare')
    command.add_argument('vault', type=Path); command.add_argument('source_id'); command.add_argument('chunk_root', type=Path)
    command.add_argument('--output', default='Mathmap'); command.add_argument('--out', type=Path, required=True)
    command = commands.add_parser('plan')
    command.add_argument('vault', type=Path); command.add_argument('baseline', type=Path); command.add_argument('review', type=Path)
    command.add_argument('--out', type=Path, required=True)
    command = commands.add_parser('apply')
    command.add_argument('vault', type=Path); command.add_argument('plan', type=Path); command.add_argument('--backup', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'prepare': result = prepare(args.vault, args.source_id, args.chunk_root, args.output)
    elif args.command == 'plan': result = plan(args.vault, _load(args.baseline), _load(args.review))
    else: result = apply(args.vault, _load(args.plan), args.backup)
    if hasattr(args, 'out'):
        args.out.parent.mkdir(parents=True, exist_ok=True); args.out.write_bytes(packed(result))
    print(json.dumps(result if args.command == 'apply' else {'kind': result['kind'], 'artifact_sha256': result['artifact_sha256'], 'summary': result.get('summary')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
