import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from quality_gate import _audit_advisory_disposition
class CurrentAdvisoryContract(unittest.TestCase):
 def test_current_knowledge_signals_require_review_and_deduplicate_legacy_alias(self):
  item={'file':'知识点/知识点-甲.md','advisories':['dangling_reference_candidate']}
  audit={'knowledge_advisories':[item],'advisories':[item],'footnote_advisories':[{'file':'知识点/知识点-甲.md','cue':'footnote_explanation_line'}]}
  report=_audit_advisory_disposition(audit,None)
  self.assertEqual(report['total_advisories'],2);self.assertEqual(report['unreviewed_count'],2)
  self.assertEqual(report['unreviewed'][0]['code'],'footnote_explanation_line')
  report=_audit_advisory_disposition(audit,{'items':{'知识点/知识点-甲.md':{'status':'accepted_as_is','reason':'已复核图号与公式编号。'}}})
  self.assertEqual(report['reviewed_count'],2);self.assertEqual(report['unreviewed_count'],0)
if __name__=='__main__':unittest.main()
