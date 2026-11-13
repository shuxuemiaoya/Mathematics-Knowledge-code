"""Plan/apply only the reviewed source's generated book/chapter navigation."""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import sys, json, re, shutil

RUN = Path(__file__).resolve().parent
sys.path.insert(0, str(RUN.parents[1] / 'scripts'))
from import_book_graph import json_bytes
from generate_organization_layer import compile_layer, BEGIN, END
from mathmap_registry import sha256_bytes
from link_to_mathmap import _atomic_write_bytes

ROOT = Path('/Users/oven/Documents/ovenmathmap/Mathmap')
VAULT = ROOT.parent
SID = 'rja-required-1'
REGISTRY = ROOT / '.mathmap-linker/import-registry.json'

def plan():
    registry_bytes = REGISTRY.read_bytes()
    registry = json.loads(registry_bytes)
    files, changes, expected = {}, [], {}
    for rel, new in compile_layer(ROOT, [SID]).items():
        path = ROOT / rel
        old = path.read_bytes() if path.is_file() else None
        if old is not None:
            oldtext, newtext = old.decode(), new.decode()
            pattern = re.escape(BEGIN) + r'.*?' + re.escape(END)
            assert len(re.findall(pattern, oldtext, re.S)) == 1, rel
            generated = re.search(pattern, newtext, re.S).group()
            # Keep all existing prose, metadata and notes outside the block.
            new = re.sub(pattern, lambda _: generated, oldtext, flags=re.S).encode()
        files[path] = new
        expected[str(path)] = sha256_bytes(old) if old is not None else None
        if new != old:
            changes.append({'destination': str(path), 'old_sha256': expected[str(path)],
                'sha256': sha256_bytes(new), 'action': 'create' if old is None else 'update-generated-block'})
    for path, content in files.items():
        for raw in re.findall(r'\[[^\]]*\]\(([^)]+)\)', content.decode()):
            raw = unquote(raw).split('#')[0]
            if urlsplit(raw).scheme:
                continue
            target = (path.parent / raw).resolve()
            assert target.is_relative_to(ROOT) and (target in files or target.is_file()), (path, raw)
    report = {'source_id': SID, 'mode': 'dry-run', 'files': len(files), 'changes': changes,
        'registry_sha256': sha256_bytes(registry_bytes), 'preserve_manual_content': True,
        'all_navigation_links_resolve': True}
    return report, files, expected, registry, registry_bytes

if __name__ == '__main__':
    report, files, expected, registry, registry_bytes = plan()
    if '--apply' not in sys.argv:
        (RUN / 'navigation-plan.json').write_bytes(json_bytes(report))
    else:
        approved = json.loads((RUN / 'navigation-plan.json').read_text())
        assert approved == report, '规划后文件或注册表已变化'
        result = json.loads((RUN / 'result.json').read_text())
        backup = Path(result['backup']) / 'navigation'
        backup.mkdir(parents=True, exist_ok=True)
        (backup / 'import-registry.json').write_bytes(registry_bytes)
        for path in files:
            current = sha256_bytes(path.read_bytes()) if path.is_file() else None
            assert current == expected[str(path)], path
        assert REGISTRY.read_bytes() == registry_bytes
        for path, content in files.items():
            if expected[str(path)] != sha256_bytes(content):
                if path.is_file():
                    saved = backup / path.relative_to(ROOT)
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, saved)
                _atomic_write_bytes(path, content)
            rel = path.relative_to(VAULT).as_posix()
            registry['files'][rel] = sha256_bytes(content)
            registry['owners'][rel] = sorted(set(registry['owners'].get(rel, [])) | {SID})
        _atomic_write_bytes(REGISTRY, json_bytes(registry))
        report.update(mode='apply', applied=True, backup=str(backup))
        (RUN / 'navigation-result.json').write_bytes(json_bytes(report))
    print(json.dumps(report, ensure_ascii=False, indent=2))
