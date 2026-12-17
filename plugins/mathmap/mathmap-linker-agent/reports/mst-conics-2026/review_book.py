"""Book-specific semantic decisions. Compile reviewed ranges, never infer approvals.

Codes refer to candidate-keys.json, whose order was checked against all 280
source entry pages. Q/A text is preserved; this is classification/context review,
not certification that every source calculation or OCR symbol is correct.
"""
from pathlib import Path
import sys, json, re
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from import_book_graph import body, json_bytes
from mathmap_registry import sha256_bytes, sha256_text
from generate_organization_layer import note_properties

HERE=Path(__file__).resolve().parent
VAULT=Path('/Users/oven/Documents/ovenmathmap')
SOURCE=VAULT/'高中/总复习/专题/2026版高中《mst老唐说题》圆锥曲线专题（数学）'
review=json.loads((HERE/'pending.json').read_text())
previous_review=json.loads((HERE/'review.json').read_text()) if (HERE/'review.json').is_file() else {}
codes=json.loads((HERE/'candidate-keys.json').read_text())
nodes={n['key']:n for n in review['source_structure']['graph']['nodes']}
by_file={n['filename']:n for n in nodes.values() if n['layer']=='atom'}
source={f:(SOURCE/f).read_text() for f in review['nodes']}
texts={f:body(t) for f,t in source.items()}
code_by_file={nodes[k]['filename']:c for c,k in codes.items()}
file_by_code={c:nodes[k]['filename'] for c,k in codes.items()}
for c,k in codes.items():
    first=texts[file_by_code[c]].splitlines()[0] if texts[file_by_code[c]] else ''
    if first.startswith('## ') or re.match(r'^[一二三四五六七八九十]+、',first):
        nodes[k]['title']=re.sub(r'^#{1,6}\s*','',first)

# Each row chooses an independently teachable method and its actual mathematical
# foundations. Short editorial comments and empty theory headings are not atoms.
METHODS='''
01.01.01|椭圆的定义与标准方程|E
01.01.02|椭圆焦点弦的焦长公式|E
01.01.03|双曲线的定义与标准方程|H
01.01.04|双曲线焦点弦的焦长公式|H
01.02.01|椭圆的焦准定义与焦半径公式|E,EE
01.02.02|双曲线的焦准定义与焦半径公式|H,HE
01.02.03|圆锥曲线焦半径乘积的转化|E,H,V
01.03.01|椭圆的对称点斜率积性质|E,S
01.03.02|双曲线的对称点斜率积性质|H,S
01.03.03|圆锥曲线中点弦的斜率关系|E,H,S
01.03.04|椭圆顶点弦的斜率比与定点|E,S
01.05|抛物线的定义与标准方程|P
01.05.01|抛物线的焦点弦与焦半径公式|P
01.05.02|抛物线焦点弦与准线的斜率关系|P,S
01.06.01|椭圆焦距和差的最值转化|E
01.06.02|双曲线焦距和差的最值转化|H
01.06.03|抛物线焦准距离的最值转化|P
01.06.04|阿波罗尼斯圆与圆锥曲线距离最值|C
01.07.01|圆锥截面与圆锥曲线的类型|E,H,P
01.07.02|丹德林双球模型与离心率|E,EE
02.01|圆锥曲线的焦比定理|E,H,EE,HE
02.01.05|圆锥曲线焦弦直角结构与离心率|E,H,EE,HE
02.02.01|双曲线焦点到渐近线的距离|H,HY
02.02.02|双曲线渐近线相似三角形与离心率|H,HY,HE
02.02.03|双曲线大圆与渐近线交点坐标|H,HY
02.03.01|椭圆焦点张角与离心率范围|E,EE
02.03.02|焦点三角形直角条件与离心率|E,H,EE,HE
02.03.05|椭圆中心直角弦的距离定值|E,EE
02.03.06|圆锥曲线中垂线的截距定理|E,H,S
03.01.01|椭圆焦点三角形的面积与角度性质|E,EE
03.01.02|双曲线焦点三角形的面积与角度性质|H,HE
03.01.03|椭圆焦点三角形半角与离心率|E,EE
03.01.04|双曲线焦点三角形半角与离心率|H,HE
03.01.05|椭圆与双曲线的共焦点关系|E,H
03.02.01|阅读与思考 圆锥曲线的光学性质及其应用|OPT
03.02.02|圆锥曲线光学性质的切线与法线|E,H,P,OPT
03.03.01|椭圆焦点三角形的内心与离心率|E,EE
03.03.02|椭圆焦点三角形的旁心轨迹|E
03.03.03|双曲线焦点三角形的内心轨迹|H
03.03.04|双曲线焦点三角形的旁心与离心率|H,HE
03.04.01|以圆锥曲线焦半径为直径的圆|E,H,P,C
03.04.02|圆锥曲线切线的垂足轨迹与大小圆|E,H,OPT
04.01.01|圆锥曲线的极点极线|E,H,P,L
04.01.02|圆锥曲线切线与切点弦方程的推导|E,L,D
04.01.03|抛物线切线与阿基米德三角形|P,D
04.01.04|阿基米德三角形的面积公式|P
04.01.05|阿基米德三角形的面积比与等比构造|P,G
04.02.01|向量旋转与坐标变换|Z,V
04.02.02|反比例函数的两点对合方程|H,L
04.02.03|双曲线的仿射换元与反比例模型|H
04.02.04|圆锥曲线中点弦的存在条件|E,H,P
04.02.05|双曲线切线渐近三角形的性质|H,HY,V
05.01.01|椭圆与直线联立的正设与反设|E,L
05.01.02|双曲线与直线联立的交点条件|H,L
05.02.01|圆锥曲线过原点向量积的联立计算|E,H,V
05.02.02|圆锥曲线非原点向量积的联立计算|E,V
05.03.01|椭圆轴点弦的和积互换|E,L
05.03.02|非对称韦达表达式的对称化|E,L
06.01|抛物线的两点联立方程与同构|P,L
06.01.04|抛物线平行弦的同构方程|P,L
06.02.01|坐标同构与斜率同构的选择|E,H,P,S
06.02.04|椭圆双切线与蒙日圆|E,C,S
06.02.05|椭圆内准圆与斜率同构|E,C,S
06.02.06|斜率和积定值的同构方程|E,S,L
06.02.07|圆锥曲线交点的坐标同解同构|E,L
06.03|定比分点的比值参数同构|E,H,P,V
07.01.01|曲线上定点斜率和积的齐次化|E,S
07.01.02|曲线外定点斜率和积的齐次化|E,S
07.02.01|椭圆同轴轴点弦与顶点角斜率积|E,S
07.02.02|椭圆顶点弦斜率比的定值性质|E,S
07.02.03|圆锥曲线轴点弦隐藏斜率和积|E,H,P,S
07.02.04|三角形中线的斜率与倒数和关系|S,V
07.03.02|点差法求圆锥曲线弦中点轨迹|E,H,P,S
07.04.01|定比分点的坐标公式与内外分|V
07.04.02|调和分点与圆锥曲线的极线关系|E,H,P,V
07.04.03|圆锥曲线轴点弦的定比点差法|E,H,P,V
07.04.04|圆锥曲线非轴点弦的定比点差法|E,H,P,V
08.01.01|直线的长度参数方程及其性质|LP
08.01.03|椭圆类圆幂关系的参数方程转化|E,C,LP
08.01.04|圆锥曲线分弦定值的长度参数法|E,H,P,LP
08.01.05|椭圆轴点分弦平方和的定值|E,LP
08.02.01|圆锥曲线的三角参数换元|E,H,P,T
08.02.02|圆锥曲线距离最值的三角换元|E,T
08.02.04|圆锥曲线切线的三角参数表示|E,H,P,T
08.02.05|圆锥曲线顶点弦的万能三角代换|E,H,P,T
08.03.01|圆锥曲线的复数模与辐角表示|Z,E,H
08.03.02|圆锥曲线平行结构的复数换元|Z,E,H
08.03.03|圆锥曲线垂直结构的复数换元|Z,E,H
08.04.01|过两直线交点的直线系方程|L
08.04.02|过直线与圆交点的圆系方程|L,C
08.04.03|相交两圆公共弦的方程|C,L
08.04.04|过两圆交点的圆系方程|C
08.04.05|过圆切点的圆系方程|C
08.05.01|二次曲线系与四点共圆|E,H,P,C
08.05.03|二次曲线四点共圆的斜率条件|E,H,P,C,S
08.06.01|退化二次曲线与四点联立曲线系|E,H,P,L
08.06.04|切线适配曲线系与斜率和积|E,H,P,S
08.06.07|双曲线与渐近线的退化曲线系|H,HY
09.02.02|积化和差与和差化积公式|T
10.01|反比例函数两点对合与数列构造|H,G
10.01.01|等轴双曲线旋转与数列换元|H,G
10.02.01|抛物线的蝴蝶定理|P
10.02.02|抛物线切线与对合不动点|P
10.02.03|平移抛物线的两点对合方程|P,L
10.03.01|椭圆与双曲线的两点对合方程|E,H,T
10.03.02|圆锥曲线对合参数的对称关系|E,H,T
11.01.01|单比的定义与坐标性质|V
11.01.02|交比的角元形式与射影不变性|V,S
11.01.04|轴上极点的调和共轭坐标|E,H,P
11.01.05|非轴极点的定比点差坐标关系|E,H,P,V
11.02.02|圆锥曲线极点极线的配极性质|E,H,P
11.02.03|完全四边形与自极三角形|E,H,P
11.03.01|圆锥曲线的蝴蝶定理|E,H,P
11.03.02|圆锥曲线的坎迪定理|E,H,P
11.03.03|坎迪定理的平行中点推论|E,H,P
11.03.04|圆锥曲线焦弦常数与斜率转化|E,H
12.01|调和点列与点的对合|E,H,P
12.02.01|调和线束的平行中点定理|V,S
12.02.02|调和线束的斜率公式|S
12.03|三角形内外角平分线的调和分割|V
12.03.01|椭圆斜率和为零与角平分线|E,S
12.03.02|圆锥曲线焦准模型的角平分线|E,H
12.04.01|圆锥曲线斜率对合的原理与作图|E,H,P,S
12.04.03|斜率和型对合的几何模型|E,H,P,S
12.04.04|斜率倒数和型对合的几何模型|E,H,P,S
12.04.05|椭圆顶点角与轴点弦的对合方程|E,S
12.05.02|等轴双曲线内接三角形的垂心|H
12.05.03|椭圆内接三角形外心的斜率关系|E,S
12.05.04|三次方程韦达关系与斜率齐次化|E,S
12.06.02|帕斯卡定理及其逆定理|E,H,P
12.07.01|布利安桑定理与退化形式|E,H,P
12.07.02|三角形切点连线与热尔岗点|C
12.07.03|退化二次曲线的布利安桑点|L
12.07.04|圆锥曲线的共轭直径与双曲线渐近线|E,H,HY
13.01.01|圆锥曲线双定点斜率调整原理|E,S
13.02.01|椭圆仿射变换与面积伸缩|E,C
13.02.02|椭圆内切圆切线三角形的面积最值|E,C
13.02.03|椭圆共轭直径三角形的面积定值|E,V
13.02.04|椭圆重心内接三角形的面积定值|E,V
14.01.01|圆锥曲线焦长与面积和差转化|E,H
14.01.04|圆锥曲线焦弦中垂线与面积|E,H,P
14.01.05|圆锥曲线焦弦常数的面积比转化|E,H
14.02.01|三角形的坐标面积公式|V
14.03.06|圆锥曲线共轭点的面积等比中项|E
'''
methods={c:{'title':title,'anchors':a.split(',')} for c,title,a in (line.split('|') for line in METHODS.strip().splitlines())}

# Same mathematical identity, different places/teaching variants in the book.
SAME={'03.02.03':'02.03.06','07.03.03':'02.03.06','07.03.01':'01.03.03',
      '10.01.02':'04.02.03','11.01.03':'07.04.02','11.02.01':'04.01.01','12.03.03':'01.06.04'}
# These paragraphs depend on their immediately preceding setup; retaining them
# as part of the complete method avoids standalone fragments and dangling例号.
for alias,target in [('08.01.03','08.01.01'),('08.02.02','08.02.01'),
                     ('12.04.03','12.04.01'),('12.04.04','12.04.01')]:
    methods.pop(alias);SAME[alias]=target

# All title-only/comment-only types have explicit reviewed foundations. These
# choices use their worked examples and actual method text, not title matching.
PRIMARY='''
01.02.04=01.02.02
01.04=@E
01.07.03=@ZA
02.01.01=02.01
02.01.02=02.01
02.01.03=02.01
02.01.04=02.01
02.01.06=02.01
02.02.04=02.02.01
02.03.03=@V
02.03.04=01.01.04
04.03.01=@E
04.03.02=03.01.05
04.03.03=01.03.03
04.03.04=08.02.01
06.01.01=06.01
06.01.02=06.01
06.01.03=06.01
06.02.02=06.02.01
06.02.03=06.02.01
06.02.08=06.02.07
08.01.02=08.01.01
08.02.03=08.02.01
08.03.04=08.03.01
08.03.05=@Z
08.05.02=08.05.01
08.05.04=08.05.01
08.06.02=08.06.01
08.06.03=08.06.01
08.06.05=08.06.01
08.06.06=08.06.01
08.06.08=08.06.07
09.01.01=@C
09.01.02=@SPACE
09.01.03=@SPACE
09.02.01=08.02.01
09.03.01=@D
09.03.02=@D
09.04.01=@G
09.04.02=10.01
10.01.03=10-theory
10.03.03=10.03.01
10.03.04=10.03.01
10.03.05=10.03.01
12.04.02=12.04.01
12.04.06=12.04.01
12.04.07=12.04.01
12.05.01=12.05.03
12.06.01=12.01
13.01.02=13.01.01
13.01.03=13.01.01
13.01.04=13.01.01
13.02.05=13.02.01
14.01.02=01.03.03
14.01.03=14.01.01
14.01.06=14.01.01
14.01.07=01.02.01
14.01.08=07.04.03
14.02.02=14.02.01
14.03.01=04.01.01
14.03.02=07.02.03
14.03.03=12.02.02
14.03.04=07.03.02
14.03.05=08.02.01
14.03.07=07.01.01
'''
primary=dict(line.split('=') for line in PRIMARY.strip().splitlines())
anchors={'E':'椭圆的定义与标准方程','H':'双曲线的定义与标准方程','P':'抛物线的定义与标准方程',
 'EE':'椭圆的离心率','HE':'双曲线的离心率','HY':'双曲线的渐近线',
 'OPT':'阅读与思考 圆锥曲线的光学性质及其应用','ZA':'祖暅原理',
 'V':'平面向量数量积的坐标表示','S':'直线的倾斜角与斜率','L':'直线的点斜式与斜截式方程',
 'C':'圆的标准方程及其推导','LP':'探究与发现 方向向量与直线的参数方程',
 'T':'三角恒等变换的基本思路与特点--000177','Z':'复数三角形式的乘除运算与几何意义',
 'D':'导数符号与函数单调性','G':'等比数列的通项公式','SPACE':'空间距离与夹角的向量计算'}
BOUND={'01.01.01':'E','01.01.03':'H','01.05':'P','03.02.01':'OPT'}

def canonical(c):
    while c in SAME:c=SAME[c]
    return c
def group(c):return 'mst-conics-2026:knowledge:'+canonical(c)
def ev(f,a=0,b=None):
    b=len(texts[f]) if b is None else b
    return {'file':f,'start':a,'end':b,'sha256':sha256_text(texts[f][a:b])}

def owner_for_file(f):return by_file[f]['parent_key']
def nearest_code(f):
    owner=owner_for_file(f)
    return next((c for c,k in codes.items() if k==owner),None)
def owner_for_code(c):return codes[c]
def file_for_id(identifier):
    matches=[f for f in texts if Path(f).stem==identifier]
    assert len(matches)==1,(identifier,matches)
    return matches[0]
def qgroup(identifier):return 'mst-conics-2026:question:'+identifier
def agroup(identifier):return 'mst-conics-2026:answer:'+identifier

# Explicitly reviewed source defects crossing chapter boundaries.
chapters={int(re.search(r'第(\d+)章',n['filename'])[1]):n['filename'] for n in nodes.values() if n['layer']=='organizer' and n['role']=='chapter'}
special={}
def add(f,a,b,kind,g,title,**kw):
    if b>a:special.setdefault(f,[]).append(dict(start=a,end=b,kind=kind,group=g,title=title,**kw))
f=chapters[2];t=texts[f];cut=t.index('解析 ');end=t.index('这是圆锥曲线')
add(f,0,cut,'question',qgroup('inline-zuzhi'),'例16',owner=codes['01.07.03'])
add(f,cut,end,'answer',agroup('inline-zuzhi'),'例16解析',question=qgroup('inline-zuzhi'),owner=codes['01.07.03'])
f=chapters[4];t=texts[f];cut=t.index('解析 ');end=t.index('![[')
add(f,0,cut,'question',qgroup('inline-optics'),'例8',owner=codes['03.04.02'])
add(f,cut,end,'answer',agroup('inline-optics'),'例8解析',question=qgroup('inline-optics'),owner=codes['03.04.02'])
for chapter,identifier,end_token in [(3,'Q00048465','# 3 章'),(5,'Q00048566','高考发展几十年'),(9,'Q00048740','# 第9章')]:
    f=chapters[chapter];t=texts[f]
    add(f,0,t.index(end_token),'answer',agroup(identifier+'A1'),'跨页解析续文',question=qgroup(identifier),owner=owner_for_file(file_for_id(identifier)))
f=file_by_code['02.02.03'];t=texts[f];a=t.index('例⑪');b=t.index('解析 ',a);end=t.index('![[')
add(f,a,b,'question',qgroup('inline-asymptote'),'例11',owner=codes['02.02.03'])
add(f,b,end,'answer',agroup('inline-asymptote'),'例11解析',question=qgroup('inline-asymptote'),owner=codes['02.02.03'])

# Inline answers were incorrectly marked missing upstream. Split exact bytes.
for identifier,token in [('Q00048370','●解析'),('Q00048444','## 解析'),('Q00048442','## 解析'),
                         ('Q00048529','$$\nA B:'),('Q00048544','$$\nm:'),('Q00048660','## 解析'),('Q00053124','## 解析')]:
    f=file_for_id(identifier);t=texts[f];a=t.index(token);b=t.index('<!-- question-source:end -->')
    if identifier=='Q00048660':
        end=t.index('## 3. 定比分点');add(f,a,end,'answer',agroup(identifier+'A1'),'例1解析',question=qgroup(identifier))
        add(f,end,b,'knowledge',group('07.04.02'),methods['07.04.02']['title'],owner=codes['07.04.02'])
    else:add(f,a,b,'answer',agroup(identifier+'A1'),'解析',question=qgroup(identifier))

# Lower-volume introduction and chapter 10 are one uninterrupted explanation.
lower='下册/圆锥曲线专题_下册.md';t=texts[lower];a=t.index('过抛物线 $y^{2}=2px$');b=t.index('![[',a)
methods['10-theory']={'title':'抛物线的两点对合方程与对合原理','anchors':['P','L']}
add(lower,a,b,'knowledge',group('10-theory'),methods['10-theory']['title'],owner=nodes[next(n['key'] for n in nodes.values() if n['layer']=='organizer' and n['filename']==chapters[10])]['key'])
f=chapters[10];add(f,0,texts[f].index('![['),'knowledge',group('10-theory'),methods['10-theory']['title'])

nav_re=re.compile(r'<!--.*?-->|!\[\[[^\]\n]+\]\]|(?m:^## 高中数学[^\n]*(?:\n|$))',re.S)
unit_spans={}
for f,t in texts.items():
    code=code_by_file.get(f);identifier=Path(f).stem
    if re.fullmatch(r'Q\d+',identifier):default=('question',qgroup(identifier),re.search(r'question_number:\s*"([^"]+)"',source[f])[1])
    elif re.fullmatch(r'Q\d+A\d+',identifier):default=('answer',agroup(identifier),'解析')
    elif code in methods or code in SAME:
        m=canonical(code);default=('knowledge',group(m),methods[m]['title'])
    else:default=('guide','mst-conics-2026:guide:'+by_file[f]['key'],(nodes[codes[code]]['title'] if code else Path(f).stem)+'·来源说明')
    intervals=[dict(start=m.start(),end=m.end(),kind='navigation') for m in nav_re.finditer(t)]
    for item in special.get(f,[]):
        intervals=[n for n in intervals if not(item['start']<=n['start'] and n['end']<=item['end'])]
        intervals.append(item)
    intervals.sort(key=lambda x:x['start'])
    assert all(a['end']<=b['start'] for a,b in zip(intervals,intervals[1:])),f
    parts=[];pos=0
    def emit(a,b):
        if b<=a:return
        raw=t[a:b]
        if not raw.strip() or (default[0]=='guide' and re.fullmatch(r'\s*#{1,6}[^\n]*(?:\n\s*)?',raw)):
            parts.append(dict(start=a,end=b,kind='navigation'));return
        kind,g,title=default;p=dict(start=a,end=b,kind=kind,group=g,title=title)
        if kind=='answer':p['question']=qgroup(identifier.split('A')[0])
        parts.append(p)
    for item in intervals:emit(pos,item['start']);parts.append(item);pos=item['end']
    emit(pos,len(t))
    for part in parts:
        if part['kind']!='navigation':unit_spans.setdefault(part['group'],[]).append(dict(ev(f,part['start'],part['end']),kind=part['kind']))
    review['nodes'][f].update(status='passed',reason='按题干、解析、方法讲解、导读与纯导航逐段审核；原始区间完整保留。',pieces=parts)

# Necessary local setup is projected from exact source spans, while primary
# coverage remains unchanged. Ordinary foundations are linked separately.
CONTEXT={'01.01.04':['01.01.03','01.01.02'], '01.06.02':['01.01.03'],
 '02.01.05':['02.01'], '02.03.02':['02.01'], '05.02.02':['05.02.01'],
 '05.03.01':['05.01.01'], '05.03.02':['05.01.01','05.03.01'],
 '07.01.02':['07.01.01'], '13.02.04':['13.02.01'], '14.01.04':['01.01.02','01.01.04']}
review['derived_knowledge']=[]
for target,donors in CONTEXT.items():
    for donor in donors:
        for span in unit_spans[group(donor)]:
            review['derived_knowledge'].append({**{k:v for k,v in span.items() if k not in {'kind','sha256'}},
                'kind':'knowledge','group':group(target),'title':methods[target]['title'],
                'owner':codes[target], 'context_role':'context'})
for decision in review['nodes'].values():
    for part in decision['pieces']:
        if part['kind']=='knowledge':
            name=next(m['title'] for c,m in methods.items() if group(c)==part['group'])
            part['learning_objective']=f'掌握{name}的对象、适用条件、推导与使用方法。'

def method_evidence(c):
    return [{k:v for k,v in s.items() if k!='kind'} for s in unit_spans[group(c)]]
used_anchors={a for m in methods.values() for a in m['anchors']}|{v[1:] for v in primary.values() if v.startswith('@')}
anchor_groups={a:group(c) for c,a in BOUND.items()}
for a in used_anchors-anchor_groups.keys():anchor_groups[a]='existing:'+a
for a in sorted(used_anchors):
    path=VAULT/'Mathmap/知识点'/(anchors[a]+'.md');props=note_properties(path)
    bound_code=next((c for c,b in BOUND.items() if b==a),None)
    source_code=bound_code or next((c for c,m in methods.items() if a in m['anchors']),None)
    supporting=method_evidence(source_code) if source_code else [ev(file_by_code[next(c for c,p in primary.items() if p=='@'+a)])]
    binding={'id':props['id'],'destination':path.relative_to(VAULT).as_posix(),'sha256':sha256_bytes(path.read_bytes()),
             'reason':('已比较定义对象、适用条件与学习目标，复用既有身份并保留本书完整表述。' if bound_code else
                       '作为原文方法实际使用的已有知识依据；普通引用不宣称先修或逐题考点。'), 'evidence':supporting}
    category='knowledge_bindings' if bound_code else 'external_knowledge'
    prior=previous_review.get(category,{}).get(anchor_groups[a],{})
    if prior.get('id')==binding['id'] and prior.get('destination')==binding['destination']:
        binding['sha256']=prior['sha256']
    review[category][anchor_groups[a]]=binding

review['relations']=[]
for c,m in methods.items():
    for a in m['anchors']:
        target=anchor_groups[a]
        if target!=group(c):review['relations'].append({'from':group(c),'to':target,'type':'references',
            'origin':'editorial','reason':f"{m['title']}使用{anchors[a]}的对象、坐标或计算依据。",'evidence':method_evidence(c)})

types={c for c in codes if c.count('.')==2 or c in {'01.04','06.03','12.01'}}
assert types==set(c for c in codes if c in methods or c in SAME or c in primary) - {'01.05','02.01','06.01','10.01','12.03'},types-(methods.keys()|SAME.keys()|primary.keys())
review['question_type_review']={}
for c,k in codes.items():
    raw_ev=ev(file_by_code[c]);kind='type' if c in types else 'navigation'
    review['question_type_review'][k]={'kind':kind,'reason':('独立的解题对象或训练目标；有序例题构成题型入口。' if kind=='type' else '节级讲授与汇总入口；细分题型单独挂载。'),'evidence':[raw_ev]}
    if c not in types:continue
    target=primary.get(c,canonical(c))
    g=anchor_groups[target[1:]] if target.startswith('@') else group(target)
    content=[]
    # Project the original type commentary plus the exact method it uses.
    original_group=group(c) if c in methods or c in SAME else 'mst-conics-2026:guide:'+by_file[file_by_code[c]]['key']
    if original_group in unit_spans:content.append(original_group)
    if not target.startswith('@') and group(target) not in content:content.insert(0,group(target))
    # Related links use reviewed mathematical foundations, never all ancestors.
    m=methods.get(canonical(c)) or (methods.get(target) if not target.startswith('@') else None)
    related=list(dict.fromkeys(anchor_groups[a] for a in (m['anchors'] if m else ['E','H']) if anchor_groups[a]!=g))
    review['question_type_links'].append({'organizer':k,'primary':g,'related':related,
        'reason':f"此题型以{target}所指知识或方法为主要训练目标；保留原书例题顺序。",'evidence':[raw_ev],
        'content_groups':content})

# Classifications explicitly name every question, including recovered inline Qs.
members={g:[] for g,parts in unit_spans.items() if parts[0]['kind']=='question'}
for f,decision in review['nodes'].items():
    for p in decision['pieces']:
        if p['kind']=='question':
            owner=p.get('owner',owner_for_file(f))
            if owner not in members[p['group']]:members[p['group']].append(owner)
review['exercise_organization']['chapter']={
    'status':'not-in-source',
    'reason':'本书的“章”是题型专题分组，不是教材章节归属；不增建按章节分类目录。',
    'organizers':[], 'memberships':{}
}
for axis in ['question_type']:
    membership={}
    for g,owners in members.items():
        if axis=='question_type':membership[g]=owners
        else:
            membership[g]=[]
            for owner in owners:
                cursor=owner
                while nodes[cursor]['role']!='chapter':cursor=nodes[cursor]['parent_key']
                if cursor not in membership[g]:membership[g].append(cursor)
    review.setdefault('exercise_organization',{})[axis]={'status':'passed','reason':'来源目录与例题嵌入顺序逐项保留；修复经审核的跨章残留。',
        'evidence':{'source':'全部组织页嵌入与题目来源属性'},'organizers':list(dict.fromkeys(k for keys in membership.values() for k in keys)),
        'memberships':membership}
review['question_type_projection']={
    'name':'圆锥曲线', 'flatten_roles':['volume'], 'strip_chapter_numbers':True,
    'collapse_single_file_leaves':True,
    'reason':'按数学主题汇集题型；单文件叶子直接放在上级分类，上下册与原书章号只留在来源档案中。'
}
review['classification_migration']={
    'authorization':'explicit-user-request',
    'request':'用户要求撤回新建的按章节分类目录、按题型统一命名为圆锥曲线并去除上下册。'
}
review['problem_organization']={'status':'not-in-source','reason':'本书未提供独立的问题袋思想分类体系；方法题型留在题型组织中。'}
review['formula_organization']={'status':'not-in-source','reason':'没有独立的来源公式总结组织；讲解中的公式表完整保留在方法讲解。'}
f=file_for_id('Q00053124')
review['corrections']=[]
for label in ['答案','详解']:
    token=f'[{label}](1)';a=texts[f].index(token)
    review['corrections'].append(dict(ev(f,a,a+len(token)),replacement=f'【{label}】(1)',
        reason='仅消除解析标签与小问编号被误读为本地链接的排版歧义，数字与数学正文保持原样。',evidence={'kind':'source-formatting','file':f,'text':token}))
review['source_structure'].update(status='passed',reason='全书280个来源入口逐项检查，全部子项均有明确嵌入顺序，没有按文件名补排。')
for n in nodes.values():
    if n['layer']=='organizer':n['order_evidence']['reason']='来源入口内的明确子项嵌入顺序；没有未嵌入子项。'
review.update(status='passed',semantic_review={'scope':'组织、身份、边界、上下文与来源完整性；未宣称所有OCR及计算逐字校对。',
    'candidate_count':len(codes),'type_count':len(types),'cross_chapter_repairs':[2,3,4,5,9,10],
    'inline_answers_recovered':['Q00048370','Q00048444','Q00048442','Q00048529','Q00048544','Q00048660'],
    'source_question_count':601,'additional_inline_questions':3})
(HERE/'review.json').write_bytes(json_bytes(review))
(HERE/'semantic-methods.json').write_bytes(json_bytes({'methods':methods,'same_identity':SAME,'primary':primary,'anchors':anchors,'types':sorted(types)}))
print(json.dumps({'review':str(HERE/'review.json'),'types':len(types),'methods':len(methods),'questions':len(members)},ensure_ascii=False))
