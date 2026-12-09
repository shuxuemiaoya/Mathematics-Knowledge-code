"""Regressions from reviewed production-shape Canvas migration failures."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import hashlib,json,tempfile,unittest,zipfile

import migrate_source_canvases as migration
import test_migrate_source_canvases as canvas_fixtures

sha=lambda raw:hashlib.sha256(raw).hexdigest()
def write_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')

class CanvasMigrationSafety(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.vault,self.chunk=canvas_fixtures.TestMigrateSourceCanvases()._setup_vault_and_chunk(self.root)
        self.mm=self.vault/'Mathmap'
        self.source=self.mm/'.mathmap-linker/sources/rja-test.json'
        self.lesson=self.mm/'知识串联/人教A-测试/第一章/1.1 集合/集合的概念.md'
        self.canvas=self.mm/'canvas/四层/人教A-测试/canvas-集合的概念.canvas'

    def snapshot(self):
        return {p.relative_to(self.vault).as_posix():p.read_bytes() for p in self.vault.rglob('*') if p.is_file()}

    def sync_package(self):
        inventory={p.relative_to(self.chunk).as_posix():sha(p.read_bytes()) for p in self.chunk.rglob('*')
                   if p.is_file() and p.name!='chunking-report.json'}
        report=json.loads((self.chunk/'chunking-report.json').read_text())
        report.update({'inventory':inventory,'canvas_files':sorted(p for p in inventory if p.endswith('.canvas'))})
        write_json(self.chunk/'chunking-report.json',report)
        record=json.loads(self.source.read_text());record['input_inventory']=inventory;write_json(self.source,record)

    def test_explicit_reviewed_mapping_wins_over_existing_same_name_for_all_link_forms(self):
        old='Mathmap/知识点/知识点-集合的概念.md'
        new='Mathmap/知识点/知识点-集合的概念（教材讲解）.md'
        (self.vault/new).write_bytes((self.vault/old).read_bytes())
        record=json.loads(self.source.read_text())
        record['local_to_global_paths']={old.removeprefix('Mathmap/'):new}
        write_json(self.source,record)
        mapping=migration._load_source_path_mapping(record,'Mathmap')
        for raw in [old,old[:-3],old.removeprefix('Mathmap/'),old.removeprefix('Mathmap/')[:-3],
                    '../../../知识点/知识点-集合的概念.md']:
            with self.subTest(raw=raw):
                actual=migration._resolve_chunk_target(raw,'canvas/四层/人教A-测试/canvas-集合的概念.canvas',
                    self.chunk.resolve(),self.vault,'Mathmap',mapping,{}, {old,new},
                    {Path(old).stem:[old],Path(new).stem:[new]})
                self.assertEqual(actual,new)

    def test_rewritten_text_and_metadata_use_reviewed_destination_without_geometry_changes(self):
        new='Mathmap/知识点/知识点-集合的概念（教材讲解）.md'
        (self.vault/new).write_bytes((self.mm/'知识点/知识点-集合的概念.md').read_bytes())
        record=json.loads(self.source.read_text());record['local_to_global_paths']={'知识点/知识点-集合的概念.md':new}
        write_json(self.source,record)
        original=json.loads((self.chunk/'canvas/四层/人教A-测试/canvas-集合的概念.canvas').read_text())
        result=migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
        self.assertEqual(result['unresolved_links'],[])
        node=json.loads(self.canvas.read_text())['nodes'][0]
        self.assertEqual(node['mathmap_file'],new)
        self.assertIn('[[Mathmap/知识点/知识点-集合的概念（教材讲解）|',node['text'])
        for key in ['id','type','x','y','width','height']:
            self.assertEqual(node[key],original['nodes'][0][key])

    def test_unregistered_existing_canvas_blocks_without_force_and_preserves_every_file(self):
        manual={'nodes':[{'id':'manual','type':'text','text':'教师批注','x':999,'y':333,'width':400,'height':240}], 'edges':[]}
        write_json(self.canvas,manual);before=self.snapshot()
        for apply in [False,True]:
            result=migration.migrate_source_canvases(self.vault,self.chunk,apply=apply)
            self.assertEqual(result['status'],'blocked_conflicts')
            self.assertEqual(result['conflicts'][0]['reason'],'destination_unregistered')
            self.assertEqual(self.snapshot(),before)

    def test_registered_clean_canvas_updates(self):
        write_json(self.canvas,{'nodes':[],'edges':[]})
        write_json(self.mm/'.mathmap-linker/source-canvas-registry.json',{
            'version':1,'sources':{},'files':{'Mathmap/'+self.canvas.relative_to(self.mm).as_posix():sha(self.canvas.read_bytes())}})
        self.assertTrue(migration.migrate_source_canvases(self.vault,self.chunk,apply=True)['applied'])
        self.assertEqual(migration.migrate_source_canvases(self.vault,self.chunk)['total_writes'],0)

    def test_existing_explicit_force_option_is_preserved(self):
        write_json(self.canvas,{'nodes':[],'edges':[]})
        self.assertTrue(migration.migrate_source_canvases(self.vault,self.chunk,apply=True,force=True)['applied'])

    def test_only_active_lesson_changes_and_source_manifest_and_registry_hashes_follow(self):
        legacy=self.mm/'知识串联/人教A-测试/历史保留/集合的概念.md'
        legacy.parent.mkdir(parents=True);legacy.write_bytes(self.lesson.read_bytes());old=legacy.read_bytes()
        view=self.mm/'知识串联/人教A-测试/讲解视图/集合的概念.md'
        view.parent.mkdir(parents=True);view.write_text('---\norganizer_role: source-exposition-view\n---\n旧教学讲解。\n')
        old_view=view.read_bytes()
        lrel=self.lesson.relative_to(self.vault).as_posix();srel=self.source.relative_to(self.vault).as_posix()
        write_json(self.mm/'.mathmap-linker/import-registry.json',{'version':1,'sources':{},'owners':{},
            'files':{lrel:sha(self.lesson.read_bytes()),srel:sha(self.source.read_bytes())}})
        migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
        self.assertEqual(legacy.read_bytes(),old);self.assertEqual(view.read_bytes(),old_view)
        source=json.loads(self.source.read_text());registry=json.loads((self.mm/'.mathmap-linker/import-registry.json').read_text())
        self.assertEqual(source['active_lessons'][0]['sha256'],sha(self.lesson.read_bytes()))
        self.assertEqual(registry['files'][lrel],sha(self.lesson.read_bytes()))
        self.assertEqual(registry['files'][srel],sha(self.source.read_bytes()))
        self.assertEqual(migration.migrate_source_canvases(self.vault,self.chunk)['total_writes'],0)

    def test_missing_active_manifest_never_falls_back_to_system_glob(self):
        record=json.loads(self.source.read_text());record.pop('active_lessons');write_json(self.source,record)
        before=self.lesson.read_bytes();migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
        self.assertEqual(self.lesson.read_bytes(),before)

    def test_active_lesson_hash_drift_blocks_whole_transaction(self):
        self.lesson.write_text(self.lesson.read_text()+'\n教师批注。\n');before=self.snapshot()
        result=migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
        self.assertEqual(result['status'],'blocked_conflicts')
        self.assertTrue(any(c['reason']=='active_lesson_hash_drift' for c in result['conflicts']))
        self.assertEqual(self.snapshot(),before)

    def test_explicit_source_lesson_link_disambiguates_duplicate_l4_stems(self):
        cp=self.chunk/'canvas/四层/另一目录/canvas-集合的概念.canvas';cp.parent.mkdir(parents=True)
        cp.write_bytes((self.chunk/'canvas/四层/人教A-测试/canvas-集合的概念.canvas').read_bytes())
        self.sync_package()
        result=migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
        self.assertTrue(result['applied'])
        self.assertIn('[[Mathmap/canvas/四层/人教A-测试/canvas-集合的概念.canvas]]',self.lesson.read_text())
        self.assertNotIn('另一目录',self.lesson.read_text())

    def test_explicit_backup_contains_exact_originals_of_every_mutated_metadata_file(self):
        source_reg=self.mm/'.mathmap-linker/source-canvas-registry.json'
        write_json(source_reg,{'version':1,'files':{},'sources':{'rja-test':{'custom_proof':'保留'}},'preserved_edits':['原记录']})
        ireg=self.mm/'.mathmap-linker/import-registry.json'
        write_json(ireg,{'version':1,'sources':{},'owners':{},'files':{
            self.source.relative_to(self.vault).as_posix():sha(self.source.read_bytes()),
            self.lesson.relative_to(self.vault).as_posix():sha(self.lesson.read_bytes())}})
        originals={p.relative_to(self.vault).as_posix():p.read_bytes() for p in [source_reg,ireg,self.source,self.lesson]}
        backup=self.root/'explicit-backup'
        migration.migrate_source_canvases(self.vault,self.chunk,apply=True,backup_dir=backup)
        for rel,raw in originals.items():self.assertEqual((backup/rel).read_bytes(),raw)
        manifest=json.loads((backup/'manifest.json').read_text())
        for e in manifest['files']:
            if e['before_sha256'] is not None:self.assertEqual(sha((backup/e['path']).read_bytes()),e['before_sha256'])
            self.assertEqual(sha((self.vault/e['path']).read_bytes()),e['after_sha256'])
        after=json.loads(source_reg.read_text())
        self.assertEqual(after['preserved_edits'],['原记录']);self.assertEqual(after['sources']['rja-test']['custom_proof'],'保留')

    def test_failure_after_metadata_write_rolls_back_every_output(self):
        before=self.snapshot();original=migration._atomic_write_bytes;count=0
        def fail_once(path,payload):
            nonlocal count
            count+=1
            if count==5:raise OSError('injected metadata write failure')
            return original(path,payload)
        with patch.object(migration,'_atomic_write_bytes',side_effect=fail_once):
            with self.assertRaisesRegex(OSError,'injected'):migration.migrate_source_canvases(self.vault,self.chunk,apply=True,backup_dir=self.root/'failure-backup')
        self.assertEqual(self.snapshot(),before)

    def test_complete_yaml_field_replacement_preserves_other_multiline_fields_comments_and_body(self):
        for sequence in ['  - "[[旧图.canvas]]"\n  - "[[另一旧图.canvas]]"\n','- "[[旧图.canvas]]"\n']:
            raw='---\ntitle: 集合\ncanvas:\n'+sequence+'# 教师画布备注\n自定义: |\n  第一行\n  第二行\n---\n\n正文。\n'
            actual=migration._update_lesson_canvas_yaml(raw,'Mathmap/canvas/新图.canvas')
            self.assertNotIn('旧图',actual);self.assertNotIn('另一旧图',actual)
            self.assertIn('# 教师画布备注\n自定义: |\n  第一行\n  第二行\n',actual)
            self.assertTrue(actual.endswith('---\n\n正文。\n'))
            self.assertEqual(migration._update_lesson_canvas_yaml(actual,'Mathmap/canvas/新图.canvas'),actual)

    def test_yaml_crlf_bom_and_duplicate_or_inline_comment_are_safe(self):
        raw='\ufeff---\r\ncanvas:\r\n  - old\r\ntitle: 集合\r\n---\r\n正文。\r\n'
        actual=migration._update_lesson_canvas_yaml(raw,'Mathmap/canvas/新图.canvas')
        self.assertTrue(actual.startswith('\ufeff---\r\n'));self.assertTrue(actual.endswith('title: 集合\r\n---\r\n正文。\r\n'))
        for fm in ['canvas: old # 教师说明\n','canvas: old\ncanvas: another\n']:
            with self.assertRaises(ValueError):migration._update_lesson_canvas_yaml('---\n'+fm+'---\n正文。','new')

    def test_declared_canvas_package_does_not_require_canvas_writes_in_atomic_migration(self):
        import test_reviewed_chunks_migration as fixtures
        from import_book_chunks import BookChunksImport
        import reviewed_chunks_migration as atomic
        root=self.root/'atomic';root.mkdir();vault,chunks,report=fixtures.make_fixture(root)
        canvas='canvas/一层/canvas-测试体系.canvas'
        fixtures.put(chunks,canvas,json.dumps({'nodes':[],'edges':[]}))
        lesson='知识串联/测试体系/斜率课时.md'
        fixtures.put(chunks,lesson,'---\ntitle: "斜率课时"\ncanvas:\n  - "[['+canvas+']]"\n---\n\n![](../../知识点/知识点-斜率.md)\n')
        report['lessons']=[{'lesson_key':'slope','title':'斜率课时','path':lesson,'knowledge_local_ids':['LK_new']}]
        report['inventory'][lesson]=fixtures.sha((chunks/lesson).read_bytes())
        report['canvas_included']=True
        report['canvas_files']=[canvas]
        report['inventory'][canvas]=fixtures.sha((chunks/canvas).read_bytes())
        report['book']['inventory_sha256']=fixtures.sha(json.dumps(report['inventory'],sort_keys=True))
        fixtures.put(chunks,'chunking-report.json',fixtures.packed(fixtures.seal_chunks(report)))
        baseline,review=fixtures.ReviewedChunksMigrationTests.baseline_review(SimpleNamespace(vault=vault,chunks=chunks),keep_paths=True)
        plan=atomic.plan(vault,baseline,review)
        self.assertFalse(any(e['path'].endswith('.canvas') for e in plan['writes']))
        atomic.apply(vault,plan,root/'backup')
        before_lesson=(vault/'Mathmap'/lesson).read_bytes()
        migrated=migration.migrate_source_canvases(vault,chunks,apply=True,backup_dir=root/'canvas-backup')
        self.assertTrue(migrated['applied'])
        self.assertEqual((vault/'Mathmap'/lesson).read_bytes(),before_lesson)
        repeat=BookChunksImport(vault,chunks).report()
        self.assertEqual(repeat['source_canvas_files'],[canvas])
        self.assertEqual(repeat['summary']['create'],0);self.assertEqual(repeat['summary']['update'],0)
        self.assertEqual(repeat['errors'],[]);self.assertEqual(repeat['conflicts'],[])
        self.assertEqual(migration.migrate_source_canvases(vault,chunks)['total_writes'],0)
        source=json.loads((vault/f'Mathmap/.mathmap-linker/sources/{fixtures.SID}.json').read_text())
        self.assertEqual(source['active_lessons'][0]['sha256'],sha(before_lesson))
        with zipfile.ZipFile(vault/f'Mathmap/.mathmap-linker/source-archives/{fixtures.SID}.zip') as archive:
            for rel,h in report['inventory'].items():self.assertEqual(sha(archive.read(rel)),h)

    def test_l1_l2_l4_source_list_is_preserved_in_order_on_active_lesson(self):
        l2='canvas/二层/人教A-测试/canvas-章图（教材原序）.canvas'
        write_json(self.chunk/l2,{'nodes':[],'edges':[]})
        lesson=next((self.chunk/'知识串联').rglob('*.md'))
        text=lesson.read_text();start=text.index('canvas:');end=text.index('\n---',start)
        targets=['canvas/一层/canvas-人教A-测试.canvas',l2,'canvas/四层/人教A-测试/canvas-集合的概念.canvas']
        lesson.write_text(text[:start]+'canvas: '+json.dumps(['[['+p+']]' for p in targets],ensure_ascii=False)+text[end:])
        self.sync_package();migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
        desired='canvas: '+json.dumps(['[[Mathmap/'+p+']]' for p in targets],ensure_ascii=False)
        self.assertIn(desired,self.lesson.read_text())
        self.assertEqual(migration.migrate_source_canvases(self.vault,self.chunk)['total_writes'],0)

    def test_unknown_or_outside_source_lesson_canvas_is_rejected_without_writes(self):
        lesson=next((self.chunk/'知识串联').rglob('*.md'));original=lesson.read_text()
        for target in ['canvas/四层/不存在.canvas','../escape.canvas','Mathmap/canvas/任意旧图.canvas']:
            lesson.write_text(original.replace('canvas/四层/人教A-测试/canvas-集合的概念.canvas',target))
            self.sync_package();before=self.snapshot()
            with self.assertRaisesRegex(ValueError,'undeclared'):migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
            self.assertEqual(self.snapshot(),before)

    def test_declared_canvas_list_and_inventory_and_source_format_are_strict(self):
        report=json.loads((self.chunk/'chunking-report.json').read_text());record=json.loads(self.source.read_text())
        for change in ['extra_file','wrong_hash','exercise_tree']:
            bad_report=json.loads(json.dumps(report));bad_record=json.loads(json.dumps(record))
            if change=='extra_file':bad_report['canvas_files'].append('canvas/一层/unknown.canvas')
            elif change=='wrong_hash':
                canvas=bad_report['canvas_files'][0];bad_report['inventory'][canvas]='0'*64;bad_record['input_inventory']=bad_report['inventory']
            else:bad_record['source_format']='exercise-tree'
            write_json(self.chunk/'chunking-report.json',bad_report);write_json(self.source,bad_record);before=self.snapshot()
            with self.assertRaises(ValueError):migration.migrate_source_canvases(self.vault,self.chunk,apply=True)
            self.assertEqual(self.snapshot(),before)

if __name__=='__main__':unittest.main()
