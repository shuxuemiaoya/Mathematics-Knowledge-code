from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .common import ConfigurationError, load_json, load_profile, sha256_file, write_json_atomic


SOURCE_PART_RE = re.compile(
    r"<!--\s*source-part:(?P<part>\d+)\s+pages:(?P<start>\d+)-(?P<end>\d+)\s*-->"
)


def visible_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(filter(None, (visible_text(item) for item in value)))
    if isinstance(value, dict):
        return " ".join(filter(None, (visible_text(item) for item in value.values())))
    return ""


def normalize_evidence_text(value: str) -> str:
    value = re.sub(r"<!--.*?-->", "", value)
    value = re.sub(r"^\s*#{1,6}\s+", "", value)
    value = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", value)
    value = re.sub(r"<[^>]+>", "", value)
    value = value.replace("**", "").replace("__", "").replace("`", "")
    return re.sub(r"\s+", "", value).casefold()


def _part_number(path: Path) -> int:
    match = re.search(r"part-(\d+)", path.as_posix())
    if not match:
        raise ConfigurationError(f"Cannot determine PDF part from provenance path: {path}")
    return int(match.group(1))


def _select_content_lists(artifacts: list[dict[str, Any]]) -> list[Path]:
    grouped: dict[int, list[Path]] = defaultdict(list)
    for item in artifacts:
        path = Path(str(item.get("path", ""))).resolve()
        if not path.is_file() or sha256_file(path) != item.get("sha256"):
            raise ConfigurationError(f"MinerU provenance artifact is missing or changed: {path}")
        grouped[_part_number(path)].append(path)
    selected: list[Path] = []
    for part in sorted(grouped):
        choices = sorted(grouped[part])
        legacy = [path for path in choices if "_v2" not in path.name.casefold()]
        selected.append((legacy or choices)[0])
    return selected


def load_blocks(report: dict[str, Any], role: str) -> list[dict[str, Any]]:
    parts = {int(item["index"]): item for item in report.get("parts", [])}
    blocks: list[dict[str, Any]] = []
    for artifact in _select_content_lists(
        report.get("page_provenance", {}).get("artifacts", [])
    ):
        part = _part_number(artifact)
        part_meta = parts.get(part)
        if not part_meta:
            raise ConfigurationError(f"Conversion report has no metadata for part {part}")
        try:
            payload = json.loads(artifact.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            raise ConfigurationError(f"Cannot parse MinerU provenance {artifact}: {exc}") from exc
        if not isinstance(payload, list):
            raise ConfigurationError(f"MinerU provenance root must be an array: {artifact}")
        page_blocks: list[tuple[int, dict[str, Any]]] = []
        if payload and isinstance(payload[0], list):
            for page_index, items in enumerate(payload):
                for item in items:
                    if isinstance(item, dict):
                        page_blocks.append((page_index, item))
        else:
            for item in payload:
                if isinstance(item, dict) and isinstance(item.get("page_idx"), int):
                    page_blocks.append((int(item["page_idx"]), item))
        page_ordinals: dict[int, int] = defaultdict(int)
        for page_index, item in page_blocks:
            bbox = item.get("bbox")
            if not (
                isinstance(bbox, list)
                and len(bbox) == 4
                and all(isinstance(value, (int, float)) for value in bbox)
            ):
                continue
            text = str(item.get("text") or visible_text(item.get("content", {}))).strip()
            page_ordinals[page_index] += 1
            source_page = int(part_meta["start_page"]) + page_index
            blocks.append(
                {
                    "block_id": f"{role}:p{source_page}:b{page_ordinals[page_index]}",
                    "role": role,
                    "part": part,
                    "part_page_index": page_index,
                    "source_page": source_page,
                    "type": item.get("type"),
                    "text_level": item.get("text_level"),
                    "bbox": bbox,
                    "text": text,
                    "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                }
            )
    return blocks


def map_markdown_lines(markdown: Path, blocks: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Map raw lines to page/bbox evidence only when normalized containment is exact."""
    by_part: dict[int, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    exact_by_part: dict[int, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for block in blocks:
        if str(block.get("type", "")).casefold() in {
            "header",
            "footer",
            "page_header",
            "page_footer",
            "page_number",
        }:
            continue
        normalized = normalize_evidence_text(str(block.get("text", "")))
        if not normalized:
            continue
        by_part[int(block["part"])].append((normalized, block))
        exact_by_part[int(block["part"])][normalized].append(block)

    result: dict[str, list[dict[str, Any]]] = {}
    current_part = min(by_part, default=1)
    last_page_by_part: dict[int, int] = defaultdict(int)
    for raw_line, line in enumerate(markdown.read_text(encoding="utf-8-sig").splitlines(), 1):
        marker = SOURCE_PART_RE.search(line)
        if marker:
            current_part = int(marker.group("part"))
            continue
        normalized = normalize_evidence_text(line)
        if len(normalized) < 4:
            continue
        candidates = list(exact_by_part[current_part].get(normalized, []))
        method = "normalized-exact"
        if not candidates and len(normalized) >= 12:
            candidates = [
                block
                for block_text, block in by_part[current_part]
                if len(block_text) >= 10 and (normalized in block_text or (len(normalized) >= 20 and block_text in normalized))
            ]
            method = "normalized-containment"
        if not candidates:
            continue
        forward = [
            item
            for item in candidates
            if int(item["source_page"]) >= last_page_by_part[current_part]
        ]
        if not forward:
            continue
        earliest_page = min(int(item["source_page"]) for item in forward)
        # Guard against wild forward jumps caused by short repetitive headings/TOC text
        if last_page_by_part[current_part] > 0 and earliest_page - last_page_by_part[current_part] > 4 and len(normalized) < 25:
            continue
        candidates = [
            item for item in forward if int(item["source_page"]) == earliest_page
        ]
        last_page_by_part[current_part] = earliest_page
        result[str(raw_line)] = [
            {
                "block_id": item["block_id"],
                "source_page": item["source_page"],
                "bbox": item["bbox"],
                "type": item.get("type"),
                "match": method,
            }
            for item in candidates[:8]
        ]
    return result


def page_layouts(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .layout_reflow import inspect_page_symmetric_banners

    by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for block in blocks:
        by_page[int(block["source_page"])].append(block)
    layouts = []
    for page, items in sorted(by_page.items()):
        content = [
            item
            for item in items
            if item.get("type") not in {
                "header",
                "footer",
                "page_header",
                "page_footer",
                "page_number",
            }
            and str(item.get("text", "")).strip()
        ]
        left_edges = sorted(float(item["bbox"][0]) for item in content)
        left_edge_bands: list[float] = []
        for edge in left_edges:
            if not left_edge_bands or edge - left_edge_bands[-1] >= 60:
                left_edge_bands.append(edge)
        page_left = min((float(item["bbox"][0]) for item in content), default=0.0)
        page_right = max((float(item["bbox"][2]) for item in content), default=0.0)
        page_width = max(page_right - page_left, 1.0)
        midpoint = page_left + page_width / 2
        narrow = [
            item
            for item in content
            if float(item["bbox"][2]) - float(item["bbox"][0]) <= page_width * 0.6
        ]
        left_column = [
            item
            for item in narrow
            if (float(item["bbox"][0]) + float(item["bbox"][2])) / 2 < midpoint
        ]
        right_column = [item for item in narrow if item not in left_column]
        multi_column_risk = len(left_column) >= 2 and len(right_column) >= 2
        banner_info = inspect_page_symmetric_banners(items)
        layouts.append(
            {
                "source_page": page,
                "block_count": len(content),
                "left_edge_bands": [round(value, 1) for value in left_edge_bands],
                "narrow_left_block_count": len(left_column),
                "narrow_right_block_count": len(right_column),
                "multi_column_risk": multi_column_risk,
                "symmetric_banner_risk": banner_info["banners_with_above_right"] > 0,
                "symmetric_banner_count": len(banner_info["banners"]),
            }
        )
    return layouts


def build_provenance_index(profile_path: Path) -> dict[str, Any]:
    profile = load_profile(profile_path)
    staging = Path(profile["paths"]["staging_root"])
    sources: list[dict[str, Any]] = []
    for source in profile["sources"]:
        if source.get("kind") != "pdf":
            continue
        report_path = staging / f"{source['role']}-conversion-report.json"
        if not report_path.is_file():
            raise ConfigurationError(f"Conversion report is missing: {report_path}")
        report = load_json(report_path)
        blocks = load_blocks(report, str(source["role"]))
        if not blocks:
            raise ConfigurationError(
                f"No usable page/bbox blocks were found for PDF role {source['role']}"
            )
        markdown = Path(source["markdown_path"])
        line_map = map_markdown_lines(markdown, blocks)
        layouts = page_layouts(blocks)
        sources.append(
            {
                "role": source["role"],
                "markdown": str(markdown.resolve()),
                "markdown_sha256": sha256_file(markdown),
                "block_count": len(blocks),
                "mapped_line_count": len(line_map),
                "line_map": line_map,
                "page_layouts": layouts,
                "blocks": blocks,
            }
        )
    return {
        "schema_version": 1,
        "stage": "source-provenance-index",
        "status": "passed",
        "profile": profile["_profile_path"],
        "sources": sources,
    }


def write_provenance_index(profile_path: Path, output: Path) -> dict[str, Any]:
    value = build_provenance_index(profile_path)
    write_json_atomic(output, value, overwrite=output.exists())
    return value


def _resolve_raw_line_page(
    raw_line: int,
    line_map: dict[str, list[dict[str, Any]]],
    sorted_mapped_lines: list[int],
) -> dict[str, Any]:
    direct = line_map.get(str(raw_line))
    if direct:
        primary = direct[0]
        return {
            "match_type": "exact",
            "source_page": primary.get("source_page"),
            "bbox": primary.get("bbox"),
            "block_id": primary.get("block_id"),
            "candidates": direct,
        }
    if not sorted_mapped_lines:
        return {
            "match_type": "unmapped",
            "source_page": None,
            "bbox": None,
            "block_id": None,
            "candidates": [],
        }
    import bisect

    pos = bisect.bisect_left(sorted_mapped_lines, raw_line)
    prev_line = sorted_mapped_lines[pos - 1] if pos > 0 else None
    next_line = sorted_mapped_lines[pos] if pos < len(sorted_mapped_lines) else None
    chosen_line: int | None = None
    if prev_line is not None and next_line is not None:
        chosen_line = (
            prev_line
            if (raw_line - prev_line) <= (next_line - raw_line)
            else next_line
        )
    else:
        chosen_line = prev_line if prev_line is not None else next_line
    assert chosen_line is not None
    nearest = line_map[str(chosen_line)][0]
    return {
        "match_type": "nearest",
        "nearest_raw_line": chosen_line,
        "line_distance": abs(raw_line - chosen_line),
        "source_page": nearest.get("source_page"),
        "bbox": nearest.get("bbox"),
        "block_id": nearest.get("block_id"),
        "prev_mapped_page": line_map[str(prev_line)][0].get("source_page") if prev_line is not None else None,
        "next_mapped_page": line_map[str(next_line)][0].get("source_page") if next_line is not None else None,
    }


def lookup_page_for(
    profile_path: Path,
    *,
    context: str | None = None,
    corpus_lines: list[int] | None = None,
    raw_lines: list[int] | None = None,
    role: str | None = None,
) -> dict[str, Any]:
    """Resolve corpus line(s) or raw Markdown line(s) to PDF source_page and bbox provenance."""
    profile = load_profile(profile_path, verify_sources=False)
    staging = Path(profile["paths"]["staging_root"])
    coverage_path = staging / "hierarchy-coverage-manifest.json"
    provenance_path = staging / "source-provenance-index.json"
    if not corpus_lines and not raw_lines:
        raise ConfigurationError("page-for requires at least one --corpus-line or --raw-line")
    if corpus_lines and not context:
        raise ConfigurationError("page-for requires --context when using --corpus-line")

    coverage = load_json(coverage_path) if coverage_path.is_file() else {}
    target_role = role or str(coverage.get("source_role") or "")
    provenance = load_json(provenance_path) if provenance_path.is_file() else {"sources": []}
    sources = provenance.get("sources", [])
    source_entry = next(
        (item for item in sources if target_role and str(item.get("role")) == target_role),
        sources[0] if sources else None,
    )
    line_map: dict[str, list[dict[str, Any]]] = (
        source_entry.get("line_map", {}) if source_entry else {}
    )
    sorted_mapped_lines = sorted(int(key) for key in line_map if str(key).isdigit())
    raw_markdown_lines: list[str] = []
    if source_entry and source_entry.get("markdown") and Path(source_entry["markdown"]).is_file():
        raw_markdown_lines = Path(source_entry["markdown"]).read_text(encoding="utf-8-sig").splitlines()

    results: list[dict[str, Any]] = []
    if corpus_lines:
        if not coverage_path.is_file():
            raise ConfigurationError(
                f"hierarchy-coverage-manifest.json is required for --corpus-line lookup: {coverage_path}"
            )
        notes = coverage.get("notes", [])
        note = next(
            (
                item
                for item in notes
                if str(item.get("key")) == context or str(item.get("answer_context")) == context
            ),
            None,
        )
        if note is None:
            raise ConfigurationError(f"Context not found in hierarchy-coverage-manifest.json: {context}")
        source_line_map = note.get("source_line_map") or []
        corpus_text_lines: list[str] = []
        content_source = note.get("content_source")
        if content_source and Path(content_source).is_file():
            corpus_text_lines = Path(content_source).read_text(encoding="utf-8-sig").splitlines()
        for line_no in corpus_lines:
            if line_no < 1 or line_no > len(source_line_map):
                results.append(
                    {
                        "context": note.get("key"),
                        "corpus_line": line_no,
                        "raw_line": None,
                        "match_type": "out-of-range",
                        "source_page": None,
                        "corpus_line_count": len(source_line_map),
                    }
                )
                continue
            mapped_raw = source_line_map[line_no - 1]
            preview = (
                corpus_text_lines[line_no - 1][:120]
                if 1 <= line_no <= len(corpus_text_lines)
                else None
            )
            if mapped_raw is None:
                results.append(
                    {
                        "context": note.get("key"),
                        "corpus_line": line_no,
                        "raw_line": None,
                        "match_type": "synthetic-line",
                        "source_page": None,
                        "preview": preview,
                    }
                )
                continue
            resolved = _resolve_raw_line_page(int(mapped_raw), line_map, sorted_mapped_lines)
            results.append(
                {
                    "context": note.get("key"),
                    "corpus_line": line_no,
                    "raw_line": int(mapped_raw),
                    "preview": preview,
                    **resolved,
                }
            )

    for raw_no in raw_lines or []:
        resolved = _resolve_raw_line_page(int(raw_no), line_map, sorted_mapped_lines)
        preview = (
            raw_markdown_lines[raw_no - 1][:120]
            if 1 <= raw_no <= len(raw_markdown_lines)
            else None
        )
        results.append(
            {
                "raw_line": int(raw_no),
                "preview": preview,
                **resolved,
            }
        )

    return {
        "schema_version": 1,
        "stage": "page-for",
        "status": "passed",
        "profile": profile["_profile_path"],
        "role": source_entry.get("role") if source_entry else target_role or None,
        "provenance_available": bool(source_entry),
        "results": results,
    }
