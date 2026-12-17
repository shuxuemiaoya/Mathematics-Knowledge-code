"""Reviewed conceptual organization of motivating problems, independent of source order."""
from collections import defaultdict
from mathmap_registry import sha256_text
from integrate_sources import _has_cycle


class ProblemTaxonomy:
    def __init__(self, book, component, frontmatter, link):
        self.book, self.component, self.frontmatter, self.link = book, component, frontmatter, link
        self.review = book.review.get('problem_organization')
        self.nodes, self.children, self.members = {}, defaultdict(list), defaultdict(list)
        self.by_problem = defaultdict(list)
        self.root_path = None
        self.status = self.review.get('status') if self.review else 'unreviewed'
        problems = {g for g,u in book.units.items() if u['kind']=='problem'}
        if not self.review:
            if problems:raise ValueError('须审核来源是否实际提供问题归类；不能默认自行生成')
            return
        r=self.review
        if self.status == 'not-in-source':
            if not r.get('reason') or r.get('nodes') or r.get('memberships'):
                raise ValueError('来源无问题归类时应记录原因，不得附加生成分类')
            return
        if self.status!='passed' or r.get('origin') not in {'source','editorial-inference'} or not r.get('system_id') or not r.get('system_name'):
            raise ValueError('问题归类缺少已审核的来源或体系身份')
        if r['origin']=='editorial-inference':
            authorization=r.get('editorial_authorization',{})
            if authorization.get('kind')!='explicit-user-request' or not authorization.get('request'):
                raise ValueError('自行归纳问题分类需要另行明确的用户请求')
        else:
            evidence=r.get('source_evidence',[])
            if not evidence:raise ValueError('来源问题归类需要其组织结构的原文证据')
            for e in evidence:
                raw=book.text[e['file']][e['start']:e['end']]
                if not raw or sha256_text(raw)!=e.get('sha256'):
                    raise ValueError('来源问题归类组织证据无效')
        self.base=f"{book.output}/问题归类/{component(r['system_name'])}"
        self.root_path=self.base+'/索引.md'
        self.nodes={n['id']:n for n in r['nodes']}
        if len(self.nodes)!=len(r['nodes']) or not self.nodes:
            raise ValueError('问题思想归类节点身份重复或为空')
        for n in self.nodes.values():
            if not n.get('title') or not n.get('core'):
                raise ValueError('思想分类需要名称和实质说明')
            parent=n.get('parent')
            if parent is not None and parent not in self.nodes:
                raise ValueError('思想分类存在未知上级')
            self.children[parent].append(n['id'])
        if _has_cycle([(n['parent'],n['id']) for n in self.nodes.values() if n.get('parent')]):
            raise ValueError('思想分类组织成环')
        if not self.children[None]:raise ValueError('思想分类缺少入口')
        for n in self.nodes.values():
            if not self.children[n['id']] and any(not n.get(k) for k in ('recognize','moves','limits')):
                raise ValueError('具体思想分类必须说明何时使用、如何入手和适用边界')
        paths=[self.path(k) for k in self.nodes]
        if len({p.casefold() for p in paths})!=len(paths):raise ValueError('思想分类路径重复')
        seen=set()
        for m in r['memberships']:
            group, category = m['group'],m['node']
            if group not in problems or category not in self.nodes:
                raise ValueError('思想分类只能关联真实问题袋原子和既有分类')
            if (group,category) in seen:raise ValueError('重复的问题思想归属')
            seen.add((group,category))
            if not m.get('prompt') or not m.get('rationale') or not m.get('evidence'):
                raise ValueError('问题思想归类需要具体提问、归类理由和原文证据')
            for e in m['evidence']:
                filename,start,end=e['file'],e['start'],e['end']
                pieces=book.units[group]['pieces']
                if not any(p['file']==filename and p['start']<=start<end<=p['end'] for p in pieces):
                    raise ValueError('思想归类证据超出对应问题原文')
                if sha256_text(book.text[filename][start:end])!=e.get('sha256'):
                    raise ValueError('思想归类证据哈希变化')
                if e.get('quote') and e['quote'] not in book.text[filename][start:end]:
                    raise ValueError('思想归类摘引不是所绑定的原文')
            self.members[category].append(m)
            self.by_problem[group].append(m)
        for category in self.nodes:
            if not self.children[category] and not self.members[category]:
                raise ValueError('不能生成只有标题的思想分类占位页')

    def path(self, category):
        parts=[];current=category
        while current is not None:
            n=self.nodes[current];parts.append(self.component(n['title']));current=n.get('parent')
        return self.base+'/'+'/'.join(reversed(parts))+'.md'

    def backlinks(self, group, owner):
        members=self.by_problem.get(group,[])
        if not members:return ''
        attribution='以下归类来自来源实际提供的组织。' if self.review['origin']=='source' else '以下归类由 Mathmap 按用户另行要求归纳。'
        text='\n## 思想、方法与模型归类\n\n> '+attribution+'\n\n'
        text+='\n'.join('- '+self.link(owner,self.path(m['node']),self.nodes[m['node']]['title']) for m in members)
        text+='\n\n归类提示：'+members[0]['rationale']+'\n'
        return text

    def render(self):
        if not self.root_path:return {}
        b=self.book;out={};link=self.link
        props={'node_type':'organizer','organizer_role':'thought-classification','system_id':self.review['system_id'],
               'source_id':b.sid,'classification_origin':self.review['origin'],'source':b.label}
        def count(category):
            groups={m['group'] for m in self.members[category]}
            for child in self.children[category]:groups.update(descendants(child))
            return groups
        def descendants(category):return count(category)
        text=self.frontmatter(props)+f"# {self.review['system_name']}\n\n"
        text+='从一个数学思想能处理什么问题出发，沿方法策略和思维模型寻找相同结构。一个问题可以有多种归属，正文保留在问题袋。\n\n'
        text+='> '+('本体系来自来源实际提供的问题组织，原文证据记录在来源档案中。' if self.review['origin']=='source' else '本体系按用户另行明确要求归纳，属于编辑内容。')+'\n\n'
        for category in self.children[None]:
            n=self.nodes[category];text+='- '+link(self.root_path,self.path(category),n['title'])+f"：{n['core']}（{len(count(category))} 个问题）\n"
        text+=f"\n本册 {len(self.by_problem)} 个问题已建立 {sum(map(len,self.members.values()))} 条思想/方法/模型归属。\n"
        out[self.root_path]=text.encode()
        for category,n in self.nodes.items():
            owner=self.path(category);p=dict(props,classification_id=category)
            text=self.frontmatter(p)+f"# {n['title']}\n\n{n['core']}\n\n"
            if self.children[category]:
                text+='## 从什么思路找问题\n\n'
                for child in self.children[category]:
                    c=self.nodes[child];text+='- '+link(owner,self.path(child),c['title'])+'：'+c['core']+f"（{len(count(child))} 个问题）\n"
            else:
                for field,heading in [('recognize','什么时候想到它'),('moves','怎样入手'),('limits','使用边界与易错点')]:
                    text+='\n## '+heading+'\n\n'+'\n'.join(f'{i+1}. {s}' for i,s in enumerate(n[field]))+'\n'
            members=self.members[category]
            if members:
                text+='\n## 这个思路能处理本册哪些问题\n\n'
                for m in members:
                    u=b.units[m['group']];text+='### '+m['prompt']+'\n\n'
                    text+=link(owner,u['destination'],'打开原问题')+' · '+b.label+' · '+u['title']+'\n\n'
                    text+='归类理由与入手方向：'+m['rationale']+'\n\n'
                    for e in m['evidence'][:1]:
                        quote=e.get('quote',b.text[e['file']][e['start']:e['end']]).replace('\n',' ')
                        text+='原文依据：'+quote+'\n\n'
            related=n.get('related',[])
            if any(k not in self.nodes for k in related):raise ValueError('思想分类存在未知关联节点')
            if related:text+='\n## 可以结合的其他思路\n\n'+'\n'.join('- '+link(owner,self.path(k),self.nodes[k]['title']) for k in related)+'\n'
            parent=n.get('parent');text+='\n返回：'+link(owner,self.path(parent) if parent else self.root_path,self.nodes[parent]['title'] if parent else self.review['system_name'])+'\n'
            out[owner]=text.encode()
        return out
