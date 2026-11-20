"""Explicit semantic decisions for the four selected sources, not Agent defaults."""
from pathlib import Path
import json,re,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import body,json_bytes
from build_drafts import BOOKS,V,OUT

# Each row is a reviewed complete instructional objective; source fragments in a
# row are joined by source order. Pure unsolved prompts remain separate problems.
UNITS={
'rja-required-2':{
'平面向量的加法与运算律':'acf3ab51 224fe943 079e70da 028c040d',
'平面向量的减法与相反向量':'fe79f85f 4e4740d1',
'平面向量的数乘运算与共线条件':'c0c18adb eb67b83b',
'平面向量的数量积与性质':'70ee5da8 d85b52b1 79b9beeb',
'平面向量基本定理及其证明':'4072461f 384b781a',
'平面向量的正交分解与坐标表示':'4410cd50',
'平面向量加减运算的坐标表示':'e91eb17e 63870498',
'平面向量数乘的坐标表示与共线判定':'7d0b7672 90cd9a53',
'平面向量数量积的坐标表示':'b5fd2385',
'余弦定理与正弦定理':'a19ea813 4621a2f1 4f272f9d f5ae33ff',
'复数的概念与数系扩充':'b897222a cfb53be1 3626c3b7 25e4391a 6a69d75d',
'复数的几何意义':'cb223b11 2e9f5b95 2469c2e1',
'复数的加减运算与几何意义':'b3dc3655 a8a3caa8 6c341e42',
'复数的乘除运算':'4c2a2ea5 8e62712c',
'复数的三角表示式':'38b4d3cb 7b76e179 1ad2e647',
'复数三角形式的乘除运算与几何意义':'ff39edba 70230d5f f004acef 0a17a0d3',
'棱柱的结构特征':'776f4591',
'圆柱圆锥圆台与球的结构特征':'651a63fa',
'立体图形的直观图与斜二测画法':'0b22a1f6',
'平面的表示与基本性质':'45cbb7a7 b94fd424 f175c8e4',
'空间直线的平行关系与等角定理':'a0636fbe b727f32e',
'直线与平面平行的判定':'f467914d fc6c2fda',
'平面与平面平行的判定及性质':'b5a6f79d',
'空间直线垂直与异面直线所成角':'163e94a3 05b1057d',
'直线与平面垂直的判定及性质':'cc971e90 e318a535 54c2bcad ab32eb84',
'平面与平面垂直的判定及性质':'7b218f93 b5ec41f8 31480229',
'简单随机抽样的概念与特征':'9f9000ad 62d44ce5 7ef5108b',
'分层随机抽样与总体均值估计':'6d3e7e1d ff13cee1',
'总体取值规律与频率分布直方图':'1800d039 05046a18',
'总体集中趋势的估计':'762843ad 9bff51de 817e40c4',
'总体离散程度的估计':'c66ecc63',
'有限样本空间与随机事件':'40d90572 ade948c2',
'随机事件的关系与运算':'484a0a2d 7bf41018',
'古典概型与概率计算':'cffdf0d6 461855a4',
'概率的基本性质':'097d9ab9 2412a316 66e5bdce c0b0dcf2 16b8be1c',
'事件的相互独立性':'8e41faed 3d91c886 4bc45864',
'频率的稳定性与概率估计':'832b1ef3 85835ea5 5311b0b5 6b1af59d',
},
'rja-selective-1':{
'空间向量的线性运算与运算律':'f9726a60 d0e58775 4a59c221',
'空间向量的数量积运算':'4e327374 648cb91d',
'空间向量基本定理及其证明':'7b361aad',
'空间直角坐标系与点的坐标':'a8bb26b3 5cd3c491',
'空间向量运算的坐标表示':'89a482ec d9cfc240',
'空间直线与平面平行垂直的向量判定':'a03209b6 7b633bff 9f2e71f6',
'空间距离与夹角的向量计算':'2b35ac21 082b3d29',
'直线的倾斜角与斜率':'2fc0d2e8 84ea4677 ac0f7535 1ac2ff7e',
'两条直线平行与垂直的斜率判定':'eb7b1df4',
'直线的点斜式与斜截式方程':'54631ff7',
'直线的两点式与截距式方程':'90469b66',
'直线的一般式方程':'57e6951a',
'两条直线的交点坐标':'f5519087',
'平面两点间的距离公式及其推导':'239fe3f7',
'点到直线距离公式的代数推导':'007be1ac d1b87d06',
'点到直线距离公式的向量推导':'8b03dbd4 3c77d3c8',
'圆的标准方程及其推导':'cba1faac',
'圆的一般方程与成立条件':'efc7693e 28b94db3',
'椭圆的定义与标准方程':'04f76d0d 1ee07dfb c5f0ad2e eb5359fd',
'椭圆的范围对称性与顶点':'ee93b2e6 6549ec53 5d8327de a4cad29f',
'椭圆的离心率':'8886edb9',
'双曲线的定义与标准方程':'f7054d87 927e0e89 f5da24c8',
'双曲线的渐近线':'d178ab6e',
'抛物线的定义与标准方程':'d5f1153d 363144e1 4d0c6d5f',
},
'rja-selective-2':{},
'rja-selective-3':{
'分类加法计数原理':'ab4d51a7 b8e8ebbb',
'分步乘法计数原理':'1a6db569 7d810507',
'排列的概念与实际背景':'25e948fc ef9db9d9',
'排列数公式及其推导':'922c4909 94351df6',
'排列数公式的阶乘表示':'c0dbe79f',
'组合的概念':'ee93e51b',
'排列与组合的联系和区别':'4498c351',
'组合数公式及其推导':'b5e211a5 9e736f5e',
'二项式定理及其计数推导':'98894e62 ec70d528',
'二项式系数与杨辉三角':'ced2128d',
'杨辉三角的历史与结构':'bb8ae728',
'条件概率的概念与计算':'1dc735e5',
'独立事件与条件概率':'65aaa553',
'概率的乘法公式':'a00909a6',
'全概率公式及其应用':'341af7a5',
'随机变量与离散型分布列':'72dd12c0 57c69a68',
'离散型随机变量的均值':'3c402880',
'随机变量均值的统计含义':'1fb67bcb',
'随机变量均值的线性运算法则':'29a7ecd7',
'离散型随机变量的方差':'2ca000aa',
'方差的平移与伸缩规律':'a3fbda2d',
'伯努利试验与n重伯努利试验':'3394da2d',
'二项分布的概率公式':'fc4c6285 98866bfb',
'二项分布的均值与方差':'77c7c3de',
'超几何分布的概念与分布列':'d8f033e8 7dc7e5ff',
'超几何分布的均值':'130c2893',
'正态分布与正态曲线':'7c48a5f0',
'正态曲线的基本性质':'bddb83d3',
'正态分布参数与标准差区间概率':'272e093c',
'变量的相关关系':'b045f5f1',
'正相关与负相关的散点图特征':'65b6f85b',
'线性相关与非线性相关':'899253be',
'样本相关系数的构造与定义':'5c3337a5 b351d996 c71e4bb5',
'样本相关系数的性质与解释':'f5f34c0b',
'一元线性回归模型与随机误差':'39a314bd eee6fd9a ae9c090b',
'一元线性回归参数的最小二乘估计':'e540a3a8 a37410ea',
'回归预测与残差分析':'17d65188 e5f4bc4c',
}}

for sid,name in BOOKS:
 source=V/'高中/课本'/name;graph=json.loads((source/'book-graph.json').read_text());nodes={n['key']:n for n in graph['nodes']};atoms=[n for n in nodes.values() if n['layer']=='atom'];short={n['key'][-8:]:n['key'] for n in atoms};D={}
 def setd(code,**fields):
  key=short.get(code,code);D.setdefault(key,{}).update(fields);return key
 for title,codes in UNITS[sid].items():
  codes=codes.split();first=short[codes[0]]
  for code in codes:setd(code,kind='knowledge',title=title,group=first,reason='复核当前正文：这些原文片段共同界定同一对象并包含定义、条件、推导及结论；完整教学讲解不误作未解问题。')
 # Chapter reviews and implementation instructions are source guides, not empty
 # knowledge points or invented formula-summary hierarchies.
 for n in atoms:
  t=body((source/n['filename']).read_text());title=n['title'];key=n['key']
  if n['category']=='knowledge' and (re.search(r'第[一二三四五六七八九十]+章.*(?:小结|回顾)',title) or '研究报告' in title or '数学建模活动' in title or title in ['一、主题','二、实施建议','三、参考选题','一、问题背景分析','三、模型的应用','组建合作团队','开展研究活动','撰写研究报告','交流展示','标题','主体','结尾','二、任务与要求','一、背景与数据'] or '文献阅读与数学写作' in title):setd(key,kind='guide',reason='教材章末回顾、实施说明或报告模板，保留在本来源教材说明中，不冒充独立知识或公式总结。')
  if n['category']=='concept':
   # Most upstream derived cards are excerpts (including broken headings and
   # worked-example commentary). Retain non-independent extracts at full origin.
   mother=n.get('derived_from_key')
   if mother:setd(key,alias_to=mother,reason='对照全文确认是母教学单元的派生摘录，保留原文及新增表述，不把截断摘录另造概念身份。')
  if n['category']=='worked-example':
   if t.startswith('例 10 表明'):setd(key,kind='knowledge',title='抽样方法对样本空间与代表性的影响',reason='这是前例的比较点评与抽样结论，不是新的例题。')
   elif t.startswith('例 1 求条件概率用了'):setd(key,kind='knowledge',title='条件概率的样本空间解释与性质',reason='比较前例两种解法并给出条件概率性质，属于完整讲解而非新题。')
   elif t.startswith('例 5 中 $P(A_'):setd(key,kind='knowledge',title='先验概率与后验概率的解释',reason='这是前例的概率含义与决策点评，不是新题。')
   elif t.startswith('例 1 和例 2 都是'):setd(key,kind='knowledge',title='样本频率比较与独立性检验的差异',reason='这是两道前例的统计推断比较与结论，不另造新题。')
   m=re.search(r'(?m)^解法\s*1[：:]',t)
   if m:setd(key,answer_start=m.start(),other_answers=[x.start() for x in re.finditer(r'(?m)^解法\s*[2-9][：:]',t)])
 # Explicit source boundaries with an OCR solution label inside a display formula.
 if sid=='rja-required-2':
  for code in ['10edcfc3','b25359a9']:
   key=short[code];t=body((source/nodes[key]['filename']).read_text());setd(key,answer_start=t.index('$$'),reason='原文解答从此展示公式开始，OCR把“解”并入公式标签；保留公式字节，不据数学猜测校改。')
  setd('4f16de35',title='直线与平面平行的性质定理')
  setd('2c4b46ea',kind='guide');setd('c4fdae6d',kind='guide')
  setd('0db0a3d2',kind='guide')
  for code in ['67f2f736','3f94bd4b','85368e4d','c17e9e46','c9019fe0','00516830','35be81b6','096f6d0f','d04cd95a','612bcf71','ba3d1407']:
   setd(code,kind='guide',reason='正文仅交代本节研究范围、操作安排或过渡，不把小节导语单独作为知识原子。')
  setd('51f1bf68',title='用计算器生成随机数');setd('a8e4eea0',title='用电子表格生成随机数');setd('f4fd3880',title='用R软件生成随机数')
  setd('f2669bf3',title='R软件生成随机数');setd('326f9313',title='用R软件sample函数进行随机抽样');setd('397e13d7',title='频率分布直方图分组中的极差计算');setd('1f6afdff',title='频率分布直方图的组距与组数');setd('439c5d71',title='频率分布直方图的数据分组');setd('fdc9305a',title='频率分布表的编制');setd('9ef056cc',title='频率分布直方图的绘制');setd('ab6ceb49',title='电子表格中的统计量计算');setd('855d4103',title='R软件中的统计量计算');setd('a3403350',title='电子表格中的随机抽样')
 if sid=='rja-selective-1':
  setd('b5960ca3',title='思考-从椭圆标准方程推导焦点准线距离比');setd('277e722a',title='双曲线渐近线方程的证明')
  setd('9f70a790',kind='guide',title='利用方程研究曲线范围');setd('4c18775b',kind='guide',title='利用特殊点确定曲线位置')
  for code,title in [('5b035c3f','双曲线的范围'),('53853d9b','双曲线的对称性'),('cd9d002a','双曲线的顶点与实虚轴'),('9f885c00','双曲线的离心率'),('568f583f','抛物线的范围'),('f14347b3','抛物线的对称性'),('377779c6','抛物线的顶点'),('152a452b','抛物线的离心率')]:setd(code,title=title)
 if sid=='rja-selective-2':
  setd('dd2e1c153e1c2c2e',kind='guide')
  setd('0abb9e4fc5634248',kind='guide',reason='微积分历史说明，没有独立数学问题，作为教材阅读说明保留。')
 if sid=='rja-selective-3':
  for code,title in [('d05c17d9','二项式系数的对称性'),('f7b48737','二项式系数的增减性与最大值'),('47e1809b','各二项式系数的和'),('269576ec','杨辉三角的性质'),('112068a4','杨辉三角的应用'),('4aad0630','用GeoGebra计算二项分布概率'),('bb1e9f65','用GeoGebra计算超几何分布概率'),('f87f6a45','用GeoGebra计算正态分布概率')]:setd(code,title=title)
  for code in ['b178d778','d128ecf2','1243ac4c','57227c8a']:setd(code,kind='guide',reason='这是后续知识的研究任务或软件操作引导，不把导语当作知识定义。')
  for code in ['1e13922e','4c3a3784','06325bcd','7d5a01a0','19b9f6e2','c1931325']:setd(code,kind='knowledge',title='用汽车流量预测PM2.5浓度的统计建模',group=short['1e13922e'],reason='同一统计建模实例的输入、回归输出、诊断与应用连续说明，合并保留变量和样本背景。')
 (OUT/sid/'decisions.json').write_bytes(json_bytes(D));print(sid,len(D))
