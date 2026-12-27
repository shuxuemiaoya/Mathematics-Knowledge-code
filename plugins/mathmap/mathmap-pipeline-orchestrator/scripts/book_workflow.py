"""Book-scoped adapter preparation and snapshot-bound first-unit/full-book reviews."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from pipeline_state import STAGES, _atomic_write_json
from runtime_guard import digest, file_sha
from diff_views import BLOCKING, diff_summary
from series_templates import answer_boundary_diffs, differences, matching_rules, portable, prepare, publish
from textbook_review import snapshot

GENRES = {"textbook", "workbook-hybrid", "exercise-only", "exam-paper"}


def registry(state):
    return Path(state["target_vault"]) / ".mathmap-series"


def _overlay(base, changes):
    result = deepcopy(base)
    for key, value in changes.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _overlay(result[key], value)
        else:
            result[key] = value
    return result


def prepare_adapter(run_dir, state, series, observations, local, scope=None, *, raw_source=None,
                    group=None, role=None):
    if not series.strip():
        raise ValueError("请提供原书的系列名或独立书名")
    plan = state["processing_plan"]
    flow = state["book_workflow"]
    baseline = flow.get("baseline") if flow.get("series") == series else None
    path = Path(run_dir)
    scope = scope or ("full" if flow.get("pilot", {}).get("approved") else "pilot")
    if scope == "full" and not approved(state, "pilot"):
        raise ValueError("首章批准后才能绑定全书 adapter")
    draft = path / "book-adapter.json"
    members = set()
    if group is not None:
        if (not role or set(local) != {"series_role_changes"} or not local["series_role_changes"]
                or flow.get("series") != series or flow.get("adapter_scope") != scope):
            raise ValueError("组内判断需使用本册当前范围、目标角色和 series_role_changes 增量")
        previous = json.loads((path / "adapter-diff.json").read_text())
        selected = next((g for g in previous["diff"] if g.get("id") == group), None)
        if not selected or selected["kind"] not in {"unmatched-line", "new-band", "role-mismatch", "overlapping-rules"}:
            raise ValueError("仅当前报告中的栏目规则差异可按组回放，题号和归属需逐条核对")
        if selected["expected"] and selected["expected"] != role:
            raise ValueError("目标角色与原图观察冲突")
        observations = json.loads((path / "book-observations.json").read_text())
        raw_source = previous.get("raw_source")
        if raw_source and file_sha(raw_source["path"]) != raw_source["sha256"]:
            raise ValueError("冻结原文已变化，请重新生成差异")
        old_rules = portable(json.loads(draft.read_text()))
        for i, row in enumerate(observations):
            before = differences(old_rules, [row])
            if before and before[0]["id"] == group:
                members.add(i)
                row["expected_role"] = role
                row["role_review_group"] = group
                row.pop("reviewed_boundary", None)
        if len(members) != len(selected["locations"]):
            raise ValueError("组成员已变化，请重新生成差异")
    if flow.get("series") == series and draft.is_file():
        prior = json.loads(draft.read_text())
        if flow.get("adapter_scope") != scope:
            prior = portable(prior)
        local = _overlay(prior, local)
    adapter, report = prepare(registry(state), plan["subject"], plan["document_genre"],
                              series, observations, local, baseline=baseline)
    if group is not None:
        rules = portable(adapter)
        for i, row in enumerate(observations):
            if i not in members:
                label = row["text"].strip()
                if matching_rules(old_rules, label) != matching_rules(rules, label):
                    raise ValueError(f"增量影响组外观察（原文 {label[:60]}），请收窄规则或重新提交本册覆盖")
        residual = differences(rules, [observations[i] for i in sorted(members)])
        report["replay"] = {"id": group, "checked": len(members),
                            "remaining": sum(len(g["locations"]) for g in residual)}
    report["scope"] = scope
    if raw_source:
        report["raw_source"] = raw_source
    if group is not None:
        # A rule decision revises the evidence for any pending submission.
        flow.pop(scope, None)
        if scope == "pilot":
            flow.pop("full", None)
    if scope == "pilot" and flow.get("pilot", {}).get("approved"):
        flow.pop("pilot", None)
        flow.pop("full", None)
    flow["adapter_scope"] = scope
    if report["template"] and not baseline:
        for version in registry(state).glob("*/*.json"):
            candidate = json.loads(version.read_text())
            if candidate["id"] == report["template"]:
                baseline = candidate
                break
    flow["baseline"] = baseline
    if flow.get("full") and (flow["series"] != series or
                             json.loads(Path(flow["full"]["adapter"]).read_text()) != adapter):
        flow.pop("full")

    _atomic_write_json(path / "book-adapter.json", adapter)
    _atomic_write_json(path / "adapter-diff.json", report)
    _atomic_write_json(path / "book-observations.json", observations)
    state["book_workflow"]["series"] = series
    return report


def review_signature(record):
    package = Path(record["package"])
    if not any(package.rglob("*.md")):
        raise ValueError("待审目录缺少可打开的 Markdown 产物")
    pilot = record["pilot_input"]
    if file_sha(pilot["path"]) != pilot["sha256"]:
        raise ValueError("首章截取文件已变化")
    if record["scope"] == "full" and file_sha(record["live_adapter"]) != file_sha(record["adapter"]):
        raise ValueError("运行中的全书 adapter 已变化，请重新提交该版本")
    return digest([snapshot(package)["sha256"], file_sha(package / ".mathmap-book-review.json"), pilot,
                   file_sha(record["adapter"]), file_sha(record["observations"]),
                   record["series"], record["source"], record["scope"]])


def approved(state, scope):
    record = state["book_workflow"].get(scope, {})
    if not record.get("approved"):
        return False
    try:
        return record["approved"] == review_signature(record)
    except (ValueError, OSError):
        return False


def prepare_pilot(run_dir, state, first, last):
    """Freeze only the physical pages or source lines identified from the contents page."""
    source = Path(state["runtime_lock"]["source"]["path"])
    directory = Path(run_dir) / "pilot-input"
    directory.mkdir(exist_ok=True)
    if first < 1 or last < first:
        raise ValueError("首章起止范围无效")
    if source.suffix.lower() == ".pdf":
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(str(source))
        if last > len(reader.pages):
            raise ValueError("首章范围超出 PDF")
        writer = PdfWriter()
        writer.append(reader, pages=(first - 1, last))
        target = directory / "pilot.pdf"
        with target.with_suffix(".tmp").open("wb") as stream:
            writer.write(stream)
    else:
        if source.suffix.lower() == ".docx":
            import zipfile
            from xml.etree import ElementTree
            with zipfile.ZipFile(source) as archive:
                xml = ElementTree.fromstring(archive.read("word/document.xml"))
            lines = ["".join(t.text or "" for t in p.findall(".//{*}t")) for p in xml.findall(".//{*}p")]
        else:
            lines = source.read_text(encoding="utf-8-sig").splitlines()
        if last > len(lines):
            raise ValueError("首章范围超出原文")
        target = directory / "pilot.md"
        target.with_suffix(".tmp").write_text("\n".join(lines[first - 1:last]) + "\n")
    target.with_suffix(".tmp").replace(target)
    info = {"path": str(target.resolve()), "first": first, "last": last, "sha256": file_sha(target)}
    flow = state["book_workflow"]
    if flow.get("pilot_input") != info:
        flow.pop("pilot", None)
        flow.pop("full", None)
    flow["pilot_input"] = info
    return info


def submit(run_dir, state, scope, package):
    root = Path(run_dir)
    flow = state["book_workflow"]
    if scope == "pilot" and not flow.get("pilot_input"):
        raise ValueError("请先用 prepare-pilot 绑定首章范围")
    if scope == "full" and not approved(state, "pilot"):
        raise ValueError("请先完成首章审核")
    if scope == "full" and state["stages"][STAGES[1]]["status"] != "passed":
        raise ValueError("请先完成全书切分")
    if flow.get("adapter_scope") != scope:
        raise ValueError("请先按本次审核范围重新绑定原文和 adapter")
    package = Path(package).resolve(strict=True)
    # Keep each submitted adapter immutable; expanding the book after its pilot is expected.
    folder = root / "book-reviews" / scope
    if scope == "full" and package == Path(flow["pilot"]["package"]):
        raise ValueError("首章样本单独保存，以便全书复核和模板回放")
    if folder.resolve().is_relative_to(package):
        raise ValueError("待审目录应仅含切分产物，请与运行目录分开")
    adapter = json.loads((root / "book-adapter.json").read_text())
    observations = json.loads((root / "book-observations.json").read_text())
    # A cross-reference can look like a new example. The exception is bound to this
    # exact answer file's content and line, so a later edit requires fresh review.
    citations = {(row.get("file"), row.get("line"), row.get("file_sha256"))
                 for row in observations if row.get("resolution") == "source-cross-reference" and row.get("evidence")}
    answer_hashes = {}
    for row in answer_boundary_diffs(package):
        if row["file"] not in answer_hashes:
            answer_hashes[row["file"]] = file_sha(package / row["file"])
        if (row["file"], row["line"], answer_hashes[row["file"]]) not in citations:
            observations.append(row)
    report = json.loads((root / "adapter-diff.json").read_text())
    report["diff"] = differences(portable(adapter), observations)
    report["diff_count"] = sum(len(item["locations"]) for item in report["diff"])
    report.update(scope=scope, observations=len(observations), package=str(package), answer_hashes=answer_hashes)
    _atomic_write_json(folder / "diff.json", report)
    if not observations:
        raise ValueError("请补充原图结构或原文行定位后再提交审核")
    for name, data in (("adapter", adapter), ("observations", observations)):
        _atomic_write_json(folder / (name + ".json"), data)
    record = {"package": str(package), "scope": scope, "source": state["runtime_lock"]["source"]["sha256"],
              "series": flow["series"], "adapter": str(folder / "adapter.json"),
              "observations": str(folder / "observations.json")}
    record["live_adapter"] = str((root / "book-adapter.json").resolve())
    record["pilot_input"] = flow["pilot_input"]
    pointer = package / ".mathmap-book-review.json"
    marker = {"run_dir": str(root.resolve()), "package": str(package), "scope": scope}
    if pointer.exists() and json.loads(pointer.read_text()) != marker:
        raise ValueError("待审目录已绑定其他版本，请另选当前版本的产物目录")
    _atomic_write_json(pointer, marker)
    record["submitted"] = review_signature(record)
    flow[scope] = record
    if scope == "pilot":
        flow.pop("full", None)
    return {"status": "awaiting_" + scope + "_review", "package": str(package),
            "diff": str(folder / "diff.json"), "snapshot": record["submitted"],
            "summary": diff_summary(report, folder / "diff.json")}


def approve_review(state, scope, reason):
    if not reason.strip():
        raise ValueError("请记录用户对本版本的明确批准")
    record = state["book_workflow"].get(scope)
    if record is None:
        raise ValueError("请先提交本阶段的待审目录")
    observations = json.loads(Path(record["observations"]).read_text())
    rules = portable(json.loads(Path(record["adapter"]).read_text()))
    if (any(row.get("issue") in BLOCKING for row in observations) or
            any(g["kind"] in BLOCKING for g in differences(rules, observations))):
        raise ValueError("先核对差异中的漏题、错归属和答案内新例号，再提交修订版")
    if differences(rules, [row for row in observations if row.get("role_review_group")]):
        raise ValueError("栏目规则回放还有未命中的成员，请复核剩余差异")
    if record["submitted"] != review_signature(record):
        raise ValueError("审核材料已变动，请重新提交当前版本")
    if scope == "full":
        if not approved(state, "pilot"):
            raise ValueError("首章已变化，请重新审核")
        plan = state["processing_plan"]
        record["template"] = publish(registry(state), plan["subject"], plan["document_genre"],
                                     record["series"], json.loads(Path(record["adapter"]).read_text()),
                                     json.loads(Path(record["observations"]).read_text()), record["source"])
    record.update(approved=record["submitted"], reason=reason)
    return {"scope": scope, "status": "approved", "template": record.get("template")}


def required_review(state, step):
    if "book_workflow" not in state:
        return None
    if step["stage"] == STAGES[1]:
        if step.get("book_scope") == "pilot" and not step.get("complete_stage"):
            return None
        return "pilot"
    if step["stage"] == STAGES[3]:
        return "full"
    return None
