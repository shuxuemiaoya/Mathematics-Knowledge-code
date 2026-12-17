from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent
sys.path.insert(0, str(ROOT / 'scripts'))
from update_atom_titles import TitlePlan
from generate_canvas_layer import digest, encoded
from audit_book_import import audit

VAULT = Path('/Users/oven/Documents/ovenmathmap')
REVIEW = json.loads((OUT / 'review.json').read_text())


def hashes(vault):
    result = {}
    for folder, dirs, files in os.walk(vault / 'Mathmap'):
        if Path(folder).name == '.mathmap-linker': dirs[:] = [d for d in dirs if d != 'backups']
        for name in files:
            path = Path(folder) / name
            result[path.relative_to(vault).as_posix()] = digest(path.read_bytes())
    return result


def verify(vault, plan, before):
    after = hashes(vault)
    modified = {p for p in before if before[p] != after.get(p)}
    added = set(after) - set(before)
    deleted = set(before) - set(after)
    assert deleted == {x['before'] for x in plan.renames}
    assert added == {x['after'] for x in plan.renames}
    assert modified == set(plan.outputs) - added | deleted
    assert all(after[p] == digest(b) for p, b in plan.outputs.items())
    repeat = TitlePlan(vault, REVIEW)
    assert not repeat.report()['writes'] and not repeat.renames
    # Compare to the pre-existing audit findings; do not bless unrelated edits.
    checked = audit(vault, 'rja-required-1')
    baseline = json.loads((OUT / 'audit-before.json').read_text())
    def canonical(error):
        return json.dumps({k: plan.redirects.get(v, v) if isinstance(v, str) else v for k,v in error.items()}, ensure_ascii=False, sort_keys=True)
    new_errors = {canonical(e) for e in checked['errors']} - {canonical(e) for e in baseline['errors']}
    assert not new_errors, sorted(new_errors)[:5]
    return {'passed': True, 'renamed': len(deleted), 'writes': len(plan.outputs),
            'untouched_files': len(set(before) - modified), 'new_audit_errors': [],
            'existing_audit_findings': len(checked['errors']), 'repeat_writes': 0}, checked


if sys.argv[1] == 'rehearse':
    vault = Path(tempfile.mkdtemp(prefix='mathmap-title-update-'))
    shutil.copytree(VAULT / 'Mathmap', vault / 'Mathmap', ignore=shutil.ignore_patterns('backups'))
    for relative in REVIEW['sources'].values(): shutil.copytree(VAULT / relative, vault / relative)
    before = hashes(vault)
    plan = TitlePlan(vault, REVIEW)
    (OUT / 'staging-plan.json').write_bytes(encoded(plan.report()))
    result = plan.apply()
    summary, checked = verify(vault, plan, before)
    (OUT / 'staging-result.json').write_bytes(encoded(result))
    (OUT / 'staging-audit.json').write_bytes(encoded(summary))
    (OUT / 'staging-book-audit.json').write_bytes(encoded(checked))
    (OUT / 'rehearsal.json').write_bytes(encoded({'vault': str(vault), 'outputs': {p:digest(b) for p,b in plan.outputs.items()}}))
    print(json.dumps(summary, ensure_ascii=False))
elif sys.argv[1] == 'apply':
    before = hashes(VAULT)
    (OUT / 'vault-before.json').write_bytes(encoded(before))
    before_git = subprocess.check_output(['git', 'status', '--porcelain', '-z'], cwd=VAULT)
    (OUT / 'vault-git-before.bin').write_bytes(before_git)
    plan = TitlePlan(VAULT, REVIEW)
    expected = json.loads((OUT / 'rehearsal.json').read_text())['outputs']
    assert {p:digest(b) for p,b in plan.outputs.items()} == expected, 'Live output differs from rehearsal'
    (OUT / 'plan.json').write_bytes(encoded(plan.report()))
    result = plan.apply()
    (OUT / 'result.json').write_bytes(encoded(result))
    after_git = subprocess.check_output(['git', 'status', '--porcelain', '-z'], cwd=VAULT)
    (OUT / 'vault-git-after.bin').write_bytes(after_git)
    old_deleted = {line for line in before_git.split(b'\0') if b'D' in line[:2]}
    new_deleted = {line for line in after_git.split(b'\0') if b'D' in line[:2]} - old_deleted
    expected_deletes = {p.encode() for p in plan.redirects}
    assert all(line[3:].strip(b'"') in expected_deletes for line in new_deleted), new_deleted
    summary, checked = verify(VAULT, plan, before)
    (OUT / 'audit.json').write_bytes(encoded(summary))
    (OUT / 'audit-after.json').write_bytes(encoded(checked))
    print(json.dumps(summary, ensure_ascii=False))
elif sys.argv[1] == 'repeat':
    plan = TitlePlan(VAULT, REVIEW)
    assert not plan.report()['writes']
    (OUT / 'repeat.json').write_bytes(encoded(plan.report()))
    print(json.dumps(plan.report(), ensure_ascii=False))
