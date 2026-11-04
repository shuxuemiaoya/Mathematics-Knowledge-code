#!/usr/bin/env python3
"""Adopt line-preserving PDF-verified OCR edits into the active review draft.

The correction plan gives exact line replacements and the expected current
Markdown digest. This script rebinds active stage identities and writes a log;
it does not approve semantic splits or finish the book.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path


HEADING = re.compile(r"^#{4,6}\s+(.+)$")
SOURCE_NAME = '【人教版】高中必修 第一册数学电子课本.toc-formatted.md'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def put(path: Path, value: dict) -> None:
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temp, path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--staging-root', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args()
    root = args.staging_root
    plan = read(args.plan)
    source = root / SOURCE_NAME
    old = plan['expected_markdown_sha256']
    if sha(source) != old:
        raise ValueError('OCR Markdown digest changed')
    if not re.fullmatch(r'pdf-[a-z0-9.-]+-corrections\.json', plan['log_name']):
        raise ValueError('Invalid correction log name')
    changes = {int(item['line']): str(item['after']) for item in plan['changes']}
    if not changes or len(changes) != len(plan['changes']):
        raise ValueError('Empty or duplicate line changes')
    lines = source.read_text(encoding='utf-8').splitlines()
    if any(not 1 <= number <= len(lines) for number in changes):
        raise ValueError('Correction line outside source')
    before = {number: lines[number-1] for number in changes}
    if any(before[number] == after for number, after in changes.items()):
        raise ValueError('No-op correction')
    for number, after in changes.items():
        if '\n' in after or '\r' in after:
            raise ValueError('Correction must preserve line count')
        lines[number-1] = after
    corrected = ('\n'.join(lines) + '\n').encode('utf-8')
    new = hashlib.sha256(corrected).hexdigest()
    split_path, flow_path = root/'split-manifest.json', root/'lesson-flow-manifest.json'
    old_split, old_flow = sha(split_path), sha(flow_path)
    split, flow = read(split_path), read(flow_path)
    report, audit = read(root/'toc-format-report.json'), read(root/'exercise-numbering-audit.json')
    overlay, progress = read(root/'reviewed-lesson-flow-overlays.json'), read(root/'pdf-review-progress.json')
    pipeline = read(root/'pipeline-state.json')
    if split['input_markdown_sha256'] != old or flow['input_markdown_sha256'] != old:
        raise ValueError('Split/flow source digest mismatch')
    if report['candidate_markdown_sha256'] != old or audit['formatted_markdown_sha256'] != old:
        raise ValueError('Formatting/numbering digest mismatch')
    if overlay['formatted_markdown_sha256'] != old or flow['split_manifest_sha256'] != old_split:
        raise ValueError('Overlay/flow draft digest mismatch')
    if progress['split_manifest_sha256'] != old_split or progress['lesson_flow_manifest_sha256'] != old_flow:
        raise ValueError('Review progress digest mismatch')
    if plan['source_pdf_sha256'] != progress['source_pdf_sha256']:
        raise ValueError('Original PDF identity mismatch')
    stage = next(x for x in pipeline['stages'] if x['name']=='toc-formatting')
    output = next(x for x in stage['outputs'] if x['path']==str(source))
    if output['sha256'] != old:
        raise ValueError('Pipeline source digest mismatch')
    active = [p for p in root.glob('reviewed-lesson-*.json')
              if p.name[len('reviewed-lesson-')].isdigit()]
    active += [root/'pdf-reviewed-lesson-2.2-candidate.json',
               root/'reviewed-ch2-back.json', root/'reviewed-ch4-back.json',
               root/'reviewed-ch5-back.json']
    active = [path for path in active if path.exists()]
    active_values = {path: read(path) for path in active}
    if any(value['formatted_markdown_sha256'] != old for value in active_values.values()):
        raise ValueError('Reviewed lesson digest mismatch')
    heading_by_line = {item['line']: item for item in split['semantic_review']['headings']}
    for number in sorted(changes):
        old_heading = HEADING.match(before[number])
        new_heading = HEADING.match(changes[number])
        if old_heading and not new_heading:
            if number not in heading_by_line:
                raise ValueError(f'Missing old heading record: {number}')
            heading_by_line.pop(number)
        elif new_heading and not old_heading:
            if number in heading_by_line:
                raise ValueError(f'Duplicate new heading: {number}')
            heading_by_line[number] = {
                'line': number, 'title': new_heading.group(1), 'decision': 'retain',
                'reason': 'PDF-verified heading; semantic owner pending lesson review.',
                'confidence': 0.99,
            }
        elif new_heading and old_heading:
            heading_by_line[number]['title'] = new_heading.group(1)
    split['semantic_review']['headings'] = [heading_by_line[n] for n in sorted(heading_by_line)]
    log = {
        'source_pdf': progress['source_pdf'],
        'source_pdf_sha256': progress['source_pdf_sha256'],
        'scope': plan['scope'], 'pdf_pages_1_based': plan['pdf_pages_1_based'],
        'before_markdown_sha256': old, 'after_markdown_sha256': new,
        'line_count_preserved': True,
        'changes': [{'line': n, 'before': before[n], 'after': changes[n]}
                    for n in sorted(changes)],
        'review_basis': 'Original PDF visual review; no old same-book notes used.',
    }
    put(root/plan['log_name'], log)
    temp_source = source.with_suffix(source.suffix + '.tmp')
    temp_source.write_bytes(corrected)
    os.replace(temp_source, source)
    report['candidate_markdown_sha256'] = new
    put(root/'toc-format-report.json', report)
    split['input_markdown_sha256'] = new
    put(split_path, split)
    new_split = sha(split_path)
    flow['input_markdown_sha256'] = new
    flow['split_manifest_sha256'] = new_split
    put(flow_path, flow)
    new_flow = sha(flow_path)
    audit['formatted_markdown_sha256'] = new
    put(root/'exercise-numbering-audit.json', audit)
    overlay['formatted_markdown_sha256'] = new
    put(root/'reviewed-lesson-flow-overlays.json', overlay)
    for path, value in active_values.items():
        value['formatted_markdown_sha256'] = new
        put(path, value)
    progress['split_manifest_sha256'] = new_split
    progress['lesson_flow_manifest_sha256'] = new_flow
    progress['pdf_correction_logs'].append(plan['log_name'])
    put(root/'pdf-review-progress.json', progress)
    output['sha256'] = new
    stage['report']['sha256'] = sha(root/'toc-format-report.json')
    put(root/'pipeline-state.json', pipeline)
    print(json.dumps({'changes':len(changes),'markdown_sha256':new,
                      'split_sha256':new_split,'flow_sha256':new_flow},ensure_ascii=False))


if __name__ == '__main__':
    main()
