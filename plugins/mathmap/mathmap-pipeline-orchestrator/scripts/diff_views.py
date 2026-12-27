"""Bounded agent-facing views of the complete adapter or submission report."""
from collections import Counter
import json
from pathlib import Path
import re

from runtime_guard import digest, file_sha

BLOCKING = ("example-in-answer", "missing-question", "wrong-owner")
PAGE_SIZE = 6


def group_id(group):
    # Earlier run directories already contain review reports without IDs.
    return group.get("id") or digest([group[k] for k in ("kind", "excerpt", "matched_roles", "expected", "actual")])[:16]


def clipped(value, limit):
    text = str(value)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def diff_summary(report, path, offset=0):
    if offset < 0:
        raise ValueError("offset 须为非负整数")
    groups = sorted(report["diff"], key=lambda g: (
        BLOCKING.index(g["kind"]) if g["kind"] in BLOCKING else len(BLOCKING),
        -len(g["locations"]), group_id(g)))
    counts = Counter()
    for group in groups:
        counts[group["kind"]] += len(group["locations"])
    samples = []
    for group in groups[offset:offset + PAGE_SIZE]:
        loc = group["locations"][0]
        sample = {k: clipped(loc[k], 64) for k in ("pdf_page", "line", "parent", "question") if k in loc}
        samples.append({"id": group_id(group), "kind": group["kind"], "count": len(group["locations"]),
                        "excerpt": clipped(group["excerpt"], 72), "sample": sample})
    result = {"scope": report.get("scope"), "template": report.get("template"), "revision": report.get("revision"),
            "observations": report["observations"], "diff_count": report["diff_count"], "by_kind": dict(counts),
            "group_count": len(groups), "groups": samples, "report": str(path),
            "next_offset": offset + PAGE_SIZE if offset + PAGE_SIZE < len(groups) else None}
    if "replay" in report:
        result["replay"] = report["replay"]
    return result


def _nearby_lines(path, loc, label):
    number = loc.get("line")
    if type(number) is not int or number < 1:
        return []
    rows = []
    with path.open(encoding="utf-8-sig") as source:
        for n, line in enumerate(source, 1):
            if n < number - 1:
                continue
            if n > number + 1:
                break
            start = 0
            if n == number:
                pos = loc.get("char_column", 0) - 1
                if pos < 0:
                    match = re.search(r"\s*".join(map(re.escape, label.split())), line)
                    pos = match.start() if match else 0
                start = max(0, pos - 44)
            rows.append({"line": n, "column": start + 1, "text": clipped(line[start:].rstrip(), 180)})
    return rows


def diff_view(run_dir, scope="adapter", *, group=None, member=1, offset=0):
    root = Path(run_dir)
    if scope not in {"adapter", "pilot", "full"}:
        raise ValueError("未知审核范围")
    path = root / "adapter-diff.json" if scope == "adapter" else root / "book-reviews" / scope / "diff.json"
    report = json.loads(path.read_text())
    if group is None:
        return diff_summary(report, path, offset)
    item = next((g for g in report["diff"] if group_id(g) == group), None)
    if not item or not 1 <= member <= len(item["locations"]):
        raise ValueError("当前报告没有该组或成员，请按最新摘要中的 ID 和数量查询")
    loc = item["locations"][member - 1]
    label = loc.get("excerpt", item["excerpt"])
    result = {"id": group, "kind": item["kind"], "member": member, "count": len(item["locations"]),
              "excerpt": clipped(label, 180), "expected": item["expected"], "actual": item["actual"],
              "matched_roles": item["matched_roles"], "location": {k: v for k, v in loc.items() if k != "excerpt"}}
    binding = report.get("raw_source")
    if loc.get("file"):
        if not report.get("package"):
            return result
        package = Path(report["package"]).resolve()
        source = (package / loc["file"]).resolve()
        if not source.is_relative_to(package):
            raise ValueError("证据文件不在提交的审核包内")
        expected_sha = report.get("answer_hashes", {}).get(loc["file"])
    elif binding:
        source, expected_sha = Path(binding["path"]), binding["sha256"]
    else:
        return result
    if expected_sha and file_sha(source) != expected_sha:
        raise ValueError("证据文件已变化，请重新生成差异")
    result.update(source=str(source), context=_nearby_lines(source, loc, label))
    return result
