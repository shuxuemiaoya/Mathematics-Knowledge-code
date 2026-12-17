"""Complete book structure, with links to substantive reading units only."""
from __future__ import annotations

import json
import copy
import posixpath
import re
from collections import Counter, defaultdict
from urllib.parse import quote, unquote, urlsplit

from import_book_graph import body, frontmatter, component
from integrate_sources import HTML_RE, REFERENCE_RE, WIKI_RE, PROTECTED_RE, _markdown_destination
from organization_presentation import (props, map_links, target_path, SECTIONS, OTHER_VIEWS)


BEGIN = '<!-- BEGIN mathmap-organization-navigation -->'
END = '<!-- END mathmap-organization-navigation -->'


def navigation_body(text):
    result = body(text)
    for match in reversed(list(SECTIONS.finditer(result))):
        if match[1].strip() in OTHER_VIEWS:
            result = result[:match.start()] + result[match.end():]
    result = re.sub(r'(?m)^上级[：:].*(?:\n|$)', '', result)
    return re.sub(r'\A# [^\n]*(?:\n|$)', '', result).strip()


def navigation_only(text):
    content = navigation_body(text)
    remaining = map_links(content, lambda m: '')
    return not re.sub(r'(?m)^[-* \t]*$', '', remaining).strip()


def link(owner, destination, label, anchor=None):
    relative = posixpath.relpath(destination, posixpath.dirname(owner))
    suffix = '#' + quote(anchor, safe='') if anchor else ''
    label = str(label).replace('[', r'\[').replace(']', r'\]').replace('\n', ' ')
    return '[' + label + '](' + quote(relative, safe='/.-_') + suffix + ')'


def rewrite(text, owner, redirects, used=None):
    """Rewrite active Markdown/Wiki/YAML/HTML references, preserving code/math."""
    def resolve(raw, wiki=False):
        raw = unquote(raw.strip().strip('<>'))
        if not raw or raw.startswith('#') or urlsplit(raw).scheme:
            return None
        filename = raw.partition('#')[0]
        candidates = [target_path(owner, filename), filename]
        if filename.startswith('知识串联/'):
            candidates.append('Mathmap/' + filename)
        for candidate in candidates:
            for name in (candidate, candidate + '.md' if candidate else None):
                if name in redirects:
                    if used is not None:
                        used.add(name)
                    entry = redirects[name]
                    if wiki:
                        target = entry['destination'] if filename.endswith('.md') else entry['destination'].removesuffix('.md')
                        return target + '#' + entry['anchor']
                    relative = posixpath.relpath(entry['destination'], posixpath.dirname(owner))
                    return quote(relative, safe='/.-_') + '#' + quote(entry['anchor'], safe='')
        return None

    def md(match):
        raw, title = _markdown_destination(match[2])
        target = resolve(raw)
        return match[1] + target + title + match[3] if target else match[0]

    def wiki(match):
        raw, sep, alias = match[2].partition('|')
        target = resolve(raw, True)
        return match[1] + '[[' + target + (sep + alias if sep else '') + ']]' if target else match[0]

    def other(match):
        target = resolve(match[2])
        return match[1] + target + match[3] if target else match[0]

    # Frontmatter Wiki references are live properties. Other protected ranges
    # remain literal; an unclosed dollar in an old link label cannot mask links
    # on subsequent lines.
    def protected_ranges(value):
        return [(m.start(), m.end()) for m in PROTECTED_RE.finditer(value)
                if not m[0].startswith('---\n')
                and not (m[0].startswith('$') and not m[0].startswith('$$') and '\n' in m[0])]

    for pattern, replace in ((WIKI_RE, wiki), (REFERENCE_RE, other), (HTML_RE, other)):
        ranges = protected_ranges(text)
        text = pattern.sub(lambda m: m[0] if any(a <= m.start() < b for a, b in ranges) else replace(m), text)
    # map_links protects YAML, which contains Wiki links handled above.
    return map_links(text, md)


def build(record, graph, notes, output='Mathmap'):
    """Use the full archived tree and current published leaf destinations."""
    sid = record['source_id']
    source_nodes = {n['key']: n for n in graph['nodes']}
    organizations = {k: n for k, n in source_nodes.items() if n['layer'] == 'organizer'}
    roots = [k for k, n in organizations.items() if n.get('parent_key') is None]
    if len(roots) != 1:
        raise ValueError('Book structure requires exactly one source root')
    root = roots[0]
    system = component(record['review']['system_name'])
    destination = f'{output}/组织层/{system}.md'
    headings, seen = {}, set()
    counts = Counter(n['title'] for n in organizations.values())
    for key, node in organizations.items():
        heading = '全书入口' if key == root else node['title']
        if key != root and counts[heading] > 1:
            parents, cursor = [], node.get('parent_key')
            while cursor and cursor != root:
                parents.append(organizations[cursor]['title'])
                cursor = organizations[cursor].get('parent_key')
            heading = ' · '.join(list(reversed(parents)) + [heading])
        if heading in seen:
            raise ValueError('Book heading collision requires a semantic label review: ' + heading)
        headings[key] = heading
        seen.add(heading)
    previous = record.get('book_organization', {}).get('structure')
    data = {'version': 1, 'destination': destination, 'source_id': sid,
            'label': record['source'], 'root': root, 'nodes': {}, 'indexes': [], 'redirects': {}}
    for key, node in organizations.items():
        data['nodes'][key] = {'title': node['title'], 'heading': headings[key],
            'children': [k for k in node['children'] if source_nodes[k]['layer'] == 'organizer'], 'members': []}
    derived = {i['filename']: i for i in graph.get('derived_indexes', [])}
    note_props = {p: props(text) for p, text in notes.items()}
    if previous:
        if set(previous['nodes']) != set(data['nodes']):
            raise ValueError('Frozen book structure changed; source review is required')
        data['redirects'] = copy.deepcopy(previous['redirects'])
        by_id = defaultdict(list)
        for name, values in note_props.items():
            if values.get('id'):
                by_id[values['id']].append(name)

        def current_item(item):
            item = copy.deepcopy(item)
            if item['destination'] not in notes:
                matches = by_id.get(item.get('id'), [])
                if len(matches) != 1:
                    raise ValueError('Book member was removed without a reviewed replacement: ' + item['destination'])
                item['destination'] = matches[0]
                item['label'] = note_props[matches[0]].get('title', item['label'])
            return item

        for key in data['nodes']:
            for item in previous['nodes'][key]['members']:
                data['nodes'][key]['members'].append(current_item(item))
        data['indexes'] = copy.deepcopy(previous['indexes'])
        for index in data['indexes']:
            index['members'] = [current_item(item) for item in index['members']]
    candidates, auxiliary = {}, {}
    for name, values in note_props.items():
        if values.get('source_id') != sid or not name.startswith(output + '/知识串联/'):
            continue
        key = values.get('source_organizer_key')
        is_view = (values.get('node_type') == 'organizer' and values.get('view') in {'knowledge', 'problem'}
                   and values.get('organizer_role') != 'lesson-unit' and key in organizations)
        is_index = values.get('source_file') in derived and values.get('node_type') == 'organizer'
        if (is_view or is_index) and navigation_only(notes[name]):
            if is_view:
                candidates[name] = key
                anchor = headings[key]
            else:
                auxiliary[name] = derived[values['source_file']]
                anchor = '索引 · ' + auxiliary[name]['title']
            data['redirects'][name] = {'destination': destination, 'anchor': anchor}
    referenced = {item['destination'] for n in data['nodes'].values() for item in n['members']}

    def add(key, target, label):
        if target in data['redirects']:
            return
        values = note_props.get(target, {})
        label = label or values.get('title') or posixpath.basename(target).removesuffix('.md')
        items = data['nodes'][key]['members']
        if target not in {item['destination'] for item in items}:
            items.append({'destination': target, 'label': label, 'id': values.get('id')})
        referenced.add(target)

    # The current knowledge view already points to reviewed lesson units. Its
    # order is retained; the parallel problem view contributes any missing items.
    for name in sorted(candidates, key=lambda p: (note_props[p].get('view') == 'problem', p)):
        key = candidates[name]
        found = []

        def take(match):
            raw, _ = _markdown_destination(match[2])
            target = target_path(name, raw)
            if target not in notes:
                raise ValueError('Unresolved member in source navigation: ' + name + ' -> ' + str(raw))
            label = match[1][2:-2] if match[1].startswith('!') else match[1][1:-2]
            found.append((match.start(), target, label.replace(r'\[', '[').replace(r'\]', ']')))
            return match[0]

        map_links(navigation_body(notes[name]), take)
        for _, target, label in sorted(found):
            add(key, target, label)
    # Include current substantive units added after the original source review.
    # Their own source organizer identity supplies the position, not filename
    # heuristics or a new content cut.
    for name, values in sorted(note_props.items()):
        if values.get('source_id') != sid:
            continue
        key = values.get('source_organizer_key')
        if key not in organizations:
            continue
        if values.get('organizer_role') == 'lesson-unit' and name not in referenced:
            add(key, name, values.get('title'))
        elif values.get('organizer_role') in {'source-exercise-page', 'source-question-projection', 'source-formula-summary'}:
            add(key, name, values.get('title') or ('习题与例题' if values.get('organizer_role') == 'source-question-projection' else organizations[key]['title']))
    for source_index in graph.get('derived_indexes', []):
        names = [p for p, item in auxiliary.items() if item['filename'] == source_index['filename']]
        for name in names:
            items = []

            def take_index(match):
                raw, _ = _markdown_destination(match[2])
                target = target_path(name, raw)
                if target not in notes:
                    raise ValueError('Unresolved source index member: ' + name)
                label = match[1][2:-2] if match[1].startswith('!') else match[1][1:-2]
                items.append((match.start(), {'destination': target, 'label': label.replace(r'\[', '[').replace(r'\]', ']'),
                                             'id': note_props[target].get('id')}))
                return match[0]

            map_links(navigation_body(notes[name]), take_index)
            data['indexes'].append({'heading': data['redirects'][name]['anchor'], 'members': [item for _, item in sorted(items)]})
    guide = next((p for p, d in note_props.items() if d.get('source_id') == sid and p.endswith('/来源与整理说明.md')), None)
    data['source_guide'] = guide
    data['root_node'] = organizations[root]
    return data


def render(data, existing=None):
    owner = data['destination']
    rows = ['## 全书入口']
    if data.get('source_guide'):
        rows.extend(['', '- ' + link(owner, data['source_guide'], '来源与整理说明')])
    visited = set()

    def members(items):
        return ['- ' + link(owner, item['destination'], item['label']) for item in items]

    def visit(key, depth):
        if key in visited:
            raise ValueError('Book organization cycle or duplicate child: ' + key)
        visited.add(key)
        node = data['nodes'][key]
        if key != data['root']:
            rows.extend(['', '#' * min(depth, 6) + ' ' + node['heading']])
        if node['members']:
            rows.extend(['', *members(node['members'])])
        for child in node['children']:
            visit(child, depth + (key != data['root']))

    visit(data['root'], 2)
    if visited != set(data['nodes']):
        raise ValueError('Book structure has unreachable organizers')
    if data['indexes']:
        rows.extend(['', '## 定义与公式索引'])
        for index in data['indexes']:
            rows.extend(['', '### ' + index['heading'], '', *members(index['members'])])
    generated = BEGIN + '\n\n' + '\n'.join(rows).strip() + '\n\n' + END
    if existing is not None:
        if existing.count(BEGIN) != 1 or existing.count(END) != 1:
            raise ValueError('Existing book page needs one unambiguous generated block')
        start, end = existing.index(BEGIN), existing.index(END) + len(END)
        return existing[:start] + generated + existing[end:]
    properties = {'id': data['source_id'] + ':book-organization', 'node_type': 'organizer',
        'view': 'collection', 'organizer_role': 'book-navigation', 'source_id': data['source_id'],
        'source': data['label'], 'organization_contract': 'complete-book/v1', 'source_order_preserved': True,
        'source_organizer_key': data['root']}
    return frontmatter(properties) + '# ' + data['label'] + '\n\n' + generated + '\n'
