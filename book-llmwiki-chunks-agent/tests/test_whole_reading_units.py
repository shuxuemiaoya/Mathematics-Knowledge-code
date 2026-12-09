from __future__ import annotations
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from chunks_core import atomic_write_json, seal_artifact, sha256_file
from materialize_chunks import materialize_chunks


class WholeReadingUnitsTests(unittest.TestCase):
    def fixture(self, root, *, fragmented=False):
        raw = root / 'book.raw.md'
        source = '阅读开头。\n\n## 例子\n问题是什么？\n解：$x=1$。\n\n阅读结语。'
        raw.write_text(source + '\n')
        sf, cf, sem = [root / name for name in ('structure.json', 'chunks.json', 'semantics.json')]
        extension = {'key': 'reading', 'title': '阅读与思考 例子', 'content_range': [1, 7],
                     'presentation': 'whole-source'}
        atomic_write_json(sf, seal_artifact({'status': 'passed', 'book': {
            'source_id': 'reading-test', 'source_label': 'Book', 'system_name': 'Book',
            'subject_code': '070'}, 'paths': {'raw_markdown': str(raw)},
            'raw_markdown_sha256': sha256_file(raw), 'source': {'path': str(raw)}, 'chapters': [{
                'key': 'ch', 'title': 'Chapter', 'sections': [], 'extension_units': [extension]}]}))
        atomic_write_json(cf, seal_artifact({'status': 'passed', 'structure_final_sha256': sha256_file(sf),
            'atoms': [], 'exposition_views': [{'lesson_key': 'reading'}] if fragmented else [],
            'lesson_layouts': {'reading': [{'type': 'embed', 'local_id': 'old-fragment'}]}}))
        atomic_write_json(sem, seal_artifact({'status': 'passed', 'chunk_final_sha256': sha256_file(cf),
                                            'concepts': [], 'focuses': [], 'relations': [], 'concept_ownership': {}}))
        return sf, cf, sem, source

    def test_whole_article_keeps_internal_heading_example_answer_and_conclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sf, cf, sem, source = self.fixture(root)
            result = materialize_chunks(sf, cf, sem, root / 'output')
            reading = result['lessons'][0]
            body = (root / 'output' / reading['path']).read_text().split('---', 2)[2].strip()
            self.assertEqual(body, '# 阅读与思考 例子\n\n' + source)
            self.assertEqual(reading['presentation'], 'whole-source')
            self.assertEqual(reading['teaching_sequence'], [])
            self.assertEqual(list((root / 'output').rglob('讲解片段')), [])

    def test_fragmented_reading_is_rejected_before_any_output_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sf, cf, sem, _ = self.fixture(root, fragmented=True)
            with self.assertRaisesRegex(ValueError, 'must not declare teaching excerpts'):
                materialize_chunks(sf, cf, sem, root / 'output')
            self.assertFalse((root / 'output').exists())


if __name__ == '__main__':
    unittest.main()
