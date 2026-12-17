"""Rehearse/apply only the reviewed MST source, with byte-equivalent outputs."""
from pathlib import Path
import sys,json,shutil,tempfile,subprocess,zipfile,argparse
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts'))
from import_book_graph import BookImport,json_bytes
from audit_book_import import audit
from mathmap_registry import sha256_bytes

OUT=Path(__file__).resolve().parent
VAULT=Path('/Users/oven/Documents/ovenmathmap')
SOURCE=VAULT/'高中/总复习/专题/2026版高中《mst老唐说题》圆锥曲线专题（数学）'
SID='mst-conics-2026'

def run():
    p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');args=p.parse_args()
    review=json.loads((OUT/'review.json').read_text())
    if not args.apply:
        stage=Path(tempfile.mkdtemp(prefix='mst-conics-rehearsal-'))
        def ignored(path,names):
            return ['backups'] if Path(path).name=='.mathmap-linker' and 'backups' in names else []
        shutil.copytree(VAULT/'Mathmap',stage/'Mathmap',ignore=ignored)
        state=json.loads((stage/'Mathmap/.mathmap-linker/import-registry.json').read_text())
        baseline_audits={sid:audit(stage,sid) for sid in state['sources']}
        (OUT/'preexisting-audits.json').write_bytes(json_bytes(baseline_audits))
        frozen_sources={};baseline_reimports={}
        for sid in state['sources']:
            source=stage/'frozen-sources'/sid;source.mkdir(parents=True)
            with zipfile.ZipFile(stage/f'Mathmap/.mathmap-linker/source-archives/{sid}.zip') as z:z.extractall(source)
            frozen_sources[sid]=source
            record=json.loads((stage/f'Mathmap/.mathmap-linker/sources/{sid}.json').read_text())
            try:
                baseline_reimports[sid]=BookImport(stage,source,record['review']).finalize().report()
            except ValueError as exc:
                baseline_reimports[sid]={'exception':str(exc)}
        plan=BookImport(stage,SOURCE,review).finalize()
        result=plan.report();assert not plan.errors and not plan.conflicts,result
        plan.apply()
        audits={}
        for sid in plan.state['sources']:
            audits[sid]=audit(stage,sid,source=SOURCE if sid==SID else None)
            prior_errors=baseline_audits.get(sid,{}).get('errors',[])
            assert audits[sid]['errors']==prior_errors,(sid,audits[sid]['errors'][:10])
        repeated=BookImport(stage,SOURCE,review).finalize().report()
        assert not repeated['changes'],repeated['summary']
        # Replay the original source reviews from their immutable archives. No
        # unrelated live source is changed, and no review hashes are rewritten.
        reimports={}
        for sid in plan.state['sources']:
            if sid==SID:continue
            source=frozen_sources[sid]
            record=json.loads((stage/f'Mathmap/.mathmap-linker/sources/{sid}.json').read_text())
            try:
                replay=BookImport(stage,source,record['review']).finalize().report()
                prior=baseline_reimports[sid]
                before_changes={e['destination']:e['sha256'] for e in prior.get('changes',[])}
                before_conflicts={e['destination']:e['reason'] for e in prior.get('conflicts',[])}
                assert all(before_changes.get(e['destination'])==e['sha256'] for e in replay['changes']) and all(before_conflicts.get(e['destination'])==e['reason'] for e in replay['conflicts']),(sid,replay['summary'],replay['changes'][:3])
                reimports[sid]={'status':'passed' if not replay['changes'] else 'preserved-preexisting-conflict',
                               'summary':replay['summary'],'changes':replay['changes'],'conflicts':replay['conflicts']}
            except ValueError as exc:
                assert baseline_reimports[sid].get('exception')==str(exc),(sid,str(exc))
                reimports[sid]={'status':'preserved-preexisting-conflict','reason':str(exc),
                               'preexisting_errors':baseline_audits[sid]['errors']}
        report={'stage':str(stage),'summary':result['summary'],'output_hashes':{p:sha256_bytes(b) for p,b in plan.outputs.items()},
                'baseline_audits':baseline_audits,'audits':audits,'repeat':repeated['summary'],'original_source_reimports':reimports}
        (OUT/'rehearsal.json').write_bytes(json_bytes(report))
        print(json.dumps({'stage':str(stage),'audited_sources':len(audits),'reimported_existing_sources':len(reimports),'summary':result['summary']},ensure_ascii=False))
        return
    rehearsal=json.loads((OUT/'rehearsal.json').read_text())
    plan=BookImport(VAULT,SOURCE,review).finalize();report=plan.report()
    (OUT/'live-plan.json').write_bytes(json_bytes(report))
    assert not plan.errors and not plan.conflicts,report
    assert {p:sha256_bytes(b) for p,b in plan.outputs.items()}==rehearsal['output_hashes'],'Live outputs differ from rehearsal; review current state first.'
    before=subprocess.check_output(['git','status','--porcelain=v1','-z'],cwd=VAULT)
    (OUT/'vault-preapply.z').write_bytes(before)
    result=plan.apply();(OUT/'result.json').write_bytes(json_bytes(result))
    after=subprocess.check_output(['git','status','--porcelain=v1','-z'],cwd=VAULT)
    (OUT/'vault-after-import.z').write_bytes(after)
    assert not [line for line in set(after.split(b'\0'))-set(before.split(b'\0')) if b'D' in line[:2]],'Unexpected deletions: stop'
    check=audit(VAULT,SID,source=SOURCE);(OUT/'audit.json').write_bytes(json_bytes(check))
    assert check['passed'],check['errors'][:10]
    print(json.dumps({'applied':True,'summary':result['summary'],'backup':result['backup'],'audit':check['summary']},ensure_ascii=False))

if __name__=='__main__':run()
