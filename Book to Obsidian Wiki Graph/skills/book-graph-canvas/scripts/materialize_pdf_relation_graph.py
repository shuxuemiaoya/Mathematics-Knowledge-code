#!/usr/bin/env python3
"""Materialize reviewer-chosen textbook relations with original-PDF page quotes.

Book-specific meaning stays in a staging JSON list of title pairs and source
needles. This script only binds them to reviewed nodes, notes, and PDF text.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
from pathlib import Path
from typing import Any


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding='utf-8-sig'))


def chinese(value: str) -> str:
    return ''.join(re.findall('[\u3400-\u9fff]', value))


def quote_from_pdf(source_line: str, page_text: str) -> tuple[str, int]:
    matches = list(re.finditer('[\u3400-\u9fff]', page_text))
    page_chars = ''.join(match.group(0) for match in matches)
    source_chars = chinese(source_line)
    best = difflib.SequenceMatcher(None, source_chars, page_chars, autojunk=False).find_longest_match()
    if best.size < 8:
        raise ValueError(f'Original PDF quote has fewer than eight matching Chinese characters: {source_line[:100]}')
    left = matches[best.b].start()
    right = matches[best.b + best.size - 1].end()
    excerpt = re.sub(r'\s+', ' ', page_text[max(0, left - 38):min(len(page_text), right + 38)]).strip()
    return excerpt, best.size


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', type=Path)
    parser.add_argument('split_manifest', type=Path)
    parser.add_argument('formatted_markdown', type=Path)
    parser.add_argument('toc_page_index', type=Path)
    parser.add_argument('pdf_text_cache', type=Path)
    parser.add_argument('relation_specs', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    profile, split, toc_pages, cache, specs = (
        read(args.profile), read(args.split_manifest), read(args.toc_page_index),
        read(args.pdf_text_cache), read(args.relation_specs),
    )
    source_sha = profile['source']['sha256']
    if any(item['source_sha256'] != source_sha for item in (split, toc_pages, cache)):
        raise ValueError('Source PDF identity mismatch')
    if hashlib.sha256(args.formatted_markdown.read_bytes()).hexdigest() != split['input_markdown_sha256']:
        raise ValueError('Split manifest does not bind current formatted source')
    if not isinstance(specs, list) or not specs:
        raise ValueError('Reviewed relation specs must be nonempty')
    source_lines = args.formatted_markdown.read_text(encoding='utf-8-sig').splitlines()
    by_key = {item['key']: item for item in split['nodes']}
    by_title: dict[str, list[dict[str, Any]]] = {}
    for node in split['nodes']:
        if node['category'] == 'knowledge' and node['node_type'] != 'organizer':
            by_title.setdefault(node['title'], []).append(node)
    toc_items = toc_pages['entries']
    toc_lookup = {item['toc_key']: index for index, item in enumerate(toc_items)}
    category_dir = {item['role']: item['directory'] for item in profile['categories'] if item.get('enabled', True)}
    book_root = Path(profile['paths']['book_root']).resolve()
    vault_root = Path(profile['paths']['vault_root']).resolve()
    node_cards: dict[str, dict[str, Any]] = {}
    edges = []
    evidence = []

    def unique(title: str) -> dict[str, Any]:
        matches = by_title.get(title, [])
        if len(matches) != 1:
            raise ValueError(f'Expected one reviewed knowledge atom named {title!r}, got {len(matches)}')
        return matches[0]

    def page_range(node: dict[str, Any]) -> range:
        current = node
        while current.get('toc_key') not in toc_lookup:
            current = by_key.get(current.get('parent_key'))
            if current is None:
                raise ValueError(f'No printed TOC ancestor for {node["key"]}')
        index = toc_lookup[current['toc_key']]
        start = toc_items[index]['pdf_page']
        following = (
            item['pdf_page'] for item in toc_items[index + 1:]
            if (next((node for node in split['nodes'] if node.get('toc_key') == item['toc_key']), None) or {}).get('start_line', 0)
            > current['end_line']
        )
        end = next(following, len(cache['pages']) + 1)
        return range(start, max(start + 1, end + 1))

    def card(node: dict[str, Any]) -> None:
        key = 'note-' + node['key']
        if key in node_cards:
            return
        target = book_root / category_dir[node['category']] / node['filename']
        if not target.is_file():
            raise FileNotFoundError(target)
        href = '/' + target.relative_to(vault_root).as_posix().replace(' ', '%20')
        node_cards[key] = {'key': key, 'type': 'text', 'text': f'[{node["title"]}]({href})',
                           'x': 0, 'y': 0, 'width': 300, 'height': 90, 'color': '2'}

    for index, spec in enumerate(specs, 1):
        left, right = unique(spec['from_title']), unique(spec['to_title'])
        if left['key'] == right['key']:
            raise ValueError('Self relation is invalid')
        needle = str(spec['needle'])
        matching = [line for line in source_lines[right['start_line'] - 1:right['end_line']] if needle in line]
        if not matching:
            raise ValueError(f'Source needle is absent in {right["title"]}: {needle}')
        source_line = next((line for line in matching if len(chinese(line)) >= 12), matching[0])
        candidates = []
        for page in page_range(right):
            page_text = cache['pages'].get(str(page), '')
            try:
                quote, score = quote_from_pdf(source_line, page_text)
            except ValueError:
                continue
            candidates.append((score, page, quote))
        if not candidates:
            raise ValueError(f'No original-PDF quote for {right["title"]}: {needle}')
        score, page, quote = max(candidates)
        card(left);card(right)
        color = '4' if any(word in spec['label'] for word in ('方法','求解','归纳','推导')) else '2'
        edge = {'key': f'pdf-relation-{index:03d}', 'from': 'note-' + left['key'],
                'to': 'note-' + right['key'], 'label': spec['label'], 'color': color,
                'source_evidence': {'pdf_page': page, 'source_quote': quote,
                                    'source_sha256': source_sha, 'matching_chinese_characters': score}}
        edges.append(edge)
        evidence.append({'from_title': left['title'], 'to_title': right['title'],
                         'label': spec['label'], **edge['source_evidence']})

    ordered = sorted(node_cards.values(), key=lambda node: by_key[node['key'][5:]]['start_line'])
    for index, card_item in enumerate(ordered):
        card_item['x'] = (index % 5) * 370
        card_item['y'] = (index // 5) * 145
    result = {'version': 1, 'profile': str(args.profile.resolve()),
              'source_sha256': source_sha, 'nodes': ordered, 'edges': edges,
              'pdf_relation_review': {'status': 'passed', 'reviewed_relations': evidence}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': 'passed', 'nodes': len(ordered), 'relations': len(edges),
                      'pages': sorted({item['pdf_page'] for item in evidence}), 'output': str(args.output.resolve())}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
