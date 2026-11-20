# -*- coding: utf-8 -*-
from pathlib import Path
import json,sys,re
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import body,json_bytes
from build_drafts import BOOKS,V,OUT
for sid,name in BOOKS:
 source=V/'高中/课本'/name;graph=json.loads((source/'book-graph.json').read_text());nodes={n['key']:n for n in graph['nodes']};short={k[-8:]:k for k,n in nodes.items() if n['layer']=='atom'};D=json.loads((OUT/sid/'decisions.json').read_text())
 def change(code,**fields):D.setdefault(short[code],{}).update(fields)
 def unit(title,codes):
  codes=codes.split();anchor=D.get(short[codes[0]],{}).get('group',short[codes[0]])
  for dec in D.values():
   if isinstance(dec,dict) and dec.get('group')==anchor:dec['title']=title
  for c in codes:change(c,kind='knowledge',group=anchor,title=title,reason='按该学习目标补齐对象、假设与方法步骤，源片段顺序及主覆盖保持不变。')
 def project(src,target,start=0,end=None):
  text=body((source/nodes[short[src]]['filename']).read_text());D.setdefault('_projections',[]).append({'key':short[src],'target':short[target],'start':start,'end':len(text) if end is None else end,'kind':'knowledge','reason':'补齐该讲解引用的准确对象、公式或图表背景；是来源原文投影，不改原始主覆盖。'})
 if sid=='rja-required-2':
  for c in ['13680e9b','76a21527','96b03d5c']:change(c,kind='guide')
  unit('球的表面积与体积公式','36f79159 c675483a')
  unit('频率分布直方图的绘制方法','1800d039 397e13d7 1f6afdff 439c5d71 fdc9305a 9ef056cc')
 if sid=='rja-selective-1':
  # The equation and its focus/directrix context are necessary for the three
  # later properties referring to equation ①; use a bounded original excerpt.
  t=body((source/nodes[short['363144e1']]['filename']).read_text());start=t.index('根据抛物线的几何特征');end=t.index('从上述过程可以看到')
  for c in ['568f583f','f14347b3','377779c6']:project('363144e1',c,start,end)
 if sid=='rja-selective-2':
  t=body((source/nodes[short['a6c84aaf']]['filename']).read_text());start=t.find('3.');start=0 if start<0 else start
  project('a6c84aaf','04de445f',start,len(t))
 if sid=='rja-selective-3':
  for c in ['f094f5d7','f0db5aeb']:change(c,kind='guide')
 (OUT/sid/'decisions.json').write_bytes(json_bytes(D))
