# -*- coding: utf-8 -*-
from pathlib import Path
import json,sys,re,collections
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import body,json_bytes,BookImport
from mathmap_registry import sha256_bytes
from build_drafts import BOOKS,V,OUT
EDGES={
'rja-required-2':[
('平面向量的加法与运算律','平面向量的减法与相反向量'),('平面向量的加法与运算律','平面向量的数乘运算与共线条件'),('平面向量基本定理及其证明','平面向量的正交分解与坐标表示'),('平面向量的正交分解与坐标表示','平面向量加减运算的坐标表示'),('平面向量的正交分解与坐标表示','平面向量数乘的坐标表示与共线判定'),('平面向量的数量积与性质','平面向量数量积的坐标表示'),('平面向量的正交分解与坐标表示','平面向量数量积的坐标表示'),('平面向量的数量积与性质','余弦定理与正弦定理'),('复数的概念与数系扩充','复数的几何意义'),('复数的概念与数系扩充','复数的乘除运算'),('复数的几何意义','复数的三角表示式'),('复数的三角表示式','复数三角形式的乘除运算与几何意义'),('平面的表示与基本性质','直线与平面平行的判定'),('直线与平面平行的判定','平面与平面平行的判定及性质'),('直线与平面垂直的判定及性质','平面与平面垂直的判定及性质'),('简单随机抽样的概念与特征','分层随机抽样与总体均值估计'),('总体集中趋势的估计','总体离散程度的估计'),('有限样本空间与随机事件','随机事件的关系与运算'),('有限样本空间与随机事件','古典概型与概率计算'),('概率的基本性质','事件的相互独立性')],
'rja-selective-1':[
('空间向量的概念与线性运算','空间向量的数量积运算'),('空间向量的概念与线性运算','空间向量基本定理及其证明'),('空间向量基本定理及其证明','空间直角坐标系与点的坐标'),('空间直角坐标系与点的坐标','空间向量运算的坐标表示'),('空间向量的数量积运算','空间向量运算的坐标表示'),('空间向量的数量积运算','空间距离与夹角的向量计算'),('直线的倾斜角与斜率','直线的点斜式与斜截式方程'),('直线的倾斜角与斜率','两条直线平行与垂直的斜率判定'),('平面两点间的距离公式及其推导','圆的标准方程及其推导'),('椭圆的定义与标准方程','椭圆的范围对称性与顶点'),('椭圆的定义与标准方程','椭圆的离心率'),('双曲线的定义与标准方程','双曲线的渐近线')],
'rja-selective-2':[
('数列的概念与有穷性','数列的函数观点'),('数列的概念与有穷性','数列的通项公式'),('等差数列与公差','等差数列的通项公式'),('等差数列的通项公式','倒序相加法与等差数列前 n 项和公式'),('等比数列与公比','等比数列的通项公式'),('等比数列的通项公式','错位相减法与等比数列前 n 项和公式'),('平均变化率与导数的定义','导函数的定义'),('平均变化率与导数的定义','导数的几何意义与以直代曲'),('平均变化率与导数的定义','基本初等函数的导数公式及推导'),('基本初等函数的导数公式及推导','函数和与差的求导法则'),('基本初等函数的导数公式及推导','函数积与商的求导法则'),('基本初等函数的导数公式及推导','复合函数与链式求导法则'),('导数的几何意义与以直代曲','牛顿法求方程的近似解'),('导数符号与函数单调性','极值点、驻点与不可导点的关系'),('函数极值的概念与导数判定','闭区间上函数的最大值与最小值')],
'rja-selective-3':[
('分步乘法计数原理','排列数公式及其推导'),('排列的概念与实际背景','排列数公式及其推导'),('组合的概念','组合数公式及其推导'),('排列数公式及其推导','组合数公式及其推导'),('组合数公式及其推导','二项式定理及其计数推导'),('条件概率的概念与计算','概率的乘法公式'),('概率的乘法公式','全概率公式及其应用'),('随机变量与离散型分布列','离散型随机变量的均值'),('离散型随机变量的均值','离散型随机变量的方差'),('伯努利试验与n重伯努利试验','二项分布的概率公式'),('二项分布的概率公式','二项分布的均值与方差'),('超几何分布的概念与分布列','超几何分布的均值'),('变量的相关关系','样本相关系数的构造与定义'),('一元线性回归模型与随机误差','一元线性回归参数的最小二乘估计'),('一元线性回归参数的最小二乘估计','回归预测与残差分析'),('分类变量的概念与列联表','独立性检验的思想与卡方统计量')]
}
for sid,name in BOOKS:
 folder=OUT/sid;review=json.loads((folder/'draft-review.json').read_text());source=V/'高中/课本'/name;graph=json.loads((source/'book-graph.json').read_text());nodes={n['key']:n for n in graph['nodes']};pieces={};by_title={}
 for filename,d in review['nodes'].items():
  for p in d.get('pieces',[]):
   pieces.setdefault(p['group'],[]).append(dict(p,file=filename))
   if p['kind']=='knowledge':by_title[p['title']]=p['group']
 media=0
 for group,parts in list(pieces.items()):
  first=parts[0]
  if first['kind']!='question' or ':review-question:' in group:continue
  text=body((source/first['file']).read_text());stem=text[first['start']:first['end']];figures=set(re.findall(r'图\s*(\d+[.-]\d+(?:-\d+)?)',stem))
  for m in re.finditer(r'\S.*?(?=\n\s*\n|\Z)',text,re.S):
   block=m[0]
   if '![' not in block or m.start()<first['end']:continue
   if figures.intersection(re.findall(r'图\s*(\d+[.-]\d+(?:-\d+)?)',block)):
    review['derived_knowledge'].append({'file':first['file'],'start':m.start(),'end':m.end(),'group':group,'kind':'question','title':first['title'],'reason':'题干引用的同号图位于解析附近；将准确原图与图号投影回题干，不改变解析或主覆盖。'});media+=1
 for left,right in EDGES[sid]:
  assert left in by_title and right in by_title,(sid,left,right)
  a,b=by_title[left],by_title[right];orig=pieces[b][0]
  review['relations'].append({'from':a,'to':b,'type':'prerequisite','evidence':{'file':orig['file'],'start':orig['start'],'end':orig['end'],'reason':f'该单元的定义、表示或推导实际使用“{left}”的对象与结论；关系按数学依赖审核，不按章节先后推断。'}})
 review['status']='passed';review['review_method']='针对冻结的当前来源逐项核对角色、内容名、全文覆盖、例题题解边界与来源归属；合并同一学习目标的定义及推导，补齐局部上下文；未将上游passed或章节次序作为语义依据。'
 if sid=='rja-required-2':
  # The full theorem was materialized as a source title rather than body.
  # Recover those original words through a hash-bound presentation projection.
  original=next(n for n in nodes.values() if n['key'].endswith('4f16de35'))
  probe=BookImport(V,source,review).finalize();unit=probe.units[f'{sid}:{original["key"]}'];path=unit['destination'];raw=probe.outputs[path];text=raw.decode();old=body((source/original['filename']).read_text())
  review['presentation_overrides']={path:{'generated_sha256':sha256_bytes(raw),'reason':'回填来源图谱节点标题中的完整定理陈述；原正文仅有定理评述，不能因内容命名而丢掉假设与结论。来源图谱及原文件已绑定当前inventory。','replacements':[{'old':old,'new':original['title']+'\n\n'+old}]}}
 (folder/'review.json').write_bytes(json_bytes(review));print(sid,'projected-question-figures',media,'reviewed-prerequisites',len(EDGES[sid]))
