#!/usr/bin/env python3
"""Apply the reviewed junior high school textbooks to the Mathmap vault."""
from pathlib import Path
import sys, json, hashlib, subprocess

REPORT_DIR = Path(__file__).resolve().parent
AGENT_ROOT = REPORT_DIR.parents[1]
sys.path.insert(0, str(AGENT_ROOT / 'scripts'))

from import_book_graph import BookImport, json_bytes
from audit_book_import import audit

V = Path('/Users/oven/Documents/ovenmathmap')
BASE = V / '初中/课本'
root = V / 'Mathmap'

sha = lambda b: hashlib.sha256(b).hexdigest()

BOOKS = [
    ('bsd-7a', '【2024版】【北师大版】七年级上册数学'),
    ('bsd-8a', '【2024版】【北师大版】八年级上册数学'),
    ('bsd-8b', '【2024版】【北师大版】八年级下册数学'),
]

def main():
    # 1. Record baseline
    baseline = {
        p.relative_to(V).as_posix(): sha(p.read_bytes())
        for p in sorted(root.rglob('*'))
        if p.is_file() and '.mathmap-linker/backups/' not in p.as_posix()
    }
    (REPORT_DIR / 'live-before-hashes.json').write_bytes(json_bytes(baseline))
    preapply_status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=V)
    (REPORT_DIR / 'vault-git-preapply.txt').write_bytes(preapply_status)
    before_lines = set(preapply_status.decode().splitlines())

    # 2. Sequentially apply each book
    for sid, dirname in BOOKS:
        print(f"\n==================== Applying {sid} ====================")
        source_dir = BASE / dirname
        review_path = REPORT_DIR / sid / 'review.json'
        review = json.loads(review_path.read_text())
        
        plan = BookImport(V, source_dir, review).finalize()
        report = plan.report()
        (REPORT_DIR / sid / 'plan.json').write_bytes(json_bytes(report))
        (REPORT_DIR / sid / 'changes.json').write_bytes(json_bytes(report.get('changes', [])))
        
        assert not report['errors'] and not report['conflicts'], f"{sid} has errors/conflicts: {report}"
        
        result = plan.apply()
        (REPORT_DIR / sid / 'apply-result.json').write_bytes(json_bytes(result))
        print(f"{sid} APPLIED: create={result['summary']['create']}, update={result['summary']['update']}; backup={result['backup']}")
        
        check = audit(V, sid, source=source_dir)
        (REPORT_DIR / sid / 'audit.json').write_bytes(json_bytes(check))
        assert check['passed'], f"{sid} audit failed: {check['errors']}"
        print(f"{sid} AUDIT PASSED: {check['summary']['atoms']}")
        
        current_status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=V)
        current_lines = set(current_status.decode().splitlines())
        unexpected_deletes = [line for line in current_lines - before_lines if line.strip().startswith('D ')]
        assert not unexpected_deletes, f"Unexpected Git deletion after {sid}: {unexpected_deletes}"

    (REPORT_DIR / 'vault-git-after-imports.txt').write_bytes(current_status)
    print("\nAll 3 books successfully imported and audited!")

if __name__ == '__main__':
    main()
