import copy,hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from test_import_book_chunks import _produce_sample_chunk_package
from import_book_chunks import BookChunksImport,_split_frontmatter,_parse_yaml_map
sha=lambda b:hashlib.sha256(b).hexdigest()
class TestSealedChunksReplay(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.chunks=_produce_sample_chunk_package(cls.root)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def setUp(self):
  self.case=tempfile.TemporaryDirectory();self.v=Path(self.case.name);(self.v/'Mathmap').mkdir()
 def tearDown(self):self.case.cleanup()
 def mutate(self,p,text):
  f=self.v/p;f.write_text(text);r=self.v/'Mathmap/.mathmap-linker/import-registry.json';d=json.loads(r.read_bytes());d['files'][p]=sha(f.read_bytes());r.write_text(json.dumps(d,ensure_ascii=False))
 def initial(self,shared=False):
  if shared:
   p=BookChunksImport(self.v,self.chunks);u=p.units['LC_slope'];dest=u['destination'];raw=p.outputs[dest].decode().replace('高中选择性必修 第一册·人教A版数学','旧教材');f=self.v/dest;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(raw)
   r=self.v/'Mathmap/.mathmap-linker/import-registry.json';r.parent.mkdir(parents=True,exist_ok=True);r.write_text(json.dumps({'version':1,'sources':{},'files':{dest:sha(f.read_bytes())},'owners':{dest:['old-source']}}))
   review={'shared_bindings':{'LC_slope':{'id':u['global_id'],'destination':dest,'sha256':sha(f.read_bytes())}}};p=BookChunksImport(self.v,self.chunks,merge_review=review)
  else:p=BookChunksImport(self.v,self.chunks)
  p.apply();return p
 def repeat_zero(self):
  r=BookChunksImport(self.v,self.chunks).report();self.assertFalse(r['errors']);self.assertFalse(r['conflicts']);self.assertEqual(r['summary']['create']+r['summary']['update'],0)
 def test_shared_repeat_inherits_review_without_duplicate(self):
  p=self.initial(True);self.repeat_zero();dest=p.units['LC_slope']['destination'];self.assertEqual((self.v/dest).read_text().count('## 高中选择性必修 第一册·人教A版数学'),1)
 def test_registered_metadata_additions_and_removals_survive(self):
  p=self.initial();dest=p.units['LK_slope_def']['destination'];text=(self.v/dest).read_text();text='\n'.join(l for l in text.split('\n') if not l.startswith('来源:'));text=text.replace('---\n','---\n被引用:\n  - "[[Mathmap/组织层/人工组织]]"\ncanvas:\n  - "[[Mathmap/canvas/人工画布]]"\n',1);self.mutate(dest,text);self.repeat_zero();self.assertEqual((self.v/dest).read_text(),text)
 def test_unregistered_target_drift_blocks(self):
  p=self.initial();dest=p.units['LK_slope_def']['destination'];f=self.v/dest;f.write_text(f.read_text()+'手工正文\n')
  with self.assertRaisesRegex(ValueError,'unknown registry drift'):BookChunksImport(self.v,self.chunks)
 def test_registered_nonlink_body_edit_still_blocks(self):
  p=self.initial();dest=p.units['LK_slope_def']['destination'];self.mutate(dest,(self.v/dest).read_text()+'新正文\n')
  with self.assertRaisesRegex(ValueError,'body changed'):BookChunksImport(self.v,self.chunks)
 def test_registered_shared_source_edit_blocks(self):
  p=self.initial(True);dest=p.units['LC_slope']['destination'];self.mutate(dest,(self.v/dest).read_text()+'新正文\n')
  with self.assertRaisesRegex(ValueError,'source section changed'):BookChunksImport(self.v,self.chunks)
 def test_duplicate_shared_section_blocks(self):
  p=self.initial(True);dest=p.units['LC_slope']['destination'];self.mutate(dest,(self.v/dest).read_text()+'\n## 高中选择性必修 第一册·人教A版数学\n重复\n')
  with self.assertRaisesRegex(ValueError,'Duplicate source'):BookChunksImport(self.v,self.chunks)
 def test_registered_identity_edit_blocks(self):
  p=self.initial(True);u=p.units['LC_slope'];dest=u['destination'];self.mutate(dest,(self.v/dest).read_text().replace(u['global_id'],'C_other'))
  with self.assertRaisesRegex(ValueError,'ID or kind'):BookChunksImport(self.v,self.chunks)
 def test_sealed_record_hash_drift_blocks(self):
  self.initial();record=next((self.v/'Mathmap/.mathmap-linker/sources').glob('*.json'));d=json.loads(record.read_bytes());d['source_report_sha256']='0'*64;self.mutate(record.relative_to(self.v).as_posix(),json.dumps(d,ensure_ascii=False))
  with self.assertRaisesRegex(ValueError,'frozen report changed'):BookChunksImport(self.v,self.chunks)
 def test_unregistered_source_record_drift_blocks(self):
  self.initial();record=next((self.v/'Mathmap/.mathmap-linker/sources').glob('*.json'));record.write_bytes(record.read_bytes()+b' ')
  with self.assertRaisesRegex(ValueError,'unknown registry drift'):BookChunksImport(self.v,self.chunks)
