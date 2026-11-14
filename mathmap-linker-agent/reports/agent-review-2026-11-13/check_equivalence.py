"""Reproducible read-only compiler comparison; temporary fixtures only."""
import copy
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'scripts')]
from test_atom_contract_v2 import AtomContractTests
from import_book_graph import BookImport


def measure(factory):
    totals, projections, signatures = [], [], []
    original = BookImport._project_organizations
    def timed(self):
        start = time.perf_counter()
        try:
            return original(self)
        finally:
            projections.append(time.perf_counter() - start)
    BookImport._project_organizations = timed
    try:
        for _ in range(3):
            start = time.perf_counter()
            plan = factory()
            totals.append(time.perf_counter() - start)
            hashes = {p: hashlib.sha256(b).hexdigest() for p, b in sorted(plan.outputs.items())}
            signatures.append(hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest())
            count = len(hashes)
        assert len(set(signatures)) == 1, 'nondeterministic output'
        return {'output_sha256': signatures[0], 'files': count,
                'median_plan_seconds': statistics.median(totals),
                'median_projection_seconds': statistics.median(projections)}
    finally:
        BookImport._project_organizations = original


def fixture(mode):
    case = AtomContractTests()
    case.setUp()
    try:
        if mode == 'legacy':
            case.fx.review['atom_contract'] = 'legacy/v1'
        elif mode == 'both':
            axes = case.fx.review['exercise_organization']
            axes['question_type'] = copy.deepcopy(axes['chapter'])
        elif mode == 'type-only':
            axes = case.fx.review['exercise_organization']
            axes['question_type'] = axes['chapter']
            axes['chapter'] = {'status': 'not-in-source', 'reason': '来源只有题型。'}
        return case.plan()
    finally:
        case.doCleanups()

result = {mode: measure(lambda m=mode: fixture(m)) for mode in ('legacy', 'default', 'both', 'type-only')}
review = json.loads((ROOT / 'reports/rja-required-1-concept-policy-2026-11-12/review.json').read_text())
result['published-legacy-read-only'] = measure(lambda: BookImport(
    Path('/Users/oven/Documents/ovenmathmap'),
    Path('/Users/oven/Documents/ovenmathmap/高中/课本/【人教版】高中必修 第一册数学电子课本'), review).finalize())
Path(sys.argv[1]).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(result, ensure_ascii=False, indent=2))
