# -*- coding: utf-8 -*-
from pathlib import Path
import json,sys,re
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import body,json_bytes
from build_drafts import BOOKS,V,OUT
P_NAMES={
'rja-required-2':{'b67438de':'思考-向量差的几何表示与减法运算律','e84494c7':'探究-用向量求线段中点坐标','91376a75':'探究-力的分解中分力与夹角的关系','6cfead42':'思考-共轭复数对应点的位置关系','89025694':'探究-复数减法的几何意义','f1f4839a':'思考-复数四则运算法则与数系扩充','a6c2d796':'探究-复数除法的几何意义','6f74dba3':'思考-棱柱棱锥棱台体积公式的联系','89639322':'思考-圆柱圆锥圆台表面积公式的联系','3b044748':'思考-柱体锥体台体体积公式的统一','c675483a':'思考-由球的表面积推求体积','44fb79a8':'观察-长方体中点线面的位置关系','ed252343':'探究-长方体中的异面直线','e766c297':'思考-线面垂直判定中相交条件的必要性','bee1df09':'探究-电视节目收视率的抽样方案','15c7ff62':'思考-随机猜测多选题答案的正确概率','c377f8aa':'思考-两枚骰子是否需要区分标记','4eb29d4a':'思考-合并样本点后概率计算的变化'},
'rja-selective-1':{'7ac9ef1d':'思考-用一次函数解释斜截式方程','cf1bf95d':'探究-直线一般式系数与坐标轴位置关系','1e280fd0':'思考-斜率法与方程组法判断直线位置关系','51238e82':'思考-用坐标构造直角三角形求距离','f6b2a35b':'思考-坐标法与向量法证明几何命题','56435d05':'思考-选择坐标系对几何证明的影响','eb8fc05c':'思考-点到直线距离公式两种推导的比较','96a2b86d':'思考-两条平行直线间的距离','d818d260':'探究-点在圆内外的代数条件','e234d02b':'思考-圆的标准方程与一般方程的特点','5a1038ff':'思考-用方程判断直线与圆的位置关系','3459f37a':'思考-直线与圆位置关系两种解法的比较','da115e2b':'思考-用方程判断圆与圆的位置关系','99918e46':'思考-两圆方程消元后判别式为零的含义','89de1264':'思考-通过拉伸圆得到椭圆','946e82f8':'探究-动点连线斜率乘积与双曲线轨迹','e98507f6':'思考-双曲线几何性质的研究内容','c49f460c':'思考-双曲线离心率与渐近线斜率','311ab0d6':'思考-二次函数图像的焦点与准线','11900c60':'思考-抛物线几何性质的研究内容','d81db37f':'思考-由对称轴及过点条件确定抛物线'},
'rja-selective-2':{},
'rja-selective-3':{'e17d5513':'探究-分类加法计数原理向三类方案推广','ea53a99e':'探究-分步乘法计数原理向三个步骤推广','d56a4a78':'思考-选车与分配车辆中的排列组合','f95addf3':'思考-相同元素的排列与组合的对应关系','c31dabfc':'思考-组合数不同公式与对称结果','a3c09d25':'探究-二项式系数表中的分布规律','d9359774':'探究-不同阶二项式系数图像的共同规律','c5ada640':'思考-辨别n重伯努利试验及成功概率','438a303d':'思考-比较样本优秀率得出结论的可靠性','8459fad5':'观察-调换列联表行列后统计量的变化','a48e0a27':'思考-独立性检验与反证法的联系和区别'}}
CONCEPTS={
'rja-required-2':{'2dab451a':'向量与数量','3019e6f5':'棣莫弗定理','98dd6453':'空间几何体','7dd3e3a5':'棱锥','a72f6b34':'棱柱棱锥棱台的体积公式'},
'rja-selective-1':{'f66d9e60':'n维向量与向量空间','67abebdd':'两条平行直线间的距离','4a82aa57':'双曲线的离心率','ff5bd358':'抛物线的离心率'},
'rja-selective-2':{'e17cb956':'数列的单调性','5fd25cf7':'数列的通项公式','05439fd9':'等差数列与公差','03302e30':'等差中项','925ddd61':'等比数列与公比','ff161c9e':'等比中项','726af7d7':'数学归纳法','75fc8649':'曲线的切线','28d6289d':'基本初等函数的导数公式','07985fe1':'函数和与差的求导法则'},
'rja-selective-3':{'c7b7a445':'n元集合的子集个数','ab6ed8a3':'组合数的两个性质'}}
for sid,name in BOOKS:
 source=V/'高中/课本'/name;graph=json.loads((source/'book-graph.json').read_text());nodes={n['key']:n for n in graph['nodes']};atoms=[n for n in nodes.values() if n['layer']=='atom'];short={n['key'][-8:]:n['key'] for n in atoms};D=json.loads((OUT/sid/'decisions.json').read_text());texts={k:body((source/n['filename']).read_text()) for k,n in nodes.items() if n['layer']=='atom'}
 def setd(code,**fields):
  key=short.get(code,code);D.setdefault(key,{}).update(fields);return key
 def unit(title,codes):
  codes=codes.split();anchor=D.get(short[codes[0]],{}).get('group',short[codes[0]])
  for k,dec in D.items():
   if dec.get('group')==anchor:dec['title']=title
  for code in codes:setd(code,kind='knowledge',title=title,group=anchor,reason='按完整学习目标复核：同一对象的必要背景、定义、条件与推理在这些连续源片段中闭合。')
 for code,title in P_NAMES[sid].items():setd(code,title=title)
 for code,title in CONCEPTS[sid].items():setd(code,alias_to=None,kind='concept_formula',title=title,reason='逐项复核当前摘录，含可独立表达的概念定义或公式及其条件；与完整教学讲解区分为概念身份。')
 if sid=='rja-required-2':
  unit('平面向量的加法与运算律','acf3ab51 9a3d8860');unit('复数的三角表示式','38b4d3cb cfb38e28')
  setd('29326b53',kind='guide')
  # This numbered paragraph is the continuation of example 10's solution.
  key=short['f5a7e403'];t=texts[key]
  prev=max((n for n in atoms if n['category']=='worked-example' and n['source_range'][0]<nodes[key]['source_range'][0]),key=lambda n:n['source_range'][0])
  setd(key,kind='answer',pieces=[{'start':0,'end':len(t),'group':f'{sid}:{prev["key"]}:answer:1','kind':'answer','title':'不同抽样方式下的概率计算解析','question':f'{sid}:{prev["key"]}'}],reason='该（1）段继续前一例题的三种抽样计算，归并同一解析，避免孤立解答冒充知识。')
 if sid=='rja-selective-1':
  unit('空间向量的概念与线性运算','f9726a60 f72822d2');unit('空间向量的数量积运算','4e327374 7d271f49');unit('空间直角坐标系与点的坐标','a8bb26b3 19de6c3c');unit('直线的点斜式与斜截式方程','54631ff7 63e07939');unit('直线的倾斜角与斜率','2fc0d2e8 87179a09');unit('直线的一般式方程','57e6951a 5f5382d7')
  unit('空间向量基本定理及其证明','7b361aad 27687f67');unit('空间直线与平面平行垂直的向量判定','a03209b6 10c1290d');unit('空间距离与夹角的向量计算','2b35ac21 a804fcd8');unit('圆的标准方程及其推导','cba1faac 0af1b085');unit('平面两点间的距离公式及其推导','239fe3f7 0e723f60')
  for code in ['937b49d0','a34f5453','bfe47e4c','de5f7ae0','7dc82e50','8db1b056','941df114']:setd(code,kind='guide',reason='该短段仅回顾已有概念并引出后续研究；定义和推导归入对应完整教学单元。')
 if sid=='rja-selective-2':
  unit('数列的函数观点','75fb63e5 6f6670b2');unit('数列的表示与单调性','070bd7b5 166706c2');setd('45dee78c',kind='guide');setd('f446f51c',kind='guide');setd('34d964b4',kind='guide');setd('9880fd1e',kind='guide')
  projections=[]
  pairs=[('a6c84aaf','9fd53a98'),('5bd443cd','c333cd61'),('277c9ab1','8750c754'),('b7b077c5','669484d1'),('793c367b','340e6aa4'),('280aa6f2','6532bb7d'),('5279a36d','e6ee7b92')]
  for src,target in pairs:
   projections.append({'key':short[src],'target':short[target],'kind':'knowledge','reason':'本讲解使用此处定义的对象、公式、数列表或局部记号，补齐准确源范围以独立阅读。'})
  D['_projections']=projections
  # Only these content-checked prompts are used as direct motivation evidence.
  D['_relations']=[{'from':short[s],'to':short[t],'type':'motivates','evidence':{'source_file':nodes[short[s]]['filename'],'reason':'问题直接要求研究后续教学单元给出定义、公式或推导的同一数学对象。'}} for s,t in [('1eada3ce','6c2e4ef0'),('fbb29e54','5a56e628'),('49a31151','aa2aaed5'),('520b5dd9','17fda740'),('a2100d62','f7caedfd'),('5d7f7818','1bcfecb2')]]
 if sid=='rja-selective-3':
  unit('分类变量的概念与列联表','3cfb70e0 36f73a9e');unit('独立性检验的思想与卡方统计量','7122ba51 cc785c72');unit('用汽车流量预测PM2.5浓度的统计建模','1e13922e 1a5c59e4 12c6fa48 c2aac2f4')
 # Explicitly separate the numbered review questions in chapter review notes.
 for n in atoms:
  if n['category']!='knowledge' or not re.search(r'第[一二三四五六七八九十]+章.*(?:小结|回顾)',n['title']):continue
  t=texts[n['key']];starts=list(re.finditer(r'(?m)^([0-9]+)[.．、]\s*',t))
  if not starts:continue
  pieces=[{'start':0,'end':starts[0].start(),'group':n['key'],'kind':'guide','title':n['title']}]
  for i,m in enumerate(starts):pieces.append({'start':m.start(),'end':starts[i+1].start() if i+1<len(starts) else len(t),'group':f'{sid}:{n["key"]}:review-question:{m[1]}','kind':'question','title':n['title']+'·回顾问题'+m[1]})
  setd(n['key'],pieces=pieces,reason='章末导读与逐条编号的复习问题分别保留；连续小问不拆，原文主覆盖不遗漏。')
 (OUT/sid/'decisions.json').write_bytes(json_bytes(D))
