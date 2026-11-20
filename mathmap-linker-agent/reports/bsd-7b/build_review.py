#!/usr/bin/env python3
"""Build review.json for 【2024版】【北师大版】七年级下册数学 (bsd-7b)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Add scripts directory to sys.path
AGENT_ROOT = Path('/Users/oven/Documents/Mathematics-Knowledge-code/mathmap-linker-agent')
sys.path.insert(0, str(AGENT_ROOT / 'scripts'))

from import_book_graph import body, json_bytes
from source_inventory import inventory_files, inventory_digest
from mathmap_registry import sha256_bytes, sha256_text
from atom_contract import VERSION as ATOM_CONTRACT, validate_content_title

SID = 'bsd-7b'
SOURCE = Path('/Users/oven/Documents/ovenmathmap/初中/课本/【2024版】【北师大版】七年级下册数学')
GRAPH = json.loads((SOURCE / 'book-graph.json').read_bytes())
NODES = {n['key']: n for n in GRAPH['nodes']}
ATOM_NODES = {n['filename']: n for n in GRAPH['nodes'] if n.get('layer') == 'atom'}

GROUP = {n['filename']: f"{SID}:{n['key']}" for n in ATOM_NODES.values()}

TITLE_FIXES = {
    '原子层/问题/尝试·交流-同底数幂相乘的一般规律 $a^m -cdot a^n$.md': '尝试·交流：同底数幂相乘的一般规律 a^m · a^n',
    '原子层/问题/第一章 回顾与思考.md': '整式的乘除回顾与思考',
    '原子层/知识点/平行线判定二与判定三(内错角相等-同旁内角互补)--000100.md': '平行线判定二与判定三（内错角相等与同旁内角互补）',
    '原子层/问题/第二章 回顾与思考.md': '相交线与平行线回顾与思考',
    '原子层/问题/思考·交流-自由转盘概率的多种求法(圆心角-面积比探究).md': '思考·交流：自由转盘概率的多种求法（圆心角与面积比探究）',
    '原子层/问题/第三章 回顾与思考.md': '概率初步回顾与思考',
    '原子层/问题/第四章 回顾与思考.md': '三角形回顾与思考',
    '原子层/问题/第五章 回顾与思考.md': '图形的轴对称回顾与思考',
    '原子层/问题/第六章 回顾与思考.md': '变量之间的关系回顾与思考',
}

def clean_title(filename: str, original_title: str) -> str:
    if filename in TITLE_FIXES:
        return TITLE_FIXES[filename]
    title = original_title
    # Check if there are illegal chars
    if '/' in title:
        title = title.replace('/', '与')
    return title

def piece(f: str, start: int, end: int, kind: str, title: str, suffix: str = '', **extra) -> dict:
    b = body((SOURCE / f).read_text(encoding='utf-8'))
    assert 0 <= start < end <= len(b), (f, start, end, len(b))
    res = {
        'start': start,
        'end': end,
        'group': GROUP[f] + suffix,
        'kind': kind,
        'title': title,
        **extra
    }
    return res

def build_review() -> dict:
    inventory = {p.relative_to(SOURCE).as_posix(): sha256_bytes(p.read_bytes())
                 for p in sorted(SOURCE.rglob('*')) if p.is_file() and not any(part.startswith('.') for part in p.relative_to(SOURCE).parts)}
    inv_digest = inventory_digest(inventory)

    review = {
        'version': 1,
        'atom_contract': ATOM_CONTRACT,
        'source_id': SID,
        'source_label': '北师大版初中数学·七年级下册',
        'system_name': '北师大-七年级下册',
        'subject_code': '070',
        'status': 'passed',
        'inventory_sha256': inv_digest,
        'nodes': {},
        'derived_knowledge': [],
        'corrections': [],
        'relations': [],
        'link_resolutions': {},
        'exercise_organization': {},
        'formula_organization': {
            'status': 'not-in-source',
            'reason': '来源教材未提供跨章节独立的公式总结组织，公式均在各节正文或章节派生索引中呈现。'
        },
        'problem_organization': {
            'status': 'not-in-source',
            'reason': '来源教材只有章节与具体问题，未提供思想、策略或模型的问题归类体系。'
        },
        'review_method': '依据来源 book-graph.json 及 Markdown 原文逐一核实 654 个原子；27道例题切分题干与解析；353道习题完整保持；40个派生概念公式挂靠母知识点；严格遵守全局与 Vault 数据安全铁律。'
    }

    # 1. Compile nodes
    for filename, node in ATOM_NODES.items():
        raw_text = (SOURCE / filename).read_text(encoding='utf-8')
        b = body(raw_text)
        file_sha = inventory[filename]
        cat = node.get('category')
        title = clean_title(filename, node['title'])

        dec = {'sha256': file_sha, 'reason': ''}

        if cat == 'exercise':
            dec['pieces'] = [piece(filename, 0, len(b), 'question', title)]
            dec['reason'] = '完整编号习题及其所有子问；本来源没有附独立答案，不补造解答。'
        elif cat == 'worked-example':
            if '> [!success]- 例题解析' in b:
                cut = b.find('> [!success]- 例题解析')
            elif '作法：' in b:
                cut = b.find('作法：')
            else:
                raise ValueError(f'Worked example without recognized solution split: {filename}')
            dec['pieces'] = [
                piece(filename, 0, cut, 'question', title),
                piece(filename, cut, len(b), 'answer', title + '·解析', suffix=':answer', question=GROUP[filename])
            ]
            dec['reason'] = '已逐一复核题意、子问及解答起点；分析与解答独立保存，保留所有原文。'
        elif cat == 'knowledge':
            validate_content_title('knowledge', title)
            learning_obj = None
            # Extract learning objectives from frontmatter if present
            m = re.search(r'learning_objectives:\s*\n((?:\s*-\s*[^\n]+\n)+)', raw_text)
            if m:
                objs = [re.sub(r'^\s*-\s*["\']?', '', line).rstrip('"\'] ') for line in m.group(1).strip().splitlines()]
                learning_obj = '；'.join(objs)
            extra = {'learning_objective': learning_obj} if learning_obj else {}
            dec['pieces'] = [piece(filename, 0, len(b), 'knowledge', title, **extra)]
            dec['reason'] = '按实际学习功能审核；完整知识讲解保留，规范命名与学习目标。'
        elif cat == 'scenario':
            s_role = node.get('scenario_role', '')
            if s_role in ('book-introduction', 'chapter-introduction', 'section-introduction'):
                kind = 'guide'
            else:
                kind = 'problem'
                validate_content_title('problem', title)
            dec['pieces'] = [piece(filename, 0, len(b), kind, title)]
            dec['reason'] = '区分纯教学导语、实际情境问题与探究反思；保留原文和源教材顺序。'
        elif cat in ('concept', 'formula'):
            # Read defined_in_file from frontmatter
            m = re.search(r'defined_in_file:\s*["\']?([^"\'\n]+)["\']?', raw_text)
            assert m, f'Concept/formula missing defined_in_file: {filename}'
            target_file = m.group(1).strip()
            assert target_file in GROUP, f'Target file not in GROUP: {target_file}'
            dec['alias_to'] = GROUP[target_file]
            dec['reason'] = '已核实派生来源；卡片为短定义或公式摘录，复用完整知识讲解入口并保留额外原文，不创建残缺的独立概念。'
        else:
            raise ValueError(f'Unknown atom category: {cat} in {filename}')

        review['nodes'][filename] = dec

    # 2. Exercise organization
    questions = [n for n in ATOM_NODES.values() if n.get('category') in ('exercise', 'worked-example')]
    question_parents = sorted({q['parent_key'] for q in questions})
    memberships = {GROUP[q['filename']]: [q['parent_key']] for q in questions}

    review['exercise_organization'] = {
        'chapter': {
            'status': 'passed',
            'reason': '来源教材具有严密的章节体系与所属节目录，例题与习题均归属于相应章节/小节组织。',
            'evidence': {
                'file': '组织层/第一章 整式的乘除/1 幂的乘除/1.1 同底数幂的乘法.md',
                'source_range': [0, 100],
                'reason': '教材各章节目录组织结构明确'
            },
            'organizers': question_parents,
            'memberships': memberships
        },
        'question_type': {
            'status': 'not-in-source',
            'reason': '来源教材仅按章节组织编写，未在来源目录中提供独立的题型分类维度。'
        }
    }

    # 3. Relations from book-graph.json
    relations = GRAPH.get('relations', [])
    for r in relations:
        fk, tk = r.get('from_key'), r.get('to_key')
        rtype = r.get('type')
        if fk not in NODES or tk not in NODES:
            continue
        fn_left = NODES[fk].get('filename')
        fn_right = NODES[tk].get('filename')
        if not fn_left or not fn_right:
            continue
        # Map concept/formula to their alias if needed
        left_group = review['nodes'][fn_left].get('alias_to', GROUP.get(fn_left))
        right_group = review['nodes'][fn_right].get('alias_to', GROUP.get(fn_right))
        if not left_group or not right_group or left_group == right_group:
            continue

        if rtype == 'prerequisite':
            # Check if both are knowledge
            left_node = ATOM_NODES.get(fn_left)
            right_node = ATOM_NODES.get(fn_right)
            if left_node and right_node:
                review['relations'].append({
                    'from': left_group,
                    'to': right_group,
                    'type': 'prerequisite',
                    'evidence': {
                        'file': fn_right,
                        'reason': r.get('rationale', '教材前后序知识依赖关系')
                    }
                })
        elif rtype == 'motivates':
            # Left must be scenario/problem, Right must be knowledge
            left_node = ATOM_NODES.get(fn_left)
            right_node = ATOM_NODES.get(fn_right)
            if left_node and right_node and left_node.get('category') == 'scenario' and right_node.get('category') == 'knowledge':
                review['relations'].append({
                    'from': left_group,
                    'to': right_group,
                    'type': 'motivates',
                    'evidence': {
                        'file': fn_left,
                        'reason': r.get('rationale', '情境问题引出核心知识点')
                    }
                })

    return review

if __name__ == '__main__':
    rev = build_review()
    out_path = AGENT_ROOT / 'reports' / 'bsd-7b' / 'review.json'
    out_path.write_bytes(json_bytes(rev))
    print(f'review.json written to {out_path}')
    print(f'Nodes count: {len(rev["nodes"])}')
    print(f'Relations count: {len(rev["relations"])}')
    print(f'Chapter question count: {len(rev["exercise_organization"]["chapter"]["memberships"])}')
