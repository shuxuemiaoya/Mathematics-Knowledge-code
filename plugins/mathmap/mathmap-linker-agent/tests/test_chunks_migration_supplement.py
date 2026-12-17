"""Production-shape regressions for the reviewed migration supplement."""
from pathlib import Path
import copy,json,tempfile,unittest
from test_reviewed_chunks_migration import (
    make_fixture,SID,KID,HID,OLD_K,OLD_H,NEW_K,NEW_H,OLD_ORG,
    packed,put,sha,seal_chunks,
)
import test_reviewed_chunks_migration as fixtures
import reviewed_chunks_migration as migration
from import_book_chunks import BookChunksImport

class MigrationSupplement(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.vault,self.chunks,self.report=make_fixture(self.root)

    baseline_review=fixtures.ReviewedChunksMigrationTests.baseline_review
    snapshot=fixtures.ReviewedChunksMigrationTests.snapshot

    def sync(self,*names):
        p=self.vault/'Mathmap/.mathmap-linker/import-registry.json'
        reg=json.loads(p.read_text())
        for n in names:
            reg['files'][n]=sha((self.vault/n).read_bytes());reg['owners'][n]=[SID]
        p.write_bytes(packed(reg))

    def apply_review(self,baseline,review):
        p=migration.plan(self.vault,baseline,review)
        migration.apply(self.vault,p,self.root/'backup')
        repeat=BookChunksImport(self.vault,self.chunks).report()
        self.assertEqual(repeat['errors'],[])
        self.assertEqual(repeat['conflicts'],[])
        self.assertEqual((repeat['summary']['create'],repeat['summary']['update']),(0,0))
        return p

    def test_bounded_root_book_merge_preserves_every_outside_byte_and_replays(self):
        prefix='# Teacher intro\n\nPreserve this note.\n\n<!-- BEGIN managed -->'
        suffix='<!-- END managed -->\n\nTeacher footer stays.'
        body=prefix+'\n\nOld generated navigation.\n\n'+suffix
        put(self.vault,OLD_ORG,body+'\n');self.sync(OLD_ORG)
        b,r=self.baseline_review()
        r['organizer_merges']={OLD_ORG:{'mode':'managed-block','begin':'<!-- BEGIN managed -->','end':'<!-- END managed -->',
             'sha256':sha((self.vault/OLD_ORG).read_bytes()),'reason':'Replace generated navigation only.'}}
        self.apply_review(b,r)
        text=(self.vault/OLD_ORG).read_text()
        self.assertIn(prefix,text);self.assertIn(suffix,text)
        self.assertNotIn('Old generated navigation.',text)
        self.assertIn('![](../',text)

    def test_organizer_policy_rejects_stale_hash_missing_or_duplicate_boundaries(self):
        put(self.vault,OLD_ORG,'<!-- BEGIN managed -->\nOld.\n<!-- END managed -->\n');self.sync(OLD_ORG)
        b,r=self.baseline_review()
        good={'mode':'managed-block','begin':'<!-- BEGIN managed -->','end':'<!-- END managed -->',
              'sha256':sha((self.vault/OLD_ORG).read_bytes()),'reason':'Reviewed.'}
        for field,value in [('sha256','stale'),('begin','absent'),('reason','')]:
            bad=copy.deepcopy(good);bad[field]=value;r['organizer_merges']={OLD_ORG:bad}
            with self.subTest(field=field),self.assertRaises(ValueError):migration.plan(self.vault,b,r)

    def test_unregistered_organizer_body_drift_stays_blocked(self):
        put(self.vault,OLD_ORG,'<!-- BEGIN managed -->\nUnknown drift.\n<!-- END managed -->\n')
        b,r=self.baseline_review()
        r['organizer_merges']={OLD_ORG:{'mode':'managed-block','begin':'<!-- BEGIN managed -->','end':'<!-- END managed -->',
              'sha256':sha((self.vault/OLD_ORG).read_bytes()),'reason':'Cannot authorize unknown drift.'}}
        with self.assertRaisesRegex(ValueError,'drift'):migration.plan(self.vault,b,r)

    def test_explicit_legacy_guide_preservation_leaves_canvas_and_identity_intact(self):
        gid='Gretainedguide';path='Mathmap/知识串联/legacy-guide.md'
        raw='---\nid: "'+gid+'"\nkind: "guide"\n---\n\nReal old teaching explanation.\n'
        put(self.vault,path,raw)
        source_path=f'Mathmap/.mathmap-linker/sources/{SID}.json'
        source=json.loads((self.vault/source_path).read_text())
        source['units']['old-guide']={'id':gid,'kind':'guide','destination':path}
        put(self.vault,source_path,packed(source));self.sync(path,source_path)
        canvas='Mathmap/canvas/old-guide.canvas';cv=packed({'nodes':[{'id':'manual','type':'file','file':path,'x':7,'y':9,'width':300,'height':200}],'edges':[]})
        put(self.vault,canvas,cv)
        b,r=self.baseline_review()
        r['groups'].append({'action':'retain-legacy','old_ids':[gid],'new_local_ids':[],'reason':'Keep actual teaching and canvas references until Curator review.','evidence':[{'excerpt':'Real old teaching explanation.'}]})
        r['preserve_paths']=[path]
        r['legacy_preservations']=[{'id':gid,'path':path,'sha256':sha(raw),'reason':'Curator will govern the original teaching role.'}]
        self.apply_review(b,r)
        self.assertEqual((self.vault/path).read_bytes(),raw.encode())
        self.assertEqual((self.vault/canvas).read_bytes(),cv)
        source=json.loads((self.vault/source_path).read_text())
        self.assertIn(gid,source['chunks_migration']['legacy_preservations'])

    def test_legacy_preservation_needs_exact_hash_and_explicit_group(self):
        b,r=self.baseline_review()
        r['legacy_preservations']=[{'id':KID,'path':OLD_K,'sha256':'bad','reason':'Invalid.'}]
        r['preserve_paths']=[OLD_K]
        with self.assertRaises(ValueError):migration.plan(self.vault,b,r)

    def test_v3_complete_reader_and_chapter_reader_are_imported_and_replay(self):
        root='WholeBook.md';chapter='组织层/WholeBook/ch1.md'
        put(self.chunks,root,'---\nlocal_id: "reader:root"\norganizer_role: "full-book-reader"\n---\n\n# Chapter\n\n![](组织层/WholeBook/ch1.md)\n')
        put(self.chunks,chapter,'---\nlocal_id: "reader:ch1"\norganizer_role: "chapter-reader"\nparent_reader: "[[WholeBook.md]]"\n---\n\n![](../../知识点/知识点-斜率.md)\n')
        report=copy.deepcopy(self.report)
        report['full_book_reader']={'root_path':root,'chapter_paths':[chapter]}
        report['inventory']={p.relative_to(self.chunks).as_posix():sha(p.read_bytes()) for p in self.chunks.rglob('*') if p.is_file() and p.name not in {'chunking-report.json','chunking-report.md'}}
        report['book']['inventory_sha256']=sha(packed(report['inventory']))
        put(self.chunks,'chunking-report.json',packed(seal_chunks(report)))
        b,r=self.baseline_review();self.apply_review(b,r)
        self.assertFalse((self.vault/('Mathmap/'+root)).exists())
        self.assertFalse((self.vault/('Mathmap/'+chapter)).exists())
        self.assertFalse((self.vault/'Mathmap/组织层/WholeBook').exists())
        single_org='Mathmap/'+self.report['organization_page']['path']
        self.assertTrue((self.vault/single_org).is_file())
        source=json.loads((self.vault/f'Mathmap/.mathmap-linker/sources/{SID}.json').read_text())
        self.assertEqual(source['full_book_reader']['root_path'],single_org)
        self.assertEqual(source['full_book_reader']['chapter_paths'],[])

    def test_replaced_multiline_custom_metadata_and_comments_stay_lossless(self):
        text=(self.vault/OLD_K).read_text().replace('教师标签: ["保留"]','教师标签:\n  - "保留"\n# Keep this comment\n教学备注: |\n  Preserve line one.\n  Preserve line two.')
        put(self.vault,OLD_K,text);self.sync(OLD_K)
        b,r=self.baseline_review();self.apply_review(b,r)
        new=(self.vault/NEW_K).read_text()
        self.assertIn('教师标签:\n  - "保留"\n# Keep this comment\n教学备注: |\n  Preserve line one.\n  Preserve line two.',new)

    def current_review(self,path,lid,fragments=None,**kwargs):
        from import_book_chunks import _split_frontmatter
        raw=(self.vault/path).read_bytes();body=_split_frontmatter(raw.decode())[1].strip()
        report=json.loads((self.chunks/'chunking-report.json').read_text())
        atom=next(a for a in report['atoms'] if a['local_id']==lid)
        incoming=_split_frontmatter((self.chunks/atom['path']).read_text())[1].strip()
        reg=json.loads((self.vault/'Mathmap/.mathmap-linker/import-registry.json').read_text())
        return {'sha256':sha(raw),'body_sha256':sha(body),'review_method':'llm',
                'reason':'Reviewed current mathematics and every teacher annotation against source.',
                'learning_objective_equivalence':'The retained identity still denotes slope.',
                'non_source_annotations_reviewed':True,'replacement_local_id':lid,
                'upstream_body_sha256':sha(incoming),'source_excerpt':incoming,
                'owners':sorted(reg['owners'].get(path,[])),'protected_fragments':fragments or [],**kwargs}

    def test_reviewed_current_drift_preserves_annotation_and_full_version_history(self):
        fragment='Teacher note: use the geometric interpretation.'
        put(self.vault,OLD_K,(self.vault/OLD_K).read_text().rstrip()+'\n\n'+fragment+'\n')
        b,r=self.baseline_review();r['reviewed_current_versions']={OLD_K:self.current_review(OLD_K,'LK_new',[fragment])}
        self.apply_review(b,r)
        self.assertIn(fragment,(self.vault/NEW_K).read_text())
        history=list((self.vault/'Mathmap/.mathmap-linker/source-history').rglob('current-files/Mathmap/知识点/斜率.md'))
        self.assertEqual(len(history),1);self.assertIn(fragment,history[0].read_text())

    def test_current_review_stale_hash_or_missing_source_evidence_stays_blocked(self):
        put(self.vault,OLD_K,(self.vault/OLD_K).read_text()+'\nUnreviewed change.\n')
        b,r=self.baseline_review();entry=self.current_review(OLD_K,'LK_new')
        for key,val in [('sha256','stale'),('upstream_body_sha256','bad'),('source_excerpt','absent text'),('non_source_annotations_reviewed',False)]:
            bad=copy.deepcopy(entry);bad[key]=val;r['reviewed_current_versions']={OLD_K:bad}
            with self.subTest(key=key),self.assertRaises(ValueError):migration.plan(self.vault,b,r)

    def test_shared_common_mathematics_needs_explicit_owners_and_content_review(self):
        regp=self.vault/'Mathmap/.mathmap-linker/import-registry.json';reg=json.loads(regp.read_text())
        reg['owners'][OLD_K].append('another-source');put(self.vault,'Mathmap/.mathmap-linker/import-registry.json',packed(reg))
        b,r=self.baseline_review(keep_paths=True)
        entry=self.current_review(OLD_K,'LK_new')
        r['reviewed_current_versions']={OLD_K:entry}
        with self.assertRaisesRegex(ValueError,'Shared'):migration.plan(self.vault,b,r)
        entry['shared_body_review']='common-mathematics-no-other-source-prose'
        self.apply_review(b,r)
        self.assertTrue((self.vault/OLD_K).is_file())
        reg=json.loads(regp.read_text());self.assertIn('another-source',reg['owners'][OLD_K])

    def test_full_external_contribution_must_be_preserved_and_rebased_on_replay(self):
        fragment='<!-- BEGIN mathmap-knowledge-contribution:external -->\nTeacher link [slope](斜率.md).\n<!-- END mathmap-knowledge-contribution:external -->'
        put(self.vault,OLD_K,(self.vault/OLD_K).read_text().rstrip()+'\n\n'+fragment+'\n')
        b,r=self.baseline_review();r['reviewed_current_versions']={OLD_K:self.current_review(OLD_K,'LK_new')}
        with self.assertRaisesRegex(ValueError,'contribution'):migration.plan(self.vault,b,r)
        r['reviewed_current_versions'][OLD_K]['protected_fragments']=[fragment]
        self.apply_review(b,r)
        from urllib.parse import unquote
        self.assertIn('[slope](知识点-斜率.md)',unquote((self.vault/NEW_K).read_text()))

    def test_multi_source_section_replacement_preserves_other_source_verbatim(self):
        cid='C00000000000001';old='Mathmap/概念或公式/共享定义.md';new='概念或公式/概念/概念-共享定义.md'
        label='测试教材';other='Another textbook';old_section='Existing version of slope definition.'
        body='## '+other+'\n\nOther source words remain exactly.\n\n## '+label+'\n\n'+old_section
        put(self.vault,old,'---\nid: "'+cid+'"\nkind: "concept_formula"\n来源: '+json.dumps([other,label],ensure_ascii=False)+'\n---\n\n'+body+'\n')
        source_path=f'Mathmap/.mathmap-linker/sources/{SID}.json';source=json.loads((self.vault/source_path).read_text())
        source['units']['old-c']={'id':cid,'kind':'concept_formula','destination':old};put(self.vault,source_path,packed(source));self.sync(old,source_path)
        incoming='Current source definition of slope.'
        put(self.chunks,new,'---\nlocal_id: "LC_new"\nkind: "concept_formula"\ntitle: "共享定义"\n---\n\n'+incoming+'\n')
        report=json.loads((self.chunks/'chunking-report.json').read_text())
        report['atoms'].append({'local_id':'LC_new','kind':'concept_formula','title':'共享定义','path':new,'subtype':'concept','body_sha256':sha(incoming)})
        report['inventory'][new]=sha((self.chunks/new).read_bytes());report['book']['inventory_sha256']=sha(packed(report['inventory']))
        put(self.chunks,'chunking-report.json',packed(seal_chunks(report)))
        b,r=self.baseline_review();r['groups'].append({'action':'replace','old_ids':[cid],'new_local_ids':['LC_new'],'survivors':{'LC_new':cid},'reason':'Same slope concept; update only this source version.','evidence':[{'excerpt':incoming}]})
        r.setdefault('identity_destinations',{})['LC_new']=old
        r['reviewed_current_versions']={old:self.current_review(old,'LC_new',source_section_label=label,old_source_section_sha256=sha(old_section))}
        self.apply_review(b,r);text=(self.vault/old).read_text()
        self.assertIn('## '+other+'\n\nOther source words remain exactly.',text)
        self.assertIn(incoming,text);self.assertNotIn(old_section,text)

    def test_legacy_answer_is_explicitly_versioned_to_bound_id_without_renumbering_question(self):
        qid, aid = 'Q070000000009', 'A070000000003'
        qpath, apath = f'Mathmap/习题/{qid}.md', f'Mathmap/习题/解析/{aid}.md'
        qbody, abody = '求直线的斜率。', '斜率为1。'
        put(self.vault, qpath, f'---\nid: "{qid}"\nkind: "question"\n---\n\n{qbody}\n')
        put(self.vault, apath, f'---\nid: "{aid}"\nkind: "answer"\nquestion_id: "{qid}"\n---\n\n{abody}\n')
        qlocal, alocal = '习题/LQ_local.md', '习题/解析/LA_local.md'
        put(self.chunks, qlocal, '---\nid: "LQ_local"\nkind: "question"\n---\n\n' + qbody + '\n')
        put(self.chunks, alocal, '---\nid: "LA_local"\nkind: "answer"\n---\n\n' + abody + '\n')
        report = json.loads((self.chunks / 'chunking-report.json').read_text())
        report['atoms'].extend([
            {'local_id': 'LQ_local', 'kind': 'question', 'title': '例1', 'path': qlocal, 'answer_local_ids': ['LA_local'], 'knowledge_local_ids': ['LK_new']},
            {'local_id': 'LA_local', 'kind': 'answer', 'title': '例1解析', 'path': alocal, 'question_local_id': 'LQ_local'},
        ])
        for name in [qlocal, alocal]:
            report['inventory'][name] = sha((self.chunks / name).read_bytes())
        report['book']['inventory_sha256'] = sha(json.dumps(report['inventory'], sort_keys=True))
        put(self.chunks, 'chunking-report.json', packed(seal_chunks(report)))
        source_path = self.vault / f'Mathmap/.mathmap-linker/sources/{SID}.json'
        source = json.loads(source_path.read_text())
        source['units'].update({'old-q': {'id': qid, 'kind': 'question', 'destination': qpath},
                                'old-a': {'id': aid, 'kind': 'answer', 'destination': apath}})
        source_path.write_bytes(packed(source))
        ledger_rel = 'Mathmap/.mathmap-linker/exercise-number-ledger.json'
        put(self.vault, ledger_rel, packed({'version': 1, 'subjects': {'070': {'next_question': 10, 'next_answer': 4}},
              'assignments': {'question:old': {'id': qid, 'kind': 'question', 'subject_code': '070', 'status': 'active'},
                              'answer:old': {'id': aid, 'kind': 'answer', 'question_id': qid, 'subject_code': '070', 'status': 'active'}}}))
        registry_path = self.vault / 'Mathmap/.mathmap-linker/import-registry.json'
        registry = json.loads(registry_path.read_text())
        for name in [qpath, apath, ledger_rel, source_path.relative_to(self.vault).as_posix()]:
            registry['files'][name] = sha((self.vault / name).read_bytes())
            registry['owners'][name] = [SID]
        registry_path.write_bytes(packed(registry))
        baseline, review = self.baseline_review()
        review['groups'].extend([
            {'action':'replace','old_ids':[qid],'new_local_ids':['LQ_local'],'survivors':{'LQ_local':qid},'reason':'Exact same mathematical question.','evidence':[{'excerpt':qbody}]},
            {'action':'retire','old_ids':[aid],'new_local_ids':[],'reason':'Version legacy independent A identity to the required Q-bound naming contract.','evidence':[{'excerpt':abody}]},
            {'action':'new','old_ids':[],'new_local_ids':['LA_local'],'reason':'Mechanical bound replacement for the explicitly retired legacy answer.','evidence':[{'excerpt':abody}]},
        ])
        bound='A'+qid[1:]+'-01';bound_path=f'Mathmap/习题/解析/{bound}.md'
        review['retirements'].append({'path':apath,'sha256':sha((self.vault/apath).read_bytes()),'redirect_to':bound_path,'reason':'Approved legacy answer version transition.'})
        review['redirects'][apath]=bound_path
        self.apply_review(baseline,review)
        ledger=json.loads((self.vault/ledger_rel).read_text())
        self.assertEqual(ledger['assignments']['question:old']['id'],qid)
        self.assertEqual(ledger['assignments']['answer:old']['status'],'retired')
        self.assertEqual(ledger['subjects']['070']['next_question'],10)
        self.assertEqual(ledger['subjects']['070']['next_answer'],4)
        self.assertTrue((self.vault/bound_path).is_file());self.assertFalse((self.vault/apath).exists())
        self.assertIn(qid,(self.vault/bound_path).read_text())

    def add_external_concept(self,old_label=None):
        cid='C00000000000999';path='Mathmap/概念或公式/已有概念.md';new='概念或公式/概念/概念-已有概念.md'
        label=old_label or '测试教材'
        put(self.vault,path,'---\nid: "'+cid+'"\nkind: "concept_formula"\n来源: '+json.dumps([label],ensure_ascii=False)+'\n教师说明: "Retain metadata"\n---\n\nPreviously reviewed source definition.\n')
        ownership=f'Mathmap/.mathmap-linker/concept-ownership/{KID}.json'
        put(self.vault,ownership,packed({'knowledge_id':KID,'concepts':[{'id':cid,'path':path,'title':'已有概念'}]}))
        incoming='Current source definition.'
        put(self.chunks,new,'---\nlocal_id: "LC_existing"\nkind: "concept_formula"\ntitle: "已有概念"\n---\n\n'+incoming+'\n')
        report=json.loads((self.chunks/'chunking-report.json').read_text())
        report['atoms'].append({'local_id':'LC_existing','kind':'concept_formula','title':'已有概念','path':new,'subtype':'concept','body_sha256':sha(incoming)})
        report['inventory'][new]=sha((self.chunks/new).read_bytes())
        report['book']['inventory_sha256']=sha(packed(report['inventory']))
        report['concept_ownership']['LK_new']['concept_local_ids']=['LC_existing']
        report['article_reviews']['LK_new']['concepts']=[{'local_id':'LC_existing','title':'已有概念','category':'概念','excerpt':incoming}]
        put(self.chunks,'chunking-report.json',packed(seal_chunks(report)))
        b,r=self.baseline_review()
        r['groups'].append({'action':'new','old_ids':[],'new_local_ids':['LC_existing'],'reason':'Reuse a formerly unregistered C from source K ownership, not a new mathematical identity.','evidence':[{'excerpt':incoming}]})
        r['existing_concept_bindings']={'LC_existing':{'id':cid,'destination':path,'sha256':sha((self.vault/path).read_bytes()),'source_knowledge_id':KID,'reason':'Direct prior K concept ownership, confirmed same mathematical definition.'}}
        r['reviewed_current_versions']={path:self.current_review(path,'LC_existing')}
        return cid,path,ownership,b,r

    def test_unregistered_existing_concept_reuses_cid_and_archives_old_ownership(self):
        cid,path,ownership,b,r=self.add_external_concept()
        self.apply_review(b,r)
        self.assertIn(cid,(self.vault/path).read_text());self.assertIn('Retain metadata',(self.vault/path).read_text())
        self.assertIn('Current source definition.',(self.vault/path).read_text())
        reg=json.loads((self.vault/'Mathmap/.mathmap-linker/import-registry.json').read_text())
        self.assertIn(SID,reg['owners'][path])
        old_metadata=list((self.vault/'Mathmap/.mathmap-linker/source-history').rglob('current-metadata/Mathmap/.mathmap-linker/concept-ownership/'+KID+'.json'))
        self.assertEqual(len(old_metadata),1);self.assertIn(cid,old_metadata[0].read_text())

    def test_existing_concept_without_exact_old_k_ownership_is_rejected(self):
        cid,path,ownership,b,r=self.add_external_concept()
        r['existing_concept_bindings']['LC_existing']['source_knowledge_id']='Kunknown'
        with self.assertRaisesRegex(ValueError,'ownership'):migration.plan(self.vault,b,r)

    def test_existing_other_source_concept_requires_append_and_preserves_prior_words(self):
        cid,path,ownership,b,r=self.add_external_concept('Another source')
        with self.assertRaisesRegex(ValueError,'Other-source'):migration.plan(self.vault,b,r)
        r['reviewed_current_versions'][path]['append_source_label']='测试教材'
        self.apply_review(b,r);text=(self.vault/path).read_text()
        self.assertIn('## Another source\n\nPreviously reviewed source definition.',text)
        self.assertIn('## 测试教材\n\nCurrent source definition.',text)

    def test_intrinsic_problem_activity_and_optional_metadata_are_preserved(self):
        path='问题袋/阅读与思考-数学问题.md'
        put(self.chunks,path,'---\nlocal_id: "LP_reading"\nkind: "problem"\ntitle: "数学问题"\nsource_activity_label: "阅读与思考"\noptional: true\n---\n\nExplore this mathematical question.\n')
        report=json.loads((self.chunks/'chunking-report.json').read_text())
        report['atoms'].append({'local_id':'LP_reading','kind':'problem','title':'数学问题','path':path,'activity_prefix':'阅读与思考','motivates':[]})
        report['inventory'][path]=sha((self.chunks/path).read_bytes());report['book']['inventory_sha256']=sha(packed(report['inventory']))
        put(self.chunks,'chunking-report.json',packed(seal_chunks(report)))
        b,r=self.baseline_review();r['groups'].append({'action':'new','old_ids':[],'new_local_ids':['LP_reading'],'reason':'Reading activity from the source.','evidence':[{'excerpt':'Explore this mathematical question.'}]})
        self.apply_review(b,r)
        text=(self.vault/('Mathmap/'+path)).read_text()
        self.assertIn('source_activity_label: "阅读与思考"',text);self.assertIn('optional: true',text)

    def add_exposition_view(self,parent='LK_new'):
        path='知识串联/测试体系/教学讲解/讲解片段-斜率-01.md';body='A source-verbatim partial explanation.'
        put(self.chunks,path,'---\nlocal_id: "LX1"\nnode_type: "organizer"\norganizer_role: "source-exposition-view"\nknowledge_local_id: "'+parent+'"\n---\n\n'+body+'\n')
        report=json.loads((self.chunks/'chunking-report.json').read_text())
        report['exposition_views']=[{'local_id':'LX1','kind':'exposition-view','organizer_role':'source-exposition-view','knowledge_local_id':parent,'lesson_key':'lesson-slope','path':path,'source_ranges':[[1,1]],'body_sha256':sha(body)}]
        report['inventory'][path]=sha((self.chunks/path).read_bytes());report['book']['inventory_sha256']=sha(packed(report['inventory']))
        put(self.chunks,'chunking-report.json',packed(seal_chunks(report)))
        return path,body

    def test_exposition_view_uses_parent_global_kid_without_allocating_new_math_identity(self):
        path,body=self.add_exposition_view()
        b,r=self.baseline_review();p=self.apply_review(b,r)
        text=(self.vault/('Mathmap/'+path)).read_text()
        self.assertIn('organizer_role: "source-exposition-view"',text)
        self.assertIn('title: "讲解片段-斜率-01"',text)
        self.assertIn('knowledge_id: "'+KID+'"',text)
        self.assertIn('knowledge_ids: ["'+KID+'"]',text)
        self.assertNotIn('knowledge_local_id:',text);self.assertIn(body,text)
        ledger=json.loads((self.vault/'Mathmap/.mathmap-linker/knowledge-number-ledger.json').read_text())
        self.assertEqual(ledger['next_number'],18)
        manifest=p['exposition_views'];self.assertEqual(len(manifest),1)
        self.assertEqual(manifest[0]['knowledge_id'],KID)
        self.assertEqual(manifest[0]['sha256'],sha((self.vault/manifest[0]['path']).read_bytes()))
        source=json.loads((self.vault/f'Mathmap/.mathmap-linker/sources/{SID}.json').read_text())
        self.assertEqual(source['exposition_views'][0]['path'],'Mathmap/'+path)
        self.assertEqual(source['source_format'],'book-chunks-v2')
        self.assertEqual(source['source_id'],SID)
        self.assertEqual(source['active_lessons'],p['active_lessons'])
        self.assertEqual(source['exposition_views'],p['exposition_views'])
        for entry in source['active_lessons']+source['exposition_views']:
            self.assertEqual(entry['sha256'],sha((self.vault/entry['path']).read_bytes()))
        self.assertEqual(source['exposition_views'][0]['local_id'],'LX1')
        self.assertEqual(source['exposition_views'][0]['lesson_key'],'lesson-slope')

    def test_exposition_view_with_nonexistent_parent_fails_before_write(self):
        self.add_exposition_view('LK_missing')
        b,r=self.baseline_review();before=self.snapshot()
        with self.assertRaisesRegex(ValueError,'exposition'):migration.plan(self.vault,b,r)
        self.assertEqual(before,self.snapshot())

    def test_bounded_book_annotation_links_redirect_once_and_replay(self):
        prefix='Teacher [slope](../知识点/斜率.md).\n\n<!-- BEGIN nav -->'
        suffix='<!-- END nav -->\n\nEnd note.'
        put(self.vault,OLD_ORG,prefix+'\n\nOld navigation.\n\n'+suffix+'\n');self.sync(OLD_ORG)
        b,r=self.baseline_review();r['organizer_merges']={OLD_ORG:{'mode':'managed-block','begin':'<!-- BEGIN nav -->','end':'<!-- END nav -->','sha256':sha((self.vault/OLD_ORG).read_bytes()),'reason':'Replace source navigation, preserve the teacher link.'}}
        self.apply_review(b,r)
        from urllib.parse import unquote
        self.assertIn('Teacher [slope](../知识点/知识点-斜率.md).',unquote((self.vault/OLD_ORG).read_text()))

if __name__=='__main__':unittest.main()
