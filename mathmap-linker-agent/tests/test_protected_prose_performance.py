"""Keep the exact legacy protected language without overlapping math branches."""
from pathlib import Path
import itertools,json,re,subprocess,sys,tempfile,unittest
from urllib.parse import unquote

SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
from integrate_sources import PROTECTED_RE,_prose_parts
from reviewed_chunks_migration import _rewrite

# Use raw full expressions below: every opening/closing guard and all other
# protection alternatives must remain byte-identical to the legacy contract.
LEGACY=re.compile(PROTECTED_RE.pattern.replace(
    r'(?<!\\)\$(?:[^$]|(?<=\\)\$)*?(?<!\\)\$',
    r'(?<!\\)\$(?:\\.|[^$])*?(?<!\\)\$'),PROTECTED_RE.flags)

def parts(regex,text):
    result=[];end=0
    for match in regex.finditer(text):
        result.extend([(False,text[end:match.start()]),(True,match[0])]);end=match.end()
    return result+[(False,text[end:])]

class ProtectedProsePerformance(unittest.TestCase):
    def test_exhaustive_short_corpus_preserves_full_segmentation(self):
        self.assertNotEqual(LEGACY.pattern,PROTECTED_RE.pattern)
        checked=0
        for length in range(9):
            for chars in itertools.product('a$\\\n',repeat=length):
                text=''.join(chars)
                self.assertEqual(list(_prose_parts(text)),parts(LEGACY,text),repr(text));checked+=1
        self.assertEqual(checked,87381)

    def test_even_backslashes_before_escaped_dollar_remain_protected(self):
        for count in range(1,13):
            text='$a'+chr(92)*count+'$ b$'
            self.assertEqual(list(_prose_parts(text)),parts(LEGACY,text))
            self.assertEqual([s for protected,s in _prose_parts(text) if protected],[text])
        counterexample='$'+chr(92)*2+'$x$'
        tempting=re.compile(r'(?<!\\)\$(?:\\.|[^\\$])*?(?<!\\)\$',re.S)
        self.assertNotEqual(tempting.findall(counterexample),LEGACY.findall(counterexample))
        self.assertEqual(PROTECTED_RE.findall(counterexample),LEGACY.findall(counterexample))

    def test_yaml_code_display_math_and_structured_corpus_are_identical(self):
        blocks=[
            '---\r\ncanvas:\r\n  - "[[old.md]]"\r\ncustom: |\r\n  $x$\r\n---\r\n',
            '```python\nx = "[[old.md]] $x$"\n```',
            '~~~text\n[old](old.md)\n~~~','`[[old.md]]`',
            '$$\\frac{a}{b} [[old.md]]$$',r'\([[old.md]]+\alpha\)',r'\[[[old.md]]+\beta\]',
            r'$a\$+[[old.md]]$', '$a'+chr(92)*2+'$x$',
            'unclosed $'+r'\alpha\beta'*4,
        ]
        for block in blocks:
            for suffix in ['', '\n[[old.md]]', '\r\n$z$\n']:
                for prefix in ['', '正文 ', '前置 $t$\n']:
                    text=prefix+block+suffix
                    self.assertEqual(list(_prose_parts(text)),parts(LEGACY,text),repr(text))

    def test_real_retired_answer_links_rewrite_only_outside_protected_ranges(self):
        old='Mathmap/习题/解析/A070000000140.md';new='Mathmap/习题/解析/A070000001188-01.md'
        protected=[
            '---\nid: Q070000001188\n教师批注: "[['+old+']]"\n---\n',
            '$[['+old+']]\\alpha$',
            '$$[['+old+']]$$',
            '`[['+old+']]`',
            '```md\n[旧解析](解析/A070000000140.md)\n```',
            r'\([旧解析](解析/A070000000140.md)\)',
            '$a'+chr(92)*2+'$ [['+old+']]$',
        ]
        text=protected[0]+'\n[['+old+'|解析]]\n[解析](解析/A070000000140.md)\n'+'\n'.join(protected[1:])
        with tempfile.TemporaryDirectory() as td:
            vault=Path(td).resolve()
            for rel in [old,new]:
                (vault/rel).parent.mkdir(parents=True,exist_ok=True);(vault/rel).write_text('完整原文。')
            result=_rewrite(text,'Mathmap/习题/Q070000001188.md',{old:new},vault,{})
        self.assertIn('[['+new+'|解析]]',result)
        self.assertIn('[解析](解析/A070000001188-01.md)',unquote(result))
        for block in protected:self.assertIn(block,result)
        self.assertEqual([s for flag,s in _prose_parts(result) if flag],[s for flag,s in _prose_parts(text) if flag])

    def test_large_unclosed_latex_and_closed_latex_finish_in_bounded_subprocess(self):
        code='''import json,sys,time
sys.path.insert(0,sys.argv[1])
from integrate_sources import _prose_parts
payload='$'+r'\\alpha\\beta\\gamma '*15000
start=time.monotonic()
unclosed=list(_prose_parts(payload))
closed=list(_prose_parts(payload+'$'))
assert unclosed==[(False,payload)]
assert [s for flag,s in closed if flag]==[payload+'$']
print(json.dumps({'bytes':len(payload.encode()),'seconds':time.monotonic()-start}))
'''
        result=subprocess.run([sys.executable,'-c',code,str(SCRIPTS)],capture_output=True,text=True,timeout=3,check=True)
        evidence=json.loads(result.stdout)
        self.assertGreater(evidence['bytes'],200000)
        self.assertLess(evidence['seconds'],2)

if __name__=='__main__':unittest.main()
