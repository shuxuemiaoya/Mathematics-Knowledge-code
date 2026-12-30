"""Import a reviewed page manifest with lossless source pages and editorial study cards.

The page representation preserves diagrams, exercises, formula layout and sidebars.
Reviewed cards are marked editorial, and always link to their source lesson.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import quote
from pypdf import PdfReader

BASE = Path(__file__).resolve().parents[2].parent / "mathmap"
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE / 'mathmap-linker-agent/scripts'))
sys.path.insert(0, str(BASE / 'mathmap-curator-agent/scripts'))
from subject_profiles import content_directory, subject_identity, vault_subject
from knowledge_number_ledger import reserve_number, validate_ledger
from canvas_migration_utils import validate_canvas
from curator_core import get_yaml_map, split_frontmatter, MANAGED_BACKLINK_KEYS


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def front(properties):
    return '---\n' + '\n'.join(k + ': ' + json.dumps(v, ensure_ascii=False) for k,v in properties.items()) + '\n---\n\n'


def safe(name):
    return name.replace(':','：').replace('/','／')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vault',type=Path)
    parser.add_argument('source',type=Path)
    parser.add_argument('review',type=Path)
    parser.add_argument('--run-dir',type=Path,required=True)
    args=parser.parse_args()
    vault=args.vault.resolve(); run=args.run_dir.resolve(); run.mkdir(parents=True,exist_ok=True)
    review=json.loads(args.review.read_text()); sid=review['source_id']; title=review['title']
    if review['review_method']!='llm' or review['subject']!=vault_subject(vault):raise ValueError('审核学科不匹配')
    content=content_directory(vault); root=vault/content
    source_bytes=args.source.read_bytes(); digest=sha(source_bytes)
    reader=PdfReader(args.source); offset=review['page_offset']
    if digest!=review['source_sha256']:raise ValueError('原教材哈希与审核记录不一致')
    body_start,body_end=review['body_pages']
    covered=[]
    for ch in review['chapters']:
        covered.extend(range(ch['start'],ch['end']+1))
        for lesson in ch['lessons']:
            if not ch['start']<=lesson['start']<=lesson['end']<=ch['end']:raise ValueError('课时页码越界')
    covered.extend(range(review['research']['start'],review['research']['end']+1))
    if covered!=list(range(body_start,body_end+1)):raise ValueError('教材正文页覆盖不完整或重复')
    images=run/'rendered'
    images.mkdir(exist_ok=True)
    if len(list(images.glob('page-*.png')))!=len(reader.pages):
        subprocess.run(['pdftoppm','-r','105','-png',str(args.source),str(images/'page')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    outputs={}
    def put(rel,data):
        if rel in outputs:raise ValueError('重复输出路径 '+rel)
        outputs[rel]=data.encode() if isinstance(data,str) else data
    def link(owner,target,label,embed=False):
        rel=os.path.relpath(root/target,(root/owner).parent)
        return ('!' if embed else '')+'['+label+']('+quote(rel,safe='/.-_')+')'
    def identity(prefix,key):return prefix+sha((sid+':'+key).encode())[:14]
    source_dir='来源/'+title
    put(source_dir+'/原教材.pdf',source_bytes)
    put(source_dir+'/教材审核.json',args.review.read_bytes())
    page_assets={}
    for p in sorted(images.glob('page-*.png')):
        number=int(p.stem.split('-')[1]);raw=p.read_bytes();h=sha(raw)
        rel=source_dir+'/attachments/'+h[:2]+'/'+h+'.png';put(rel,raw);page_assets[number]=rel
    ledger_path=root/'.mathmap-linker/knowledge-number-ledger.json'
    ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else {'version':1,'next_number':1,'assignments':{}}
    lessons=[];knowledge=[];canvas_files=[];derived=[]
    l1='canvas/一层/canvas-'+title+'.canvas'
    org='组织层/'+title+'.md'
    org_body=['# '+title,link(org,l1,'打开全书知识图谱'),link(org,source_dir+'/原教材.pdf','打开原教材 PDF'),'全书包含五章、23节及课题研究。每节先给出学习要点，再按原页呈现教材。']
    def canvas(rel,nodes,edges,level):
        data={'nodes':nodes,'edges':edges,'mathmap':{'contract':'reviewed-page-canvas/v1','source_id':sid,'level':level}}
        validate_canvas(data,vault,available=[content+'/'+p for p in outputs]+[content+'/'+p for p in canvas_files]+[content+'/'+rel])
        put(rel,encode(data));canvas_files.append(rel)
    def node(key,target,x,y,label=None,color=None):
        d={'id':identity('n',key),'type':'file','file':content+'/'+target,'x':x,'y':y,'width':380,'height':170}
        if color:d['color']=color
        return d
    def edge(a,b,label):return {'id':identity('e',a['id']+b['id']+label),'fromNode':a['id'],'fromSide':'right','toNode':b['id'],'toSide':'left','label':label}
    chapter_nodes=[]
    for ci,ch in enumerate(review['chapters']):
        chapter=safe(ch['title']); chapter_page=source_dir+'/'+chapter+'.md'
        l2='canvas/二层/'+title+'/canvas-'+chapter+'.canvas'
        ch_body=['# '+ch['title'],link(chapter_page,l2,'打开本章知识图谱')]
        ch_body.append(link(chapter_page,page_assets[ch['start']+offset],'章前导读',True))
        section_nodes=[]
        for li,spec in enumerate(ch['lessons']):
            name=safe(spec['title']); key=f"{ch['number']}.{li+1}"
            lesson='知识串联/'+title+'/'+chapter+'/'+name+'.md'
            krel='知识点/知识点-'+name+'.md';kid=identity('K',key)
            kprop={'id':kid,'kind':'knowledge','title':spec['title'],'knowledge_number':reserve_number(ledger,kid),'learning_objective':spec['summary'],'origin':'editorial','来源':[title],'教材页码':[spec['start'],spec['end']]}
            fpath='概念或公式/重点/重点-'+name+'.md'
            put(fpath,front({'id':'H'+kid[1:],'kind':'focus','title':spec['title'],'knowledge_id':kid,'知识点':'[['+content+'/'+krel+']]'})+spec['focus']+'\n')
            kbody=spec['summary']+'\n\n'+link(krel,lesson,'阅读教材原页与习题')
            formula=None
            if spec.get('formula'):
                formula='概念或公式/公式/公式-'+name+'.md'
                text='$$\n'+spec['formula']+'\n$$\n\n**适用条件**　'+spec['conditions']+'\n\n**符号与单位**　'+spec['symbols']
                put(formula,front({'id':identity('C',key),'kind':'concept_formula','title':name,'origin':'editorial','来源':[title]})+text+'\n\n'+link(formula,lesson,'核对教材原页')+'\n')
                kbody+='\n\n'+link(krel,formula,'公式与适用条件')
            card=None
            if spec.get('model'):
                card='物理模型/物理模型-'+spec['model']+'.md'; prefix='M';kind='model'
                text='**模型假设**　'+spec['assumptions']+'\n\n**适用边界**　超出上述条件时，结合具体物理对象重新建模。'
            elif spec.get('experiment'):
                card='实验/实验-'+spec['experiment']+'.md';prefix='E';kind='experiment'
                text='**器材**　'+spec['apparatus']+'\n\n**数据处理**　'+spec['processing']+'\n\n**误差分析**　'+spec['uncertainty']+'\n\n**数据出处**　教材原页中的实验步骤、表格及示例。空白记录表按原书保留。'
            if card:
                put(card,front({'id':identity(prefix,key),'kind':kind,'title':spec.get('model',spec.get('experiment')),'origin':'editorial','来源':[title],'来源知识点':['[['+content+'/'+krel+']]']})+text+'\n\n'+link(card,lesson,'查看装置、图表与原文')+'\n')
                kprop['物理模型' if kind=='model' else '实验']=['[['+content+'/'+card+']]'];derived.append(card)
            put(krel,front(kprop)+kbody+'\n')
            l3='canvas/三层/'+title+'/canvas-'+key+' '+name+'.canvas'; l4='canvas/四层/'+title+'/canvas-'+key+' '+name+'.canvas'
            props={'id':sid+':'+key,'node_type':'organizer','view':'knowledge','organizer_role':'lesson-unit','title':spec['title'],'system_id':sid,'source_id':sid,'source':title,'knowledge_id':kid,'knowledge_ids':[kid],'canvas':['[['+content+'/'+l4+']]'],'origin':'source-pages','教材页码':[spec['start'],spec['end']]}
            body=['# '+spec['title'],link(lesson,l4,'打开本节知识图谱'),link(lesson,krel,'知识要点与适用条件',True)]
            for page in range(spec['start'],spec['end']+1):
                body.extend(['## 教材第 '+str(page)+' 页',link(lesson,page_assets[page+offset],'教材第'+str(page)+'页',True)])
            body.extend(['## 可检索原文','以下文字由本地 PDF 提取，公式及图表以原页显示为准。'])
            for page in range(spec['start'],spec['end']+1):
                raw=reader.pages[page+offset-1].extract_text()
                body.append('> [!quote]- 第 '+str(page)+' 页文字\n'+ '\n'.join('> '+line for line in raw.splitlines()))
            put(lesson,front(props)+'\n\n'.join(body)+'\n')
            lessons.append({'path':content+'/'+lesson,'knowledge_id':kid,'start':spec['start'],'end':spec['end']});knowledge.append(krel)
            n=[node(key, krel,0,0),node(key+'source',lesson,520,0)];e=[edge(n[0],n[1],'教材依据')]
            if formula:
                n.append(node(key+'formula',formula,0,250,color='2'));e.append(edge(n[0],n[-1],'公式条件'))
            if card:
                n.append(node(key+'card',card,520,250,color='5'));e.append(edge(n[0],n[-1],'使用模型' if kind=='model' else '实验方法'))
            canvas(l4,n,e,'四层');canvas(l3,[node(key+'detail',l4,0,0),node(key+'reading',lesson,520,0)],[],'三层')
            section_nodes.append(node(key+'section',l3,(li%3)*530,(li//3)*250))
            ch_body.append('- '+link(chapter_page,lesson,str(li+1)+' '+spec['title']))
        put(chapter_page,'\n\n'.join(ch_body)+'\n')
        canvas(l2,section_nodes,[],'二层');chapter_nodes.append(node(chapter,l2,(ci%3)*530,(ci//3)*250))
        org_body.extend(['## '+ch['title'],link(org,l2,'本章图谱'),link(org,chapter_page,'本章阅读目录')])
        for row in lessons[-len(ch['lessons']):]:
            org_body.append('- '+link(org,row['path'][len(content)+1:],Path(row['path']).stem))
    research=review['research']; rel=source_dir+'/课题研究.md'
    put(rel,'# '+research['title']+'\n\n'+'\n\n'.join(link(rel,page_assets[p+offset],'教材第'+str(p)+'页',True) for p in range(research['start'],research['end']+1)))
    org_body.extend(['## 课题研究',link(org,rel,research['title']), '## 索引与后记'])
    for page in review.get('appendix_pages',[]):org_body.append(link(org,page_assets[page+offset],'教材第'+str(page)+'页',True))
    canvas(l1,chapter_nodes,[],'一层');put(org,'\n\n'.join(org_body)+'\n')
    validate_ledger(ledger);put('.mathmap-linker/knowledge-number-ledger.json',encode(ledger))
    relations=[]
    for source,target,reason,pages in review.get('relations',[]):
        relations.append({'type':'prerequisite','from_id':identity('K',source),'to_id':identity('K',target),
                          'evidence':{'rationale':reason,'printed_pages':pages,'review_method':'llm'}})
    provenance={'source_id':sid,'source_format':'reviewed-source-pages/v1','subject_profile':subject_identity(review['subject']),'source_pdf_sha256':digest,'source_pages':len(reader.pages),'printed_body_pages':review['body_pages'],'review_sha256':sha(args.review.read_bytes()),'lessons':lessons,'knowledge':knowledge,'canvas_files':canvas_files,'derived_cards':derived,'organization_page':content+'/'+org,'mode':'local-pdf-extraction','editorial_cards':True,'relations':relations}
    put('.mathmap-linker/sources/'+sid+'.json',encode(provenance))
    manifest_path=run/'applied-manifest.json'
    prior=json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    changes={}
    for rel,data in list(outputs.items()):
        target=root/rel
        if target.is_file() and target.read_bytes()==data:continue
        if target.is_file() and rel.endswith('.md') and target.read_bytes()!=data:
            current=target.read_text();desired=data.decode()
            current_static={k:v for k,v in get_yaml_map(current).items() if k not in MANAGED_BACKLINK_KEYS}
            desired_static={k:v for k,v in get_yaml_map(desired).items() if k not in MANAGED_BACKLINK_KEYS}
            if current_static==desired_static and split_frontmatter(current)[1]==split_frontmatter(desired)[1]:
                outputs[rel]=target.read_bytes()
                continue
        if target.is_file() and rel!='.mathmap-linker/knowledge-number-ledger.json' and prior.get(rel)!=sha(target.read_bytes()):raise ValueError('目标有未登记的编辑 '+rel)
        changes[rel]=data
    backups=run/'originals'
    for rel,data in changes.items():
        target=root/rel
        if target.is_file():
            original=backups/rel
            if not original.exists():original.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,original)
        target.parent.mkdir(parents=True,exist_ok=True)
        temp=target.with_name(target.name+'.import-tmp');temp.write_bytes(data);os.replace(temp,target)
    manifest={rel:sha(data) for rel,data in outputs.items()}
    manifest_path.write_bytes(encode(manifest))
    registry_path=root/'.mathmap-linker/import-registry.json'
    registry=json.loads(registry_path.read_text()) if registry_path.exists() else {'version':1,'files':{},'owners':{},'sources':{}}
    for rel,file_hash in manifest.items():
        path=content+'/'+rel
        registry['files'][path]=file_hash
        registry['owners'][path]=sorted(set(registry['owners'].get(path,[]))|{sid})
    registry['sources'][sid]={'label':title,'source_format':'reviewed-source-pages/v1','inventory_sha256':sha(encode(manifest))}
    registry_path.write_bytes(encode(registry))
    result={'passed':True,'source_id':sid,'source_pages':len(reader.pages),'body_pages':body_end-body_start+1,'chapters':len(review['chapters']),'lessons':len(lessons),'knowledge':len(knowledge),'derived_cards':len(derived),'canvases':len(canvas_files),'changed_files':len(changes),'source_sha256':digest,'mode':'lossless-page-reader-with-reviewed-study-cards'}
    (run/'import-result.json').write_bytes(encode(result));print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
