#!/usr/bin/env python3
"""Stage 0 source intake triage and route classification for mathmap-pipeline-orchestrator."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

TEXTBOOK_CUES = re.compile(r"(?:教科书|教材|必修|选择性必修|人教|北师大|苏教|湘教|沪教|思考|探究|观察|一般地)")
EXERCISE_CUES = re.compile(r"(?:必刷题|刷基础|刷提升|题型[一二三四五六七八九十0-9]|同步讲义|专题\d+|真题汇编|试卷|【单选题】|【解析】|【答案】|老唐说题|一数|培优)")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def triage_source(source: Path, *, force_route: str | None = None) -> dict[str, Any]:
    source = source.expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Source does not exist: {source}")

    name_text = source.name
    sample_text = ""
    file_kind = "directory" if source.is_dir() else source.suffix.lower().lstrip(".")
    file_sha = _sha256_file(source) if source.is_file() else None

    if source.is_file() and source.suffix.lower() in {".md", ".txt"}:
        sample_text = source.read_text(encoding="utf-8-sig", errors="ignore")[:12000]
    elif source.is_dir():
        mds = sorted(source.rglob("*.md"))[:5]
        sample_text = "\n".join(p.read_text(encoding="utf-8-sig", errors="ignore")[:2500] for p in mds)

    combined = f"{name_text}\n{sample_text}"
    tb_hits = len(TEXTBOOK_CUES.findall(combined))
    ex_hits = len(EXERCISE_CUES.findall(combined))

    if force_route:
        route = force_route
    elif ex_hits >= 3 and ex_hits > tb_hits:
        route = "exercise-question-type"
    elif tb_hits >= 2 and ex_hits >= 4:
        route = "hybrid-review-required"
    else:
        route = "textbook-knowledge"

    if route == "textbook-knowledge":
        upstream_agent = "book-llmwiki-chunks-agent"
        canvas_eligible = True
    elif route == "exercise-question-type":
        upstream_agent = "question-type-graph-agent"
        canvas_eligible = False
    else:
        upstream_agent = "review-required"
        canvas_eligible = False

    return {
        "schema_version": "orchestrator-triage/v1",
        "source_path": str(source),
        "file_kind": file_kind,
        "source_sha256": file_sha,
        "signals": {"textbook_cue_hits": tb_hits, "exercise_cue_hits": ex_hits},
        "route": route,
        "dispatch_plan": {
            "stage1_upstream_agent": upstream_agent,
            "stage3_linker_agent": "mathmap-linker-agent",
            "stage5_curator_agent": "mathmap-curator-agent",
            "canvas_eligible": canvas_eligible,
            "canvas_owner": "mathmap-curator-agent" if canvas_eligible else "prohibited-non-knowledge",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--force-route", choices=["textbook-knowledge", "exercise-question-type", "hybrid-review-required"])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    report = triage_source(args.source, force_route=args.force_route)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
