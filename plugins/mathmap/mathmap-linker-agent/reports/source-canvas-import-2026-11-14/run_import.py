from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent
sys.path.insert(0, str(ROOT / 'scripts'))
from import_source_canvases import SourceCanvasPlan
from generate_canvas_layer import digest, encoded

VAULT = Path('/Users/oven/Documents/ovenmathmap')
SOURCES = json.loads((OUT / 'sources.json').read_text())


def hashes(root):
    result = {}
    for folder, dirs, names in os.walk(root / 'Mathmap'):
        if Path(folder).name == '.mathmap-linker': dirs[:] = [n for n in dirs if n != 'backups']
        for name in names:
            path = Path(folder) / name
            result[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    return result


if sys.argv[1] == 'rehearse':
    stage = Path(tempfile.mkdtemp(prefix='mathmap-source-canvas-'))
    shutil.copytree(VAULT / 'Mathmap', stage / 'Mathmap', ignore=shutil.ignore_patterns('backups'))
    for relative in SOURCES.values():
        shutil.copytree(VAULT / relative, stage / relative)
    plan = SourceCanvasPlan(stage, SOURCES)
    (OUT / 'staging-plan.json').write_bytes(encoded(plan.report()))
    result = plan.apply()
    (OUT / 'staging-result.json').write_bytes(encoded(result))
    repeat = SourceCanvasPlan(stage, SOURCES)
    assert not repeat.report()['changes']
    (OUT / 'staging-repeat.json').write_bytes(encoded(repeat.report()))
    info = {'vault': str(stage), 'outputs': {p: digest(b) for p, b in plan.outputs.items()}, 'levels': plan.report()['levels']}
    (OUT / 'rehearsal.json').write_bytes(encoded(info))
    # Geometry preview uses the same upstream renderer as the existing Canvas.
    sys.path.insert(0, str(ROOT.parent / 'book-to-wiki-graph/skills/book-to-wiki-graph/scripts'))
    from preview_canvas import render_payload
    for level in ('一层', '二层', '三层'):
        choices = [(p, b) for p, b in plan.outputs.items() if f'/canvas/{level}/' in p]
        name, raw = min(choices, key=lambda item: abs(len(json.loads(item[1])['nodes']) - 15))
        render_payload(json.loads(raw), OUT / (level + '-preview.png'), width=1600)
    print(json.dumps({'stage': str(stage), 'levels': info['levels'], 'repeat_changes': 0}, ensure_ascii=False))
elif sys.argv[1] == 'apply':
    before = hashes(VAULT)
    source_before = {str(p.relative_to(VAULT)): digest(p.read_bytes()) for relative in SOURCES.values()
                     for p in (VAULT / relative).rglob('*.canvas')}
    (OUT / 'vault-before.json').write_bytes(encoded(before))
    status_before = subprocess.check_output(['git', 'status', '--porcelain', '-z'], cwd=VAULT)
    (OUT / 'vault-git-before.bin').write_bytes(status_before)
    plan = SourceCanvasPlan(VAULT, SOURCES)
    expected = json.loads((OUT / 'rehearsal.json').read_text())['outputs']
    assert {p: digest(b) for p, b in plan.outputs.items()} == expected, 'Live plan differs from rehearsal'
    (OUT / 'plan.json').write_bytes(encoded(plan.report()))
    result = plan.apply()
    (OUT / 'result.json').write_bytes(encoded(result))
    status_after = subprocess.check_output(['git', 'status', '--porcelain', '-z'], cwd=VAULT)
    (OUT / 'vault-git-after.bin').write_bytes(status_after)
    deleted_before = {s for s in status_before.split(b'\0') if b'D' in s[:2]}
    deleted_after = {s for s in status_after.split(b'\0') if b'D' in s[:2]}
    assert not deleted_after - deleted_before, 'Unexpected Git deletion'
    after = hashes(VAULT)
    changed = [p for p in before if before[p] != after.get(p)]
    assert changed == ['Mathmap/canvas/索引.md'], changed
    added = sorted(set(after) - set(before))
    assert set(added) == set(plan.outputs) - set(before), added
    assert all(after[p] == h for p, h in expected.items())
    assert all(digest((VAULT / p).read_bytes()) == h for p, h in source_before.items())
    audit = {'passed': True, 'levels': result['levels'], 'source_canvas_unchanged': len(source_before),
             'existing_changed': changed, 'existing_unchanged': len(before) - len(changed),
             'added_files': added, 'new_git_deletions': []}
    (OUT / 'audit.json').write_bytes(encoded(audit))
    print(json.dumps({k: v for k, v in audit.items() if k != 'added_files'}, ensure_ascii=False))
elif sys.argv[1] == 'repeat':
    plan = SourceCanvasPlan(VAULT, SOURCES)
    assert not plan.report()['changes'], plan.report()
    (OUT / 'repeat.json').write_bytes(encoded(plan.report()))
    print(json.dumps({k: v for k, v in plan.report().items() if k != 'changes'}, ensure_ascii=False))
else:
    raise ValueError(sys.argv[1])
