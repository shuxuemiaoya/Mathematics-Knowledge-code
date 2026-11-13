"""Materialize the decisions reviewed against the current notes and PDF.

Offsets below are explicit reviewed boundaries, not runtime model guesses.
"""
from prepare_current_source import RUN, SOURCE, metadata
from import_book_graph import body, json_bytes
from source_inventory import inventory_files, inventory_digest
from mathmap_registry import sha256_bytes, sha256_text
from pathlib import Path
import json, re

SID = 'rja-required-1'
NOTES = json.loads((RUN / 'current-notes.json').read_text())
GRAPH = json.loads((RUN / 'reconstructed-book-graph.json').read_text())
BY_KEY = {n['key']: n for n in GRAPH['nodes']}
GROUP = {f: SID + ':' + x['meta']['atom_key'] for f, x in NOTES.items() if 'atom_key' in x['meta']}

# Reviewed question/analysis boundaries, including inline solutions at 95/96.
CUTS = [71,90,40,167,63,80,126,96,91,138,213,217,193,94,129,95,112,102,89,46,
    60,40,159,184,235,30,31,31,197,207,196,226,130,89,23,304,604,1213,41,102,
    58,157,60,112,174,343,119,82,97,281,89,96,124,139,191,106,72,71,184,112,
    350,146,298,39,53,525,107,273,210,159,22,98,79,40,164,35,177,110,139,171,
    73,64,145,156,139,262,127,94,204,139,185,87,78,142,159,192,223,136,87,112,
    231,90,279,54,473,127,796]
assert len(CUTS) == 107

# These cards contain a complete, individually addressable definition. Others
# are incomplete extracts, history, context or teaching prose and alias back
# to the complete reviewed treatment. Formula cards are reviewed separately.
CONCEPTS = {
    'n次方根与根式': 'n次方根',
    '两角差的余弦公式': '圆的旋转对称性',
    '二次函数的零点与一元二次不等式的解法': '二次函数的零点',
    '任意角与象限角': '正角与负角',
    '余弦函数的图象': '余弦曲线',
    '充分条件与必要条件': '充分条件与必要条件',
    '充要条件': '充要条件',
    '全称量词与全称量词命题': '全称量词与全称量词命题',
    '全称量词命题的否定': '命题的否定',
    '函数的最大(小)值': '函数的最大值',
    '函数的构成要素与同一个函数的判定': '同一个函数的判定',
    '分段函数': '分段函数',
    '列举法': '列举法',
    '判定定理与充分条件的关系': '判定定理与充分条件的关系',
    '奇函数': '奇函数',
    '存在量词与存在量词命题': '存在量词与存在量词命题',
    '对数函数': '对数函数',
    '幂函数': '幂函数',
    '性质定理与必要条件的关系': '性质定理与必要条件的关系',
    '描述法': '描述法',
    '空集与子集的性质': '空集',
    '终边相同的角': '终边相同的角',
    '角度与弧度的换算': '角度与弧度的换算',
    '集合': '集合',
    '集合相等与真子集': '集合相等',
    '函数零点存在定理': '函数零点存在定理',
}
FORMULAS = {2: '重要不等式', 3: '基本不等式', 5: '对数的运算性质',
            7: '弧长与圆心角弧度数的关系', 8: '同角三角函数的基本关系', 12: '两角差的余弦公式'}
SCENARIO_GUIDES = {1,2,5,8,10,11,13,14,16,19,21,22,24,25,27,28,29,32,34,35}
TITLE_FIXES = {
    '原子层/例题/0046-W.md': '例2 汽车行驶路程与里程表读数的分段函数模型',
    '原子层/思考题/0005-T.md': '思考：用函数定义描述反比例函数',
    '原子层/思考题/0007-T.md': '思考：比较函数的两种定义',
    '原子层/思考题/0014-T.md': '思考：含负系数的正弦型函数的单调递增区间',
    '原子层/思考题/0015-T.md': '思考：正弦与余弦的互余角恒等关系',
}
REVIEW = {'version': 1, 'source_id': SID, 'source_label': '人教A版高中数学·必修第一册',
    'system_name': '人教A-必修第一册', 'status': 'pending', 'nodes': {},
    'derived_knowledge': [], 'corrections': [], 'relations': [],
    'problem_organization': {'status': 'not-in-source', 'reason': '来源只有教材章节和具体问题，未提供思想、策略或模型的问题归类。'},
    'review_method': '当前来源逐类审阅；显式归属与链接重建结构；逐一审核107例题题干/解析边界；复核100派生概念公式的完整性；原文哈希区间覆盖，原PDF核实缺项及沿用已核实校正。'}

def piece(f, start, end, kind, title=None, suffix='', **extra):
    assert 0 <= start < end <= len(NOTES[f]['body']), (f, start, end)
    result = {'start': start, 'end': end, 'group': GROUP[f] + suffix,
        'kind': kind, 'title': title or TITLE_FIXES.get(f, NOTES[f]['meta']['title']), **extra}
    if kind == 'knowledge':
        result['learning_objective'] = '；'.join(NOTES[f]['meta']['learning_objectives'])
    return result

def correction(f, start, end, replacement, reason, evidence):
    old = NOTES[f]['body'][start:end]
    REVIEW['corrections'].append({'file': f, 'start': start, 'end': end,
        'sha256': sha256_text(old), 'replacement': replacement, 'reason': reason, 'evidence': evidence})

for f, item in NOTES.items():
    if f not in GROUP:
        continue
    b, m = item['body'], item['meta']
    dec = {'sha256': sha256_bytes((SOURCE / f).read_bytes()), 'reason': ''}
    if '/例题/' in f:
        number = int(Path(f).stem[:4])
        cut = CUTS[number - 1]
        assert b[cut:].startswith(('解', '分析', '证明', '证法')), f
        pieces = [piece(f, 0, cut, 'question')]
        if number in (82, 99):
            cut2 = b.index('证法 2:' if number == 82 else '解法 2：')
            for i, (a, z) in enumerate(((cut, cut2), (cut2, len(b))), 1):
                pieces.append(piece(f, a, z, 'answer', m['title'] + f'·解法{i}',
                    suffix=f':answer-{i}', question=GROUP[f]))
        else:
            pieces.append(piece(f, cut, len(b), 'answer', m['title']+'·解析',
                suffix=':answer', question=GROUP[f]))
        dec.update(pieces=pieces, reason='已逐一复核题意、子问及解答起点；分析与解答独立保存，保留所有原文。多种解法分别建独立解析。')
    elif '/习题/' in f:
        assert b and m.get('exercise_scope') == 'top-level-question', f
        dec.update(pieces=[piece(f, 0, len(b), 'question')], reason='完整编号习题及其所有子问；本来源没有附独立答案，不补造解答。')
    elif '/知识点/' in f:
        if '本章小结' in m['title'] or '文献阅读与数学写作' in m['title']:
            kind = 'guide'
        elif any(t in f for t in ('互为反函数的两个函数图象间的关系--', '函数 y=x+1-x 的图象与性质--',
                                  '三角函数值的符号--', '正弦函数、余弦函数的最大值与最小值--')):
            kind = 'problem'
        else:
            kind = 'knowledge'
        title = m['title']
        if '函数 y=x+1-x' in title:
            title = '探究：函数 y=x+1/x 的图象与性质'
        if '振幅、周期、频率、相位--' in f:
            title = '周期运动与声音中的三角函数'
        pieces = [piece(f, 0, len(b), kind, title)]
        if '振幅、周期、频率、相位--' in f:
            pieces[0]['learning_objective'] = '认识生理周期与声音中的三角函数模型，理解响度、音调、音色与振幅、频率及谐音的关系。'
        if '数学建模-建立函数模型解决实际问题--' in f:
            a, z = b.index('中国茶文化'), b.index('请同学们仿照上述过程')
            pieces = [piece(f, 0, a, 'guide', '数学建模活动导引', suffix=':guide'),
                piece(f, a, z, 'problem', '茶水冷却与最佳饮用时间的函数建模'),
                piece(f, z, len(b), 'guide', '数学建模活动实施与研究报告', suffix=':implementation')]
        dec.update(pieces=pieces, reason='按实际学习功能审核；完整知识讲解保留，开放探究不伪装为已给结论，小结与活动实施说明归组织层。')
    elif '/情景引入/' in f:
        number = int(Path(f).stem[:4])
        kind = 'guide' if number in SCENARIO_GUIDES else 'problem'
        # This introduction contains the textbook's actual proposition definition.
        if number == 8:
            kind = 'knowledge'
        dec.update(pieces=[piece(f, 0, len(b), kind, '命题、条件与结论' if number == 8 else None)],
            reason='区分纯教学导语、实际情境问题与实质定义；保留原文和源教材顺序。')
        if number == 8:
            dec['pieces'][0]['learning_objective'] = '理解命题的真假、条件与结论，以及“若p则q”的结构。'
    elif '/思考题/' in f:
        dec.update(pieces=[piece(f, 0, len(b), 'problem')], reason='实际提出的思考、探究或开放问题；按正文纠正错位标题，不生成来源未给出的答案。')
    elif '/公式/' in f or '/概念/' in f:
        stem = Path(f).stem
        number = int(stem[:4]) if '/公式/' in f else None
        title = FORMULAS.get(number) if number else CONCEPTS.get(stem)
        if title:
            dec.update(pieces=[piece(f, 0, len(b), 'concept_formula', title)],
                reason='独立阅读全文，定义或公式对象、条件和结论完整；标题按真实内容明确，不迁移完整知识讲解。')
        else:
            target = m['defined_in_file']
            assert target in GROUP, (f, target)
            if stem == '基本不等式':
                target = '原子层/公式/0003-F.md'
            elif stem == '同角三角函数的基本关系':
                target = '原子层/公式/0008-F.md'
            dec.update(alias_to=GROUP[target], reason='已核实派生来源；卡片仅为不完整摘录、上下文或教学说明，复用完整讲解入口并保留额外原文，不创建残缺的独立概念。')
    else:
        raise AssertionError(f)
    REVIEW['nodes'][f] = dec

# Restore the already-reviewed OCR corrections only when current substrings
# have exactly the hashes in that review and the original PDF is identical.
old = json.loads((RUN.parent / 'rja-required-1-review.json').read_text())
pdf = Path(old['corrections'][0]['evidence']['pdf'])
assert sha256_bytes(pdf.read_bytes()) == GRAPH['source_sha256']
for f, item in NOTES.items():
    b = item['body']
    page = 17 if '充分条件与必要条件--' in f else {'0011-W.md':18, '0012-W.md':19, '0013-W.md':21}.get(Path(f).name)
    for match in re.finditer(r'[pq] \\neq [pq]', b):
        assert page is not None
        previous = next(c for c in old['corrections'] if c['sha256'] == sha256_text(match.group()) and c['evidence']['printed_page'] == page)
        correction(f, match.start(), match.end(), previous['replacement'], previous['reason'] + '沿用已核实记录，重新绑定当前原文。', previous['evidence'])
    for match in re.finditer(r'<table>.*?</table>', b, re.S):
        previous = next((c for c in old['corrections'] if c['sha256'] == sha256_text(match.group())), None)
        if previous:
            correction(f, match.start(), match.end(), previous['replacement'], previous['reason'] + '原PDF及表格字节与已审核记录一致。', previous['evidence'])
assert len(REVIEW['corrections']) == 8

# PDF page 121 (printed p.114): the current example has answer (2), but omits
# the corresponding question. Restore the visible statement, never invent it.
f = '原子层/例题/0052-W.md'
cut = CUTS[51]
correction(f, 0, cut, NOTES[f]['body'][:cut] + '(2) 在问题2中，某生物死亡10 000年后，它体内碳14的含量衰减为原来的百分之几？\n\n',
    '对照原教材第114页补回例2遗漏的第(2)问；原题现有解析已包含对应解答。',
    {'pdf': str(pdf), 'pdf_sha256': GRAPH['source_sha256'], 'pdf_page': 121, 'printed_page': 114,
     'method': '当前会话渲染完整PDF页面并目视核对题干、子问与解析。'})

# Explicitly project the figures into questions that refer to them. The
# original solution's primary coverage stays intact and image bytes are shared
# by hash within each atom container.
for num, image_name in [(54,'part001_5e72807b'), (77,'part001_63353de7'), (106,'part002_1b358815')]:
    f = f'原子层/例题/{num:04d}-W.md'
    b = NOTES[f]['body']
    match = next(m for m in re.finditer(r'!\[[^\]]*\]\([^\n]+\)',b) if image_name in m.group())
    REVIEW['derived_knowledge'].append({'file': f, **piece(f, match.start(), match.end(), 'question')})

# Source-backed definitions and excerpts are linked to their complete treatment.
for f, dec in REVIEW['nodes'].items():
    if dec.get('pieces', [{}])[0].get('kind') != 'concept_formula':
        continue
    parent = NOTES[f]['meta']['defined_in_file']
    if REVIEW['nodes'][parent].get('pieces', [{}])[0].get('kind') == 'knowledge':
        REVIEW['relations'].append({'from': GROUP[parent], 'to': GROUP[f], 'type': 'references',
            'evidence': {'file': f, 'sha256': dec['sha256'], 'derived_from': NOTES[f]['meta']['derived_from'],
                         'defined_in_file': parent, 'reason': '当前来源显式记录定义出处；逐卡复核概念及完整讲解。'}})

REVIEW['link_resolutions'] = {}
for f, item in NOTES.items():
    for label in re.findall(r'\[\[([^\]]+)\]\]', item['body']):
        target = f'原子层/概念/{label}.md'
        assert target in NOTES and NOTES[target]['meta']['defined_in_file'] == f, (f, label)
        REVIEW['link_resolutions'].setdefault(f, {})[label] = {
            'target': target, 'sha256': sha256_bytes((SOURCE / target).read_bytes()),
            'reason': '定义中的术语链接指向本讲解所定义的概念卡；同名教材组织页不作为术语身份。',
            'evidence': {'defined_in_file': f, 'concept_key': NOTES[target]['meta']['atom_key']}}

def knowledge(title):
    return next(f for f, n in NOTES.items() if '/知识点/' in f and n['meta']['title'] == title)

def relation(left, right, kind, evidence_file, quote, reason):
    b = NOTES[evidence_file]['body']
    start = b.index(quote)
    REVIEW['relations'].append({'from': GROUP[left], 'to': GROUP[right], 'type': kind,
        'evidence': {'file': evidence_file, 'start': start, 'end': start+len(quote),
            'sha256': sha256_text(quote), 'quote': quote, 'reason': reason}})

for a, z, quote in [
    ('充要条件','数学定义与充要条件的关系','既是“四边形是平行四边形”的充分条件，又是必要条件'),
    ('不等关系与实数大小比较的基本事实','重要不等式','由两个实数大小关系的基本事实'),
    ('重要不等式','基本不等式','前面我们利用完全平方公式得出了一类重要不等式'),
    ('对数的概念','对数的运算性质','我们知道了对数与指数间的关系'),
    ('对数的概念','对数的换底公式','根据对数的定义'),
    ('函数的零点与方程的解','函数零点存在定理','观察函数零点所在区间'),
    ('函数零点存在定理','用二分法求方程近似解','我们已经知道，函数'),
    ('任意角的三角函数定义与定义域','同角三角函数的基本关系','三个三角函数值都是由角的终边与单位圆交点所唯一确定的'),
    ('诱导公式一','同角三角函数的基本关系','由公式一可知'),
    ('同角三角函数的基本关系','诱导公式二、三、四','前面利用圆的几何性质，得到了同角三角函数之间的基本关系'),
    ('两角差的余弦公式','两角和的余弦公式与两角和、差的正弦公式','为基础来推导其他公式'),
    ('诱导公式五、六','两角和的余弦公式与两角和、差的正弦公式','用诱导公式五（或六）可以实现正弦、余弦的互化'),
    ('两角和的余弦公式与两角和、差的正弦公式','两角和与差的正切公式','从 $C_{(\\alpha \\pm \\beta)}$ ， $S_{(\\alpha \\pm \\beta)}$ 出发'),
    ('两角和与差的正切公式','二倍角的正弦、余弦、正切公式','下面将以和（差）角公式为基础来推导倍角公式'),
    ('两角和的余弦公式与两角和、差的正弦公式','二倍角的正弦、余弦、正切公式','下面将以和（差）角公式为基础来推导倍角公式'),
]:
    f, target = knowledge(a), knowledge(z)
    relation(f, target, 'prerequisite', target, quote, '原文明示使用前项定义、性质或公式进行本项研究或推导；不是按章节顺序推断。')

for number, title, quote in [
    (3,'集合的概念','也都能组成集合吗'),
    (4,'子集与Venn图','集合 A 包含于集合 B'),
    (6,'并集','集合 C 是由所有属于集合 A 或属于集合 B 的元素组成的'),
    (7,'交集','集合 $C$ 是由所有既属于集合 $A$ 又属于集合 $B$ 的元素组成的'),
    (9,'充分条件与必要条件','哪些是真命题？哪些是假命题'),
    (12,'重要不等式','于是就有'),
    (17,'函数的单调性','下面进一步用符号语言刻画这种性质'),
    (18,'幂函数的概念','它们都是形如'),
    (31,'任意角的三角函数定义与定义域','建立一个数学模型，刻画点 P 的位置变化情况'),
]:
    f = f'原子层/情景引入/{number:04d}-S.md'
    relation(f, knowledge(title), 'motivates', f, quote, '来源的具体观察、思考或问题明确引出对应定义与性质。')

REVIEW['relation_notes'] = {
    'question_knowledge': '除单独审核关系外，题目与知识仅保留同节范围关联，不声称逐题精确考点已标注。',
    'prerequisite': '仅导入本次逐条绑定原文证据的先修关系；来源其余隐含先修未推断。',
    'source_scope': '只处理选定教材；无跨来源合并或网站发布。',
    'text_accuracy': '沿用8处既有PDF核实修正，并对当前PDF核实1处缺失子问；其余OCR按来源保留，不宣称逐字校对。'}

# Recovered parent pages omit the derived cards. In two sections their file
# names sort differently from the explicit source ranges; bind the exact
# complete projection order without changing source files or atom identities.
REVIEW['organization_orders'] = {}
for owner in ('node-toc-003', 'topic-5-5-1-cos-diff'):
    cards = [f for f, dec in REVIEW['nodes'].items()
        if dec.get('pieces', [{}])[0].get('kind') == 'concept_formula'
        and NOTES[f]['meta']['owner_key'] == owner]
    assert len(cards) == 2, (owner, cards)
    cards.sort(key=lambda f: NOTES[f]['meta']['source_range'][0])
    REVIEW['organization_orders'][owner] = {'concept_formula': {
        'groups': [GROUP[f] for f in cards],
        'reason': '派生卡片不在原组织页正文中；按卡片显式记录的原文范围恢复先后，避免按文件名排序。',
        'evidence': [{'file': f, 'sha256': REVIEW['nodes'][f]['sha256'],
            'source_range': NOTES[f]['meta']['source_range']} for f in cards]}}

if __name__ == '__main__':
    # Original authored Markdown, images and Canvas are preserved byte-for-byte.
    path = SOURCE / 'book-graph.json'
    data = json_bytes(GRAPH)
    assert not path.exists() or path.read_bytes() == data
    path.write_bytes(data)
    REVIEW['inventory_sha256'] = inventory_digest(inventory_files(SOURCE))
    REVIEW['status'] = 'passed'
    (RUN / 'review.json').write_bytes(json_bytes(REVIEW))
    print({'reviewed_atoms':len(REVIEW['nodes']), 'corrections':len(REVIEW['corrections']),
           'relations':len(REVIEW['relations']), 'question_figure_projections':len(REVIEW['derived_knowledge'])})
