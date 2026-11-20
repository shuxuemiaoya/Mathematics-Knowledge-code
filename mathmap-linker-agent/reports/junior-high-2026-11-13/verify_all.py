#!/usr/bin/env python3
"""Run final audit and verification across all 4 junior high textbooks."""
from pathlib import Path
import sys, json, subprocess

REPORT_DIR = Path(__file__).resolve().parent
AGENT_ROOT = REPORT_DIR.parents[1]
sys.path.insert(0, str(AGENT_ROOT / 'scripts'))

from import_book_graph import BookImport, json_bytes
from audit_book_import import audit

V = Path('/Users/oven/Documents/ovenmathmap')
BASE = V / '初中/课本'
root = V / 'Mathmap'

BOOKS = [
    ('bsd-7a', '【2024版】【北师大版】七年级上册数学', '北师大-七年级上册'),
    ('bsd-7b', '【2024版】【北师大版】七年级下册数学', '北师大-七年级下册'),
    ('bsd-8a', '【2024版】【北师大版】八年级上册数学', '北师大-八年级上册'),
    ('bsd-8b', '【2024版】【北师大版】八年级下册数学', '北师大-八年级下册'),
]

def main():
    verification = {
        'sources': {},
        'idempotence': {},
        'navigation': {},
        'git_audit': {},
        'overall_passed': False
    }

    all_audits_passed = True
    for sid, dirname, sys_name in BOOKS:
        source_dir = BASE / dirname
        res = audit(V, sid, source=source_dir)
        verification['sources'][sid] = {
            'passed': res['passed'],
            'errors': res['errors'],
            'summary': res['summary']
        }
        (REPORT_DIR / sid / 'final-audit.json').write_bytes(json_bytes(res))
        print(f"Audit {sid}: passed={res['passed']}, errors={len(res['errors'])}")
        if not res['passed']:
            all_audits_passed = False

    all_idempotent = True
    for sid, dirname, sys_name in BOOKS:
        source_dir = BASE / dirname
        review_path = REPORT_DIR / sid / 'review.json'
        review = json.loads(review_path.read_text())
        plan = BookImport(V, source_dir, review).finalize()
        rep = plan.report()
        passed = (not rep['errors'] and not rep['conflicts'] and rep['summary']['create'] == 0 and rep['summary']['update'] == 0)
        verification['idempotence'][sid] = {
            'passed': passed,
            'create': rep['summary']['create'],
            'update': rep['summary']['update'],
            'errors': rep['errors'],
            'conflicts': rep['conflicts']
        }
        (REPORT_DIR / sid / 'idempotence-plan.json').write_bytes(json_bytes(rep))
        print(f"Idempotence {sid}: passed={passed}, create={rep['summary']['create']}, update={rep['summary']['update']}")
        if not passed:
            all_idempotent = False

    # Check navigation files
    nav_files = [f'组织层/{sys_name}.md' for _, _, sys_name in BOOKS] + ['组织层/索引.md']
    nav_ok = True
    nav_details = {}
    for nf in nav_files:
        p = root / nf
        exists = p.is_file()
        size = p.stat().st_size if exists else 0
        nav_details[nf] = {'exists': exists, 'size': size}
        if not exists or size == 0:
            nav_ok = False
    verification['navigation'] = {'passed': nav_ok, 'files': nav_details}
    print(f"Navigation files: passed={nav_ok}")

    # Check Git deletions
    git_status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=V).decode()
    (REPORT_DIR / 'vault-git-final.txt').write_text(git_status)
    preapply = set((REPORT_DIR / 'vault-git-preapply.txt').read_text().splitlines())
    current = set(git_status.splitlines())
    unexpected_deletes = [x for x in current - preapply if x.strip().startswith('D ')]
    git_passed = (len(unexpected_deletes) == 0)
    verification['git_audit'] = {
        'passed': git_passed,
        'unexpected_deletions': unexpected_deletes,
        'new_modified_count': len(current - preapply)
    }
    print(f"Git audit: passed={git_passed}, unexpected_deletions={len(unexpected_deletes)}")

    verification['overall_passed'] = all_audits_passed and all_idempotent and nav_ok and git_passed
    (REPORT_DIR / 'verification.json').write_bytes(json_bytes(verification))
    print(f"\nOVERALL VERIFICATION RESULT: {'PASSED' if verification['overall_passed'] else 'FAILED'}")

if __name__ == '__main__':
    main()
