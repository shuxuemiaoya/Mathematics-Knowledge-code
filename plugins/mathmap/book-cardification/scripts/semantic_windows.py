"""Prepare compact grouping jobs and resolve their decisions into standard card blocks."""
from __future__ import annotations

import json
from pathlib import Path

from common import read_json, sha256_bytes, sha256_file, write_json

PROMPT = Path(__file__).resolve().parents[1] / "prompts/03_group_mineru_blocks.md"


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


def load_window_pages(work: Path) -> dict:
    pages = {}
    for path in sorted((work / "windows").glob("window-*-blocks.json")):
        for page in read_json(path)["pages"]:
            pages[int(page["page_number"])] = page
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
    if jobs and set(pages) != set(read_json(work / "pages-index.json")["selected_pages"]):
        raise ValueError("Window coverage differs from the prepared PDF pages")
    return pages
