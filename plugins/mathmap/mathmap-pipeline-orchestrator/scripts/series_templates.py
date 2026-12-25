"""Distil reviewed format rules and apply a compatible baseline to a new book."""
from __future__ import annotations

import fcntl
import json
import re
from pathlib import Path
from html import unescape

from pipeline_state import _atomic_write_json
from runtime_guard import digest

# Positive list: source anchors, paths, recovered content and approvals stay in the book.
FIELDS = {
    "content": ("unknown_label_policy", "question_patterns", "inline_question_patterns",
                "roles", "question_scopes", "require_question_type", "question_kind_rules", "worked_example_solution_patterns"),
    "hierarchy": ("question_ownership_policy",),
    "answers": ("answer_patterns", "inline_answer_patterns"),
    "knowledge": ("presentation", "enabled"),
    "series_layout": ("publisher", "edition_family", "columns", "answer_mode", "numbering_scope", "band_order"),
}
ROLE_FIELDS = {"role", "depth", "pattern", "heading_only", "answer_context", "answer_context_template"}


def portable(adapter):
    rules = {}
    for group, keys in FIELDS.items():
        subset = {}
        for key in keys:
            value = adapter.get(group, {}).get(key)
            if value is None:
                continue
            if key == "roles":
                value = [{k: v for k, v in role.items() if k in ROLE_FIELDS} for role in value]
                for role in value:
                    re.compile(role["pattern"])
            if key == "question_kind_rules":
                fields = {"kind", "pattern", "answer_handling", "solution_layout", "answer_shape",
                          "solution_start_patterns", "solution_resume_patterns", "preserve_internal_headings",
                          "atomize_interleaved_subquestions", "atomized_subquestion_patterns"}
                value = [{k: v for k, v in rule.items() if k in fields} for rule in value]
            if key == "question_scopes":
                value = [row for row in value if row and set(row) <= {"roles", "kinds"}]
                if not value:
                    continue
            subset[key] = value
        if subset:
            rules[group] = subset
    return rules


def observed_headings(text):
    """Cheap provisional probe. Image/OCR observations replace this during pilot review."""
    rows, parents = [], []
    for n, line in enumerate(text.splitlines(), 1):
        heading = re.match(r"^\s*(#{1,6})\s+(\S.*)", line)
        if not heading:
            continue
        depth, label = len(heading[1]), heading[2].strip()
        while parents and parents[-1][0] >= depth:
            parents.pop()
        row = {"text": label, "line": n, "layout": f"h{depth}",
               "band": bool(re.search(r"(?:帮|专练|新考法|题型|专题|训练)", label))}
        if parents:
            row["parent"] = " / ".join(title for _, title in parents)
        rows.append(row)
        parents.append((depth, label))
    return rows


def inspect_source(raw_path, manifest_path=None, reviewed=()):
    """Identify source markers even inside OCR tables; compare with the generated Q ledger."""
    lines = raw_path.read_text(encoding="utf-8-sig").splitlines()
    rows = observed_headings("\n".join(lines))
    headings = {(row["line"], row["text"]): row for row in rows}
    examples = re.compile(r"(?:^|<t[dh][^>]*>|(?<=\s))例\s*(\d+(?:\s*[-－–—]\s*\d+)?)(?=\s|[.【（(\[]|[\u4e00-\u9fff])")
    questions = json.loads(manifest_path.read_text())["questions"] if manifest_path else []
    by_location = {}
    for q in questions:
        by_location.setdefault(q.get("source_markdown_line"), []).append(q)
    for n, line in enumerate(lines, 1):
        for m in examples.finditer(unescape(line)):
            number = re.sub(r"\s+", "", re.sub(r"[－–—]", "-", m[1]))
            if manifest_path and not any(str(q["number"]) == number for q in by_location.get(n, [])):
                rows.append({"text": "例 " + number, "question": number, "line": n, "issue": "missing-question"})
    for observation in reviewed:
        row = dict(observation)
        if manifest_path and row.get("expected_entry") and row.get("question"):
            matches = [q for q in by_location.get(row.get("line"), []) if str(q["number"]) == str(row["question"])]
            actual = [q["source_note_key"] for q in matches]
            if actual != [row["expected_entry"]]:
                row.update(issue="wrong-owner" if actual else "missing-question",
                           actual_role=", ".join(actual), expected_role=row["expected_entry"])
        # The image review can supply the true parent of a flat OCR heading.
        # Bind only an exact line/title pair, preserving distinct conflicts.
        structural = not any(row.get(k) for k in ("question", "issue", "resolution", "missing"))
        heading = headings.pop((row.get("line"), row["text"].strip()), None) if structural else None
        if heading is not None:
            heading.update(row)
        else:
            rows.append(row)
    return rows


def answer_boundary_diffs(package):
    """Look for a new worked example inside an answer, including OCR table cells."""
    pattern = re.compile(r"(?:^|<td[^>]*>|[。.$＞>\s])例\s*(\d+(?:[-－–—]\d+)?)\s*(?=已知|下列|如图|[【（(])")
    rows = []
    for path in sorted(package.rglob("Q*A*.md")):
        if not re.fullmatch(r"Q\d+A\d+", path.stem):
            continue
        for line, text in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            for m in pattern.finditer(text):
                rows.append({"issue": "example-in-answer", "text": "例" + m[1],
                             "question": m[1], "line": line, "char_column": text.index("例", m.start()) + 1,
                             "file": path.relative_to(package).as_posix()})
    return rows


def matching_rules(rules, label):
    return [r for r in rules.get("content", {}).get("roles", [])
            if re.search(r["pattern"], label) or re.search(r["pattern"], "## " + label)]


def differences(rules, observations):
    found = {}
    for row in observations:
        if row.get("resolution") == "source-cross-reference" and row.get("evidence"):
            continue
        label = row["text"].strip()
        matched = matching_rules(rules, label)
        hit = [r["role"] for r in matched]
        actual = row.get("actual_role")
        expected = row.get("expected_role")
        issue = row.get("issue")
        if not issue:
            if row.get("missing") and row.get("required"):
                issue = "missing-required"
            elif row.get("missing"):
                continue
            elif expected and actual is not None and expected != actual:
                issue = "wrong-owner"
            elif len(set(hit)) > 1:
                issue = "overlapping-rules"
            elif expected and hit and expected not in hit:
                issue = "role-mismatch"
            elif not hit:
                if row.get("reviewed_boundary") and expected and (actual is None or actual == expected):
                    continue
                issue = "new-band" if row.get("band") else "unmatched-line"
        if issue:
            shape = label
            has_context = row.get("parent") and (row.get("layout") or row.get("region"))
            if issue in {"new-band", "unmatched-line", "role-mismatch", "overlapping-rules"} and has_context:
                ordinal = re.match(r"^(知识点|题型|考向|专题)\s*[0-9]+(?=\s|$)", label)
                if ordinal:
                    # Different titles share a decision only with an observed common role.
                    shape = ordinal[1] + " #" + ("" if expected else label[ordinal.end():])
            context = {k: row[k] for k in ("parent", "layout", "region", "file") if k in row}
            if not has_context or issue in {"example-in-answer", "missing-question", "wrong-owner", "missing-required"}:
                context.update({k: row[k] for k in ("pdf_page", "line", "char_column", "question") if k in row})
            key = digest([issue, shape, expected, actual, matched, context])
            entry = found.setdefault(key, {"id": key[:16], "kind": issue, "excerpt": label, "matched_roles": hit,
                                           "expected": expected, "actual": actual, "locations": []})
            location = {k: row[k] for k in ("pdf_page", "printed_page", "line", "end_line", "char_column",
                        "layout", "region", "parent", "question", "file") if k in row}
            if label != entry["excerpt"]:
                location["excerpt"] = label
            entry["locations"].append(location)
    return list(found.values())


def match(registry, subject, genre, series, observations, layout=None):
    candidates = []
    for path in sorted(registry.glob("*/*.json")):
        record = json.loads(path.read_text())
        if (record["subject"], record["genre"]) != (subject, genre):
            continue
        structural = [r for r in observations if not r.get("issue")]
        diff = differences(record["rules"], structural)
        hits = len(structural) - sum(len(item["locations"]) for item in diff)
        same_series = bool(record["series"] and record["series"] in series)
        dimensions = record["rules"].get("series_layout", {})
        comparable = [(dimensions[k], v) for k, v in (layout or {}).items() if k in dimensions]
        agreements = sum(old == new for old, new in comparable)
        if structural and hits == 0 and not agreements:
            continue
        if not same_series and (not structural or hits <= len(structural) / 2):
            continue
        candidates.append(((hits, 2 * agreements - len(comparable), same_series, record["revision"]), record))
    if not candidates:
        return None
    return max(candidates, key=lambda c: c[0])[1]


def prepare(registry, subject, genre, series, observations, local, *, baseline=None):
    base = baseline or match(registry, subject, genre, series, observations, local.get("series_layout"))
    # Bind this book's anchors/policies last. Never modify the selected version in place.
    local = json.loads(json.dumps(local))
    adapter = json.loads(json.dumps((base or {}).get("rules", {})))
    for k, v in local.items():
        if isinstance(v, dict) and isinstance(adapter.get(k), dict):
            adapter[k].update(v)
        else:
            adapter[k] = v
    for change in local.get("series_role_changes", []):
        roles = adapter.setdefault("content", {}).setdefault("roles", [])
        if "replace_pattern" in change:
            old = [i for i, r in enumerate(roles) if r["pattern"] == change["replace_pattern"]]
            if len(old) != 1:
                raise ValueError("要更改的栏目规则未唯一命中")
            index = old[0]
            if change.get("rule"):
                roles[index] = change["rule"]
            else:
                roles.pop(index)
        elif change["rule"] not in roles:
            roles.append(change["rule"])
    adapter.pop("series_role_changes", None)
    rules = portable(adapter)
    report = differences(rules, observations)
    return adapter, {"template": base["id"] if base else None,
                     "revision": base["revision"] if base else None,
                     "observations": len(observations), "diff_count": sum(len(r["locations"]) for r in report), "diff": report}


def publish(registry, subject, genre, series, adapter, observations, source_sha):
    rules = portable(adapter)
    if not rules:
        raise ValueError("系列模板需要可复用的栏目或切分规则")
    directory = registry / digest([subject, genre, series])[:24]
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        versions = [json.loads(p.read_text()) for p in sorted(directory.glob("*.json"))]
        # Only confirmed structural examples are used for replay. Store no book coordinates.
        examples = [{"text": row["text"], "expected_role": row["expected_role"]}
                    for row in observations if row.get("expected_role") and not row.get("issue")]
        conflicts = differences(rules, examples)
        if conflicts:
            raise ValueError("候选模板未通过本册已确认的栏目样例回放，请核对 adapter 与观察记录")
        for v in versions:
            if v["rules"] == rules:
                record = v
                break
        else:
            previous = versions[-1] if versions else None
            conflicts = differences(rules, previous["examples"]) if previous else []
            record = {"id": digest([subject, genre, series, rules]), "revision": len(versions) + 1,
                      "series": series, "subject": subject, "genre": genre, "rules": rules,
                      "variant_of": previous["id"] if conflicts else None,
                      "examples": previous["examples"] if previous and not conflicts else [], "sources": []}
        record["examples"] = [json.loads(s) for s in sorted(
            {json.dumps(x, sort_keys=True) for x in record["examples"] + examples})]
        record["sources"] = sorted(set(record["sources"]) | {source_sha})
        _atomic_write_json(directory / f"{record['revision']:06}.json", record)
        return record["id"]
