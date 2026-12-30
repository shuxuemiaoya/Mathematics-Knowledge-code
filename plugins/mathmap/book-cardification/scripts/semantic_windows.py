"""Prepare compact grouping jobs and resolve their decisions into standard card blocks."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from common import read_json, sha256_bytes, sha256_file, write_json

PROMPT = Path(__file__).resolve().parents[1] / "prompts/03_group_mineru_blocks.md"

_FORMULA_CUE_RE = re.compile(r"\$\$|记作|常用数集|符号|公式|恒等式")
_DEF_CUE_RE = re.compile(r"一般地|称为|叫做|定义为|称作")
_CONV_TIP_CUE_RE = re.compile(r"通常规定|规定|约定|注意|提示|易错|①|②|③|\$\^\{[①②③④⑤123]\}\$")
_EXERCISE_LABEL_RE = re.compile(r"^(?:随堂练习|课后练习|练习\s*\d*|习题\s*\d*)")
_EXAMPLE_LABEL_RE = re.compile(r"^(?:【?\s*例\s*\d+|例题\s*\d+)")


def scan_page_recall_signals(pages: list[dict[str, Any]], book_type: str) -> dict[str, list[dict[str, Any]]]:
    """Deterministically surface candidate textbook signals for LLM accountability (never auto-splits)."""
    if book_type != "textbook":
        return {}
    formula_signals: list[dict[str, Any]] = []
    definition_signals: list[dict[str, Any]] = []
    convention_tip_signals: list[dict[str, Any]] = []
    exercise_return_candidates: list[dict[str, Any]] = []
    saw_exercise: dict[str, Any] | None = None

    for page in pages:
        pnum = page["page_number"]
        for blk in page.get("blocks", []):
            bid = blk.get("id", "")
            text = str(blk.get("text") or "").strip()
            if not text:
                continue
            excerpt = text[:120]
            if blk.get("type") == "equation" or _FORMULA_CUE_RE.search(text):
                formula_signals.append({"page": pnum, "id": bid, "excerpt": excerpt})
            if _DEF_CUE_RE.search(text):
                definition_signals.append({"page": pnum, "id": bid, "excerpt": excerpt})
            if _CONV_TIP_CUE_RE.search(text):
                convention_tip_signals.append({"page": pnum, "id": bid, "excerpt": excerpt})
            if _EXERCISE_LABEL_RE.match(text):
                saw_exercise = {"page": pnum, "id": bid, "excerpt": excerpt}
            elif saw_exercise is not None and _EXAMPLE_LABEL_RE.match(text):
                exercise_return_candidates.append(
                    {
                        "after_exercise": saw_exercise,
                        "new_example": {"page": pnum, "id": bid, "excerpt": excerpt},
                        "guidance": "核对练习闭合后的新例题/讲解是否转向新教学目标，若是则使用独立 lesson_title。",
                    }
                )
                saw_exercise = None

    return {
        "formula_and_notation_signals": formula_signals,
        "definition_signals": definition_signals,
        "convention_and_tip_signals": convention_tip_signals,
        "exercise_return_candidates": exercise_return_candidates,
    }


def prepare_groups(work, index, blocks, profile, book_title, source_label, window_size, digest):
    if window_size < 1:
        raise ValueError("window-size must be positive")
    jobs_dir = work / "semantic-jobs"
    decisions = work / "decisions"
    decisions.mkdir(parents=True, exist_ok=True)
    selected = sorted(blocks)
    page_info = {p["page_number"]: p for p in index["pages"]}
    owners = {}
    # A question or open explanation can start just outside the worker's window.
    previous_blocks = {}
    boundary_pages = {selected[i] - 1 for i in range(0, len(selected), window_size)}
    for job_path in jobs_dir.glob("*-job.json"):
        for page in read_json(job_path)["pages"]:
            n = page["page_number"]
            owners[n] = job_path.stem
            if n in boundary_pages:
                previous_blocks[n] = page["blocks"]
    previous_blocks.update(blocks)
    jobs = []
    for i in range(0, len(selected), window_size):
        numbers = selected[i:i + window_size]
        name = f"window-p{numbers[0]:04d}-{numbers[-1]:04d}"
        path = jobs_dir / f"{name}-job.json"
        pages = [{"page_number": n, "blocks": blocks[n], "preview": page_info[n]["vlm_image"]}
                 for n in numbers]
        job = {"book_title": book_title, "source_label": source_label,
               "book_type": profile.book_type, "guidance": profile.vlm_guidance,
               "window_id": name, "pages": pages, "source_pdf_sha256": digest,
               "prompt_file": str(PROMPT), "expected_output": str(decisions / f"{name}.json")}
        job["previous_page_tail"] = [
            {"id": b["id"], "type": b["type"], "excerpt": (b["text"] or b.get("caption", ""))[:100]}
            for b in previous_blocks.get(numbers[0] - 1, [])[-6:]
        ]
        signals = scan_page_recall_signals(pages, profile.book_type)
        if signals:
            job["recall_signals"] = signals
        job["job_id"] = sha256_bytes(json.dumps(job, ensure_ascii=False, sort_keys=True).encode())[:20]
        if any(n in owners and owners[n] != path.stem for n in numbers):
            raise ValueError("Page overlaps another grouping job. Reuse its page range or use a fresh book directory.")
        if path.exists() and [p["page_number"] for p in read_json(path)["pages"]] != numbers:
            raise ValueError(f"Page selection conflicts with existing job {path.name}")
        jobs.append((path, job))
    for path, job in jobs:
        write_json(path, job)
    write_json(work / "windows-manifest.json", {
        "mode": "mineru", "window_count": len(jobs), "jobs": [str(p) for p, _ in jobs],
        "worker": "cardification-grouper", "worker_prompt": str(PROMPT), "preferred_model": "flash",
    })
    return [job for _, job in jobs]


def resolve_page(page, decision):
    sources = {b["id"]: b for b in page["blocks"]}
    seen = set()
    groups = decision["groups"]
    role = decision.get("page_role", "content")
    if role not in {"content", "blank", "cover", "toc", "preface"} or (role == "blank" and sources):
        raise ValueError(f"Invalid page role {role} on page {page['page_number']}")
    if not isinstance(groups, list) or (not groups and role == "content"):
        raise ValueError(f"Missing semantic groups on content page {page['page_number']}")
    blocks = []
    for order, group in enumerate(groups, 1):
        ids = group["ids"]
        if not isinstance(ids, list) or not ids or not group.get("block_type"):
            raise ValueError(f"Invalid semantic group on page {page['page_number']}")
        if any(i not in sources or i in seen for i in ids) or len(set(ids)) != len(ids):
            raise ValueError(f"Duplicate, unknown or out-of-page source IDs: {ids}")
        if {"bbox", "markdown", "figures", "block_id", "reading_order"}.intersection(group):
            raise ValueError("Grouping output must reference source IDs for text, coordinates and figures")
        seen.update(ids)
        parts = [sources[i] for i in ids]
        boxes = [p["bbox"] for p in parts]
        markdown, figures = [], []
        for part in parts:
            if part.get("crop"):
                idx = len(figures) + 1
                figures.append({"fig_index": idx, "bbox": part["bbox"], "caption": part.get("caption", "")})
                markdown.append("{{FIG:" + str(idx) + "}}")
            if part["text"]:
                markdown.append(part["text"])
        block = {k: v for k, v in group.items() if k != "ids"}
        block.update(block_id=ids[0], mineru_ids=ids, reading_order=order,
                     bbox=[min(b[0] for b in boxes), min(b[1] for b in boxes),
                           max(b[2] for b in boxes), max(b[3] for b in boxes)],
                     markdown="\n\n".join(markdown), figures=figures)
        blocks.append(block)
    if seen != sources.keys():
        raise ValueError(f"Unassigned MinerU IDs: {sorted(sources.keys() - seen)}")
    return {"page_number": page["page_number"], "page_role": role, "blocks": blocks}


def grouping_snapshot(work: Path) -> str | None:
    """Bind Gate 1 to the grouping inputs and decisions used to build this package."""
    hashes = []
    for path in sorted((work / "semantic-jobs").glob("*-job.json")):
        output = work / "decisions" / path.name.replace("-job.json", ".json")
        hashes.append((path.name, sha256_file(path), sha256_file(output)))
    return sha256_bytes(json.dumps(hashes).encode()) if hashes else None


def matches_window(job: dict, data: dict, mode: str) -> bool:
    """Check identity and ordered coverage before caching or accepting a window."""
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list) or not data["pages"]:
        return False
    if mode == "mineru":
        if not job.get("job_id") or data.get("job_id") != job["job_id"]:
            return False
    elif data.get("window_id") != job["window_id"]:
        return False
    actual = [p.get("page_number") if isinstance(p, dict) else None for p in data["pages"]]
    expected = job.get("page_numbers") or [p["page_number"] for p in job.get("pages", [])]
    return all(type(n) is int for n in actual) and len(set(actual)) == len(actual) and actual == expected


def load_window_pages(work: Path) -> dict:
    pages = {}
    issues = []
    for path in sorted((work / "windows").glob("window-*-blocks.json")):
        data = read_json(path)
        window = path.name.removesuffix("-blocks.json")
        job_path = work / "jobs" / f"{window}-job.json"
        if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
            raise ValueError(f"Malformed window: {path.name}")
        # Legacy numbered windows may omit window_id. Never override a conflicting ID.
        data.setdefault("window_id", window)
        if (data["window_id"] != window or not data["pages"]
                or (job_path.is_file() and not matches_window(read_json(job_path), data, "visual"))):
            issues.append(f"Window ID or pages mismatch: {path.name}")
        for page in data["pages"]:
            n = page["page_number"]
            if type(n) is not int:
                raise ValueError(f"Invalid page number: {path.name}")
            if n in pages:
                issues.append(f"Duplicate page {n}: {path.name}")
            else:
                pages[n] = page
    jobs = sorted((work / "semantic-jobs").glob("*-job.json"))
    for path in jobs:
        job = read_json(path)
        output = work / "decisions" / f"{job['window_id']}.json"
        if not output.is_file():
            raise ValueError(f"Missing grouping decisions: {output}")
        result = read_json(output)
        if result.get("job_id") != job["job_id"]:
            raise ValueError(f"Stale grouping decisions: {output}")
        if [p["page_number"] for p in result["pages"]] != [p["page_number"] for p in job["pages"]]:
            raise ValueError(f"Grouping decision pages differ from {path.name}")
        for page, decision in zip(job["pages"], result["pages"]):
            n = page["page_number"]
            if n in pages:
                raise ValueError(f"Conflicting windows on page {n}")
            pages[n] = resolve_page(page, decision)
    # A worker may see a neighbouring source block before that neighbour has been grouped.
    if jobs:
        aliases = {source_id: block["block_id"]
                   for page in pages.values() for block in page.get("blocks", [])
                   for source_id in block.get("mineru_ids", [])}
        for page in pages.values():
            for block in page.get("blocks", []):
                if "mineru_ids" not in block:
                    continue
                for field in ("pair_with_block_id", "continues_from_block_id"):
                    if block.get(field):
                        block[field] = aliases.get(block[field], block[field])
                for field in ("related_block_ids", "motivates_block_ids", "applied_knowledge_ids"):
                    if block.get(field):
                        block[field] = [aliases.get(ref, ref) for ref in block[field]]
                if isinstance(block.get("inline_anchors"), list):
                    for ia in block["inline_anchors"]:
                        if isinstance(ia, dict) and ia.get("target_block_id"):
                            ia["target_block_id"] = aliases.get(ia["target_block_id"], ia["target_block_id"])
    index_path = work / "pages-index.json"
    if index_path.is_file():
        index = read_json(index_path)
        expected = set(index.get("selected_pages", [p["page_number"] for p in index.get("pages", [])]))
        if expected != set(pages):
            issues.append(f"Window coverage: missing={sorted(expected - pages.keys())}, extra={sorted(pages.keys() - expected)}")
    if issues:
        raise ValueError("; ".join(issues))
    return pages
