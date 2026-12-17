from pathlib import Path
import sys,json,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from init_chunks import init_chunks_profile
from chunks_core import atomic_write_json,sha256_file
from plan_structure import finalize_structure
from chunk_book import finalize_chunks
from teaching_hierarchy import validate_teaching_hierarchy
from subject_canvas_view import add_subject_references
from subject_profiles import subject_keys,subject_identity
from subject_review import review_payload
import subject_profiles

class SubjectHierarchyTests(unittest.TestCase):
    def test_phenomenon_without_question_mark_motivates_knowledge(self):
        from run_chunks_pipeline import run_pipeline
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            source = root / 'physics.md'
            observation = '摩擦过的琥珀能够吸引轻小物体。'
            definition = '自然界中有正电荷和负电荷两种电荷。'
            source.write_text('# 第一章 电荷\n## 1.1 电荷\n### 电荷的种类\n'
                              + observation + '\n' + definition + '\n', encoding='utf-8')
            staging, out = root / 'stage', root / 'out'
            code, _ = run_pipeline(staging, out, source=source, source_id='phenomenon-test',
                                   source_label='物理教材', system_name='物理教材', subject='physics',
                                   layout_contract='hierarchical-v1')
            self.assertEqual(code, 2)
            atomic_write_json(staging / 'structure-review.json', {
                'review_method': 'llm', 'profile_sha256': sha256_file(staging / 'chunks-profile.json'),
                'raw_markdown_sha256': sha256_file(staging / 'book.raw.md'),
                'chapters': [{'key': 'ch', 'title': '第一章 电荷', 'heading_lines': [1],
                              'sections': [{'key': 'sec', 'title': '1.1 电荷', 'heading_lines': [2],
                                            'lessons': [{'key': 'lesson', 'title': '电荷的种类',
                                                         'heading_lines': [3], 'content_range': [4, 5],
                                                         'learning_objective': '认识两种电荷。'}]}]}]})
            self.assertEqual(run_pipeline(staging, out)[0], 2)
            atomic_write_json(staging / 'chunk-decisions.json', {
                'review_method': 'llm', 'structure_final_sha256': sha256_file(staging / 'structure-final.json'),
                'raw_markdown_sha256': sha256_file(staging / 'book.raw.md'),
                'atoms': [
                    {'local_id': 'LP_observe', 'kind': 'problem', 'problem_role': 'phenomenon',
                     'activity_prefix': '观察', 'title': '琥珀吸引轻小物体', 'scope_key': 'sec',
                     'lesson_key': 'lesson', 'placement': 'leading-problem', 'source_range': [4, 4],
                     'role_spans': [{'role': 'context', 'source_range': [4, 4]}],
                     'reason': '真实现象为认识电荷提供情境，不编造问句。'},
                    {'local_id': 'LK_charge', 'kind': 'knowledge', 'title': '电荷的种类',
                     'scope_key': 'sec', 'lesson_key': 'lesson', 'placement': 'teaching',
                     'source_range': [5, 5], 'role_spans': [{'role': 'exposition', 'source_range': [5, 5]}],
                     'learning_objective': '认识两种电荷。', 'reason': '独立完整定义。',
                     'independence_review': {'subject': 'closed', 'can_study_independently': True,
                                             'rationale': '完整陈述两种电荷。'}}],
                'lesson_layouts': {'lesson': [
                    {'type': 'heading', 'level': 2, 'text': '观察现象'},
                    {'type': 'embed', 'local_id': 'LP_observe'},
                    {'type': 'heading', 'level': 2, 'text': '知识讲解'},
                    {'type': 'heading', 'level': 3, 'text': '电荷的种类'},
                    {'type': 'embed', 'local_id': 'LK_charge'}]}})
            code, result = run_pipeline(staging, out)
            self.assertEqual(code, 2, result)
            atomic_write_json(staging / 'semantics-review.json', {
                'review_method': 'llm', 'chunk_final_sha256': sha256_file(staging / 'chunk-final.json'),
                'knowledge_semantics': [{'knowledge_local_id': 'LK_charge',
                                        'focus': {'text': definition, 'excerpt': definition}, 'concepts': []}],
                'relations': [{'type': 'motivates', 'from_local_id': 'LP_observe', 'to_local_id': 'LK_charge',
                               'evidence': {'source_range': [4, 5], 'rationale': '琥珀吸引现象引出电荷分类。'}}]})
            code, result = run_pipeline(staging, out)
            self.assertEqual(code, 0, result)
            report = json.loads((out / 'chunking-report.json').read_text())
            atom = next(a for a in report['atoms'] if a['local_id'] == 'LP_observe')
            self.assertEqual(atom['problem_role'], 'phenomenon')
            text = (out / atom['path']).read_text()
            self.assertIn(observation, text)
            self.assertNotIn('？', text)
            self.assertIn('引出知识点:', text)
            self.assertIn('知识点-电荷的种类', text)

    def test_flat_layout_is_rejected_and_nested_layout_is_valid(self):
        atoms=[{'canonical_local_id':'LK_a','kind':'knowledge'}]
        errors=[]
        validate_teaching_hierarchy({'l':[{'type':'heading','level':2,'text':'对象甲'},{'type':'embed','local_id':'LK_a'}]},atoms,errors)
        self.assertTrue(errors)
        errors=[]
        validate_teaching_hierarchy({'l':[{'type':'heading','level':2,'text':'知识讲解'},{'type':'heading','level':3,'text':'对象甲'},{'type':'embed','local_id':'LK_a'}]},atoms,errors)
        self.assertEqual(errors,[])

    def test_new_subject_is_registered_without_a_core_branch(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);cfg=json.loads(subject_profiles.PROFILE_FILE.read_text())
            cfg['science_test']={'code':'991','master_canvas':'science.canvas','local_only':True}
            path=root/'subjects.json';path.write_text(json.dumps(cfg));source=root/'source.md';source.write_text('新学科教材正文。\n')
            with patch.object(subject_profiles,'PROFILE_FILE',path):
                self.assertIn('science_test',subject_keys())
                result=init_chunks_profile(source,root/'stage',root/'out',source_id='test-science',source_label='教材',system_name='教材',subject='science_test',layout_contract='hierarchical-v1')
                self.assertEqual(result['book']['subject_code'],'991')
                self.assertEqual(result['book']['layout_contract'],'hierarchical-v1')

    def test_whole_reading_owns_source_without_a_fake_knowledge_atom(self):
        with tempfile.TemporaryDirectory() as t:
            r=Path(t);src=r/'source.md';src.write_text('# 第一章\n## 科学漫步\n完整的阅读正文。\n结语与事实说明。\n');st=r/'st'
            init_chunks_profile(src,st,r/'out',source_id='reading-only',source_label='教材',system_name='教材')
            atomic_write_json(st/'structure-review.json',{'review_method':'llm','profile_sha256':sha256_file(st/'chunks-profile.json'),'raw_markdown_sha256':sha256_file(st/'book.raw.md'),'chapters':[{'key':'ch','title':'第一章','heading_lines':[1],'sections':[],'extension_units':[{'key':'read','title':'科学漫步','heading_lines':[2],'content_range':[3,4],'presentation':'whole-source','unit_role':'reading'}]}]})
            finalize_structure(st/'chunks-profile.json',st/'structure-review.json',st)
            atomic_write_json(st/'chunk-decisions.json',{'review_method':'llm','structure_final_sha256':sha256_file(st/'structure-final.json'),'raw_markdown_sha256':sha256_file(st/'book.raw.md'),'atoms':[]})
            result=finalize_chunks(st/'structure-final.json',st/'chunk-decisions.json',st)
            self.assertEqual(result['status'],'passed');self.assertEqual(result['atoms'],[])

    def test_derived_atoms_stay_inside_knowledge_cards(self):
        data={'nodes':[{'id':'k','type':'text','text':'[[知识点/知识点-对象|对象]]','x':0,'y':0,'width':330,'height':240}],'edges':[]}
        report={'book':{'subject_code':'080','subject_profile':subject_identity('physics')},'atoms':[{'local_id':'LK_x','path':'知识点/知识点-对象.md'},{'local_id':'LM_x','kind':'model','path':'物理模型/物理模型-对象.md','title':'对象'}],'subject_review':{'cards':[{'local_id':'LM_x','kind':'model','knowledge_local_id':'LK_x'}]}}
        self.assertEqual(add_subject_references(data,report),1);self.assertEqual(len(data['nodes']),1);self.assertEqual(add_subject_references(data,report),0)
        self.assertIn('物理模型',data['nodes'][0]['text'])

    def test_conflicting_legacy_review_is_not_silently_accepted(self):
        with self.assertRaises(ValueError):review_payload({'subject_review':{'cards':[]},'physics_review':{'cards':[1]}})
