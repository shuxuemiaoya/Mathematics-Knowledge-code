"""Repair three verified cross-source links and the stale ledger registration.

Only exact known link edits are accepted; the original shared knowledge base is
kept immutable and its link projection is hash-bound in the contribution state.
"""
from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from import_book_graph import json_bytes, link
from knowledge_contributions import STATE, render
from knowledge_number_ledger import LEDGER, validate_ledger
from link_to_mathmap import _atomic_write_bytes, _run_id
from mathmap_registry import sha256_bytes, sha256_text

KNOWLEDGE = 'Mathmap/知识点/三角恒等变换的基本思路与特点--000177.md'
INDEX = 'Mathmap/索引.md'
ORGANIZATION = 'Mathmap/组织层/索引.md'
REGISTRY = 'Mathmap/.mathmap-linker/import-registry.json'
CONTRIBUTIONS = 'Mathmap/' + STATE
LEDGER_PATH = 'Mathmap/' + LEDGER


def prepare(vault: Path):
    original = {p: (vault / p).read_bytes() for p in
                (KNOWLEDGE, INDEX, ORGANIZATION, REGISTRY, CONTRIBUTIONS, LEDGER_PATH)}
    state = json.loads(original[REGISTRY])
    validate_ledger(json.loads(original[LEDGER_PATH]))
    data = json.loads(original[CONTRIBUTIONS])
    page = data['pages'][KNOWLEDGE]
    if page.get('base_patches'):
        raise ValueError('共享知识已有路径修补，先单独审核')
    old_base = page['base']
    old_link = next(line for line in old_base.splitlines()
                    if line.startswith('- [5.5.2 简单的三角恒等变换](') and '../%E9%A2%98%E5%9E%8B/' in line)
    target = ('Mathmap/题型/按章节分类/人教A-必修第一册/第五章 三角函数/'
              '5.5 三角恒等变换/5.5.2 简单的三角恒等变换.md')
    if not (vault / target).is_file():
        raise ValueError('既有教材章节目标不存在')
    repaired = '- ' + link(KNOWLEDGE, target, '5.5.2 简单的三角恒等变换')
    start = old_base.index(old_link)
    page['base_patches'] = [{'start': start, 'end': start + len(old_link),
        'sha256': sha256_text(old_link), 'replacement': repaired,
        'reason': '保留原审核正文，修补已迁移教材章节的相对链接。'}]
    fixed = render(page)
    current = original[KNOWLEDGE].decode()
    wrong = next(line for line in current.splitlines()
                 if line.startswith('- [5.5.2 简单的三角恒等变换](') and '(Mathmap/题型/' in line)
    if wrong != '- [5.5.2 简单的三角恒等变换](Mathmap/题型/按章节分类/人教A-必修第一册/第五章%20三角函数/5.5%20三角恒等变换/5.5.2%20简单的三角恒等变换.md)':
        raise ValueError('共享知识的已知错误链接发生变化')
    if current.replace(wrong, repaired, 1).encode() != fixed:
        raise ValueError('共享知识除已知错误链接外还有其他手工变更')
    page['rendered_sha256'] = sha256_bytes(fixed)

    index_wrong = '[题型](Mathmap/题型/按章节分类/人教A-必修第一册/人教A-必修第一册.md)'
    index_right = link(INDEX, 'Mathmap/题型/按章节分类/人教A-必修第一册/人教A-必修第一册.md', '题型')
    org_wrong = '[人教A版高中数学·必修第一册](Mathmap/组织层/人教A-必修第一册.md)'
    org_right = link(ORGANIZATION, 'Mathmap/组织层/人教A-必修第一册.md', '人教A版高中数学·必修第一册')
    for bad, good, path, destination in ((index_wrong, index_right, INDEX,
            'Mathmap/题型/按章节分类/人教A-必修第一册/人教A-必修第一册.md'),
            (org_wrong, org_right, ORGANIZATION, 'Mathmap/组织层/人教A-必修第一册.md')):
        raw = original[path].decode()
        if raw.count(bad) != 1 or not (vault / destination).is_file():
            raise ValueError('总索引的已知错误链接发生变化')
    outputs = {KNOWLEDGE: fixed, CONTRIBUTIONS: json_bytes(data),
               INDEX: original[INDEX].replace(index_wrong.encode(), index_right.encode(), 1),
               ORGANIZATION: original[ORGANIZATION].replace(org_wrong.encode(), org_right.encode(), 1)}
    if state['files'].get(CONTRIBUTIONS) != sha256_bytes(original[CONTRIBUTIONS]):
        raise ValueError('知识贡献台账有未登记修改')
    for path, wrong in ((INDEX, index_wrong), (ORGANIZATION, org_wrong)):
        registered = subprocess.check_output([
            'git', '-C', '/Users/oven/Documents/ovenmathmap', 'show', 'HEAD:' + path])
        if sha256_bytes(registered) != state['files'].get(path):
            raise ValueError('索引的已登记基线与 Git 不一致: ' + path)
        changes = [line for line in difflib.ndiff(registered.decode().splitlines(),
                                                    original[path].decode().splitlines())
                   if line.startswith(('- ', '+ '))]
        if len(changes) != 2 or not changes[0].startswith('- - [') or changes[1][2:] != '- ' + wrong:
            raise ValueError('索引除已知错误链接外还有其他手工变更: ' + path)
    for path, raw in outputs.items():
        state['files'][path] = sha256_bytes(raw)
    state['files'][LEDGER_PATH] = sha256_bytes(original[LEDGER_PATH])
    outputs[REGISTRY] = json_bytes(state)
    return original, outputs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('vault', type=Path)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    vault = args.vault.resolve()
    original, outputs = prepare(vault)
    print(json.dumps({'changes': [k for k in outputs if original[k] != outputs[k]],
                      'apply': args.apply}, ensure_ascii=False))
    if not args.apply:
        return
    backup = vault / 'Mathmap/.mathmap-linker/backups' / ('shared-link-repair-' + _run_id())
    backup.mkdir(parents=True)
    for path in outputs:
        saved = backup / path
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(original[path])
    written = []
    try:
        for path in outputs:
            if (vault / path).read_bytes() != original[path]:
                raise RuntimeError('修补期间目标变化: ' + path)
            _atomic_write_bytes(vault / path, outputs[path])
            written.append(path)
    except BaseException:
        for path in reversed(written):
            if (vault / path).read_bytes() != outputs[path]:
                raise RuntimeError('回滚期间目标变化，保留备份: ' + path)
            _atomic_write_bytes(vault / path, original[path])
        raise
    print(json.dumps({'backup': str(backup)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
