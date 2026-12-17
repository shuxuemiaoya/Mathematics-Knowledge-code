"""Readable Canvas paths and source-backed lesson properties (no atom recutting)."""
from __future__ import annotations

import json
import posixpath
import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


def content_name(title):
    title = str(title).strip()
    title = re.sub(r"^(?:canvas-)", "", title)
    title = re.sub(r"--?[0-9a-f]{6,20}$", "", title)
    title = re.sub(r"^(?:(?:第[一二三四五六七八九十百零〇两\d]+[章节单元篇部]+|[\d]+(?:[.．-]\d+)*[.．、]?|[（(][一二三四五六七八九十\d]+[）)]|[一二三四五六七八九十]+[、．.])\s*[-_：:]?\s*)+", "", title)
    # Mathematical quantities remain meaningful, expressed without Arabic digits.
    def number(match):
        digits = '零一二三四五六七八九'
        value = int(match[0])
        if value < 10:
            return digits[value]
        if value < 100:
            tens, units = divmod(value, 10)
            return (digits[tens] if tens > 1 else '') + '十' + (digits[units] if units else '')
        return ''.join(digits[int(c)] for c in match[0])
    title = re.sub(r'\d+', number, title)
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '-', title).strip('. -_')
    if not title:
        raise ValueError('Canvas needs a meaningful content title')
    if len(('canvas-' + title + '.canvas').encode()) > 240:
        raise ValueError('Canvas title is too long; review a meaningful shorter title: ' + title)
    return title


def allocate_paths(entries):
    """Resolve repeated titles by real parent names, never serials or hashes.

    entries: key -> (directory, title, nearest-parent-first titles).
    """
    paths = {k: f'{base}/canvas-{content_name(title)}.canvas' for k, (base, title, _) in entries.items()}
    for depth in range(1, max((len(e[2]) for e in entries.values()), default=0) + 2):
        duplicates = {p for p, n in Counter(p.casefold() for p in paths.values()).items() if n > 1}
        if not duplicates:
            return paths
        for k, (base, title, parents) in entries.items():
            if paths[k].casefold() not in duplicates:
                continue
            if depth > len(parents):
                raise ValueError('Canvas content-name collision requires review: ' + paths[k])
            folder = '/'.join(content_name(p) for p in reversed(parents[:depth]))
            paths[k] = f'{base}/{folder}/canvas-{content_name(title)}.canvas'
    raise ValueError('Unresolved Canvas name collision')


def projection_paths(record, graph, prefix, titles):
    from atom_contract import canvas_level_name
    nodes = {n['key']: n for n in graph['nodes'] if n['layer'] == 'organizer'}
    units = [u for u in record['units'].values() if u['kind'] in {'knowledge', 'concept_formula'}]
    members = defaultdict(set)
    for u in units:
        for key in u['owners']:
            seen = set()
            while key:
                if key in seen or key not in nodes:
                    raise ValueError('Invalid Canvas source hierarchy')
                seen.add(key)
                members[key].add(u['id'])
                key = nodes[key].get('parent_key')
    entries = {}
    system = record['review']['system_name']
    for key, node in nodes.items():
        if not members[key]:
            continue
        parents, cursor = [], node.get('parent_key')
        while cursor:
            parents.append(nodes[cursor]['title'])
            cursor = nodes[cursor].get('parent_key')
        level = len(parents) + 1
        label = system if level == 1 else node['title']
        knowledge = [u for u in units if u['kind'] == 'knowledge' and key in u['owners']]
        child_maps = [c for c in node.get('children', []) if c in nodes and members[c]]
        if level > 1 and len(knowledge) == 1 and not child_maps:
            label = titles.get(knowledge[0]['id'], knowledge[0]['title'])
        try:
            content_name(label)
        except ValueError:
            if len(child_maps) != 1:
                raise
            label = nodes[child_maps[0]]['title']
        base = f'{prefix}/canvas/{canvas_level_name(level)}'
        if level > 1:
            # Keep the established source directory; only Canvas basenames change.
            base += '/' + re.sub(r'[\\/:*?"<>|\x00-\x1f]', '-', system).strip('. ')
        entries[key] = (base, label, parents)
    return allocate_paths(entries)


def existing_canvas_scopes(vault, record, graph, scopes, read, source_info=None, output='Mathmap'):
    """Read existing authored maps without adopting their ownership or layout."""
    nodes = {n['key'] for n in graph['nodes'] if n['layer'] == 'organizer'}
    extra, available = {}, set(scopes.values()) | set((source_info or {}).get('maps', []))
    sid = record['source_id']
    system = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '-', record['review']['system_name']).strip('. ')
    root = Path(vault) / output / 'canvas'
    for level in root.iterdir() if root.is_dir() else []:
        for path in (level / system).rglob('*.canvas') if level.is_dir() else []:
            name = path.relative_to(vault).as_posix()
            data = json.loads(read(name))
            meta = data.get('mathmap', {})
            key = meta.get('scope_key')
            if meta.get('source_id') != sid or key not in nodes:
                continue
            available.add(name)
            if key not in scopes:
                if key in extra and extra[key] != name:
                    raise ValueError('Ambiguous authored Canvas scope: ' + key)
                extra[key] = name
    return extra, available


def lesson_targets(properties, record, graph, scopes, atlas, extra_scopes=None, current_targets=()):
    """Prefer a lesson's complete knowledge scope over its legacy organizer.

    Scope membership is derived from reviewed knowledge identities and source
    ancestry. A same-named Canvas alone never establishes a lesson match.
    """
    nodes = {n['key']: n for n in graph['nodes'] if n['layer'] == 'organizer'}
    scopes = {**(extra_scopes or {}), **scopes}
    units = {u['id']: u for u in record['units'].values()}
    keys = [properties['source_organizer_key']] if properties.get('source_organizer_key') else []
    if not keys and properties.get('id') in units:
        keys = units[properties['id']]['owners']
    if not keys:
        keys = [k for k, n in nodes.items() if n.get('filename') == properties.get('source_file')]

    def ancestors(key):
        chain = []
        while key:
            if key in chain or key not in nodes:
                raise ValueError('Lesson Canvas ownership is invalid')
            chain.append(key)
            key = nodes[key].get('parent_key')
        return chain

    if properties.get('organizer_role') == 'lesson-unit':
        knowledge_ids = properties.get('knowledge_ids') or ([properties['knowledge_id']] if properties.get('knowledge_id') else [])
        if not isinstance(knowledge_ids, list):
            raise ValueError('Lesson knowledge_ids must be a list')
        known = {uid for uid, u in units.items() if u['kind'] == 'knowledge'}
        required = set(knowledge_ids)
        # Some published teaching compositions retain retired K IDs after a
        # reviewed conversion to examples/concepts. Do not invent membership
        # from those IDs or replace their valid authored/source map with a book.
        if required and required <= known:
            membership = defaultdict(set)
            for uid in required:
                for owner in units[uid]['owners']:
                    for key in ancestors(owner):
                        membership[key].add(uid)
            candidates = [key for key in scopes if required <= membership[key]
                          and any(owner in ancestors(key) for owner in keys)]
            if candidates:
                title = properties.get('title')
                exact = [key for key in candidates if title and content_name(Path(scopes[key]).stem) == content_name(title)]
                candidates = exact or candidates
                # Pick a unique minimal containing scope, not simply the
                # numerically deepest file across unrelated sibling branches.
                minimal = [key for key in candidates if not any(key != other and key in ancestors(other) for other in candidates)]
                if len(minimal) != 1:
                    raise ValueError('Ambiguous lesson Canvas scope; review required: ' + str(properties.get('title', '')))
                return [scopes[minimal[0]]]
        exact_scope = [key for key in keys if key in scopes and properties.get('title')
                       and content_name(Path(scopes[key]).stem) == content_name(properties['title'])]
        if len(exact_scope) == 1:
            return [scopes[exact_scope[0]]]
    if current_targets:
        return list(current_targets)
    targets = []
    for key in keys:
        seen = set()
        while key and key not in scopes:
            if key in seen or key not in nodes:
                raise ValueError('Lesson Canvas ownership is invalid')
            seen.add(key)
            key = nodes[key].get('parent_key')
        if key:
            targets.append(scopes[key])
    return list(dict.fromkeys(targets or ([atlas] if atlas else [])))


def current_canvas_targets(properties, available):
    """Only accept current properties bound to existing maps of this source."""
    values = properties.get('canvas', [])
    if not isinstance(values, list):
        return []
    targets = []
    for value in values:
        match = re.fullmatch(r'\[\[([^\]|#]+)(?:\|[^\]]*)?\]\]', value) if isinstance(value, str) else None
        if not match or match[1] not in available:
            return []
        targets.append(match[1])
    return targets


def set_canvas_property(text, targets):
    """Edit just the YAML field; preserve body and other frontmatter byte for byte."""
    front = re.match(r'\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)', text, re.S)
    if not front:
        raise ValueError('Lesson has no YAML frontmatter')
    newline = '\r\n' if '\r\n' in front[0] else '\n'
    field = 'canvas:' + (newline + newline.join('  - ' + json.dumps('[[' + p + ']]', ensure_ascii=False) for p in targets) if targets else ' []')
    pattern = re.compile(r'^canvas:[^\r\n]*(?:(?:\r?\n)[ \t]+[^\r\n]*)*', re.M)
    block = front[1]
    if len(pattern.findall(block)) > 1:
        raise ValueError('Duplicate canvas properties require review')
    block = pattern.sub(lambda m: field, block) if pattern.search(block) else block + newline + field
    return text[:front.start(1)] + block + text[front.end(1):]


@lru_cache(maxsize=8)
def _aliases(keys):
    aliases = defaultdict(set)
    for old in keys:
        aliases[Path(old).name].add(old)
        aliases[Path(old).stem].add(old)
    return aliases


def rewrite_links(text, owner, redirects, new_owner=None):
    """Rewrite live Markdown, Wiki/YAML and HTML paths; preserve aliases/anchors."""
    if not any(token in text for token in ('[', 'href=', 'src=')):
        return text
    from integrate_sources import WIKI_RE, REFERENCE_RE, HTML_RE, _markdown_destination, PROTECTED_RE
    from organization_presentation import map_links
    new_owner = new_owner or owner
    aliases = _aliases(tuple(redirects))

    def resolve(raw, wiki=False):
        raw = unquote(raw.strip().strip('<>'))
        filename, sep, anchor = raw.partition('#')
        if not filename or urlsplit(raw).scheme:
            return None
        relative = posixpath.normpath(posixpath.join(posixpath.dirname(owner), filename))
        candidates = [filename, relative, 'Mathmap/' + filename]
        if not filename.endswith('.canvas'):
            candidates += [c + '.canvas' for c in candidates]
        old = next((c for c in candidates if c in redirects), None)
        if old is None and wiki and '/' not in filename:
            matches = aliases.get(filename, set())
            if len(matches) == 1:
                old = next(iter(matches))
        if old:
            target = redirects[old]
        elif owner != new_owner and not wiki:
            target = filename if filename.startswith('Mathmap/') else relative
        else:
            return None
        if wiki:
            return (target if filename.endswith('.canvas') else target.removesuffix('.canvas')) + (sep + anchor if sep else '')
        return quote(posixpath.relpath(target, posixpath.dirname(new_owner)), safe='/.-_') + (sep + quote(anchor, safe='') if sep else '')

    def wiki(match):
        raw, sep, alias = match[2].partition('|')
        target = resolve(raw, True)
        return match[1] + '[[' + target + (sep + alias if sep else '') + ']]' if target else match[0]

    def other(match):
        target = resolve(match[2])
        return match[1] + target + match[3] if target else match[0]

    for pattern, replace in ((WIKI_RE, wiki), (REFERENCE_RE, other), (HTML_RE, other)):
        ranges = [(m.start(), m.end()) for m in PROTECTED_RE.finditer(text) if not m[0].startswith(('---\n', '---\r\n'))]
        text = pattern.sub(lambda m: m[0] if any(a <= m.start() < b for a, b in ranges) else replace(m), text)

    def md(match):
        raw, title = _markdown_destination(match[2])
        target = resolve(raw)
        return match[1] + target + title + match[3] if target else match[0]
    return map_links(text, md)


def rewrite_canvas(value, owner, redirects, new_owner=None):
    if isinstance(value, list):
        return [rewrite_canvas(x, owner, redirects, new_owner) for x in value]
    if isinstance(value, dict):
        return {k: rewrite_canvas(v, owner, redirects, new_owner) for k, v in value.items()}
    if isinstance(value, str):
        return redirects[value] if value in redirects else rewrite_links(value, owner, redirects, new_owner)
    return value
