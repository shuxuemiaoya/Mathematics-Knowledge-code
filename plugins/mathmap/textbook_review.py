"""Visible textbook review packages and a snapshot-bound user approval barrier."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
ACTION = "import-reviewed-textbook"
MARKER = ".mathmap-review.json"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def snapshot(package):
    package = Path(package).resolve(strict=True)
    files = {}
    for path in sorted(package.rglob("*")):
        if path.is_symlink():
            raise ValueError("Review package cannot contain symbolic links")
        if path.is_file() and path.name not in {MARKER, ".mathmap-book-review.json", ".DS_Store"}:
            files[path.relative_to(package).as_posix()] = _sha(path)
    sha = hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return {"sha256": sha, "files": files}


def review_path(vault, spec):
    vault = Path(vault).resolve()
    level = spec.get("school_level", "高中")
    if level not in {"初中", "高中"}:
        raise ValueError("school_level must be 初中 or 高中")
    name = spec.get("book_title") or spec["source_label"]
    if not isinstance(name, str) or name in {".", ".."} or any(c in name for c in '/\\\0\n\r'):
        raise ValueError("Book title must be a single safe folder name")
    raw_path = vault / level / "课本" / name
    if any(p.is_symlink() for p in (raw_path, raw_path.parent, raw_path.parent.parent)):
        raise ValueError("Review folder cannot use symbolic links")
    path = raw_path.resolve()
    if not path.is_relative_to(vault) or path == vault:
        raise ValueError("Review folder escapes the vault")
    return path


def validate_package(package):
    pkg = Path(package)
    if (pkg / "_cardification/cardification-manifest.json").is_file() and not (pkg / "chunking-report.json").is_file():
        sys.path.insert(0, str(ROOT / "book-cardification/scripts"))
        from validate_cards import validate_book_dir
        result = validate_book_dir(pkg, write_report=False)
    else:
        sys.path.insert(0, str(ROOT.parent / "弃用/book-llmwiki-chunks-agent/scripts"))
        from validate_chunks import validate_chunk_corpus
        result = validate_chunk_corpus(pkg, refresh_report=False)
    if result.get("status") != "passed":
        raise ValueError("Textbook review package failed validation: " + str(result.get("errors", [])[:5]))
    return result


def _entry(record):
    package = Path(record["package_path"])
    report = json.loads((package / "chunking-report.json").read_text(encoding="utf-8"))
    reader = (report.get("full_book_reader") or {}).get("root_path")
    state = "待你审核，明确同意后才入库" if record["status"] != "approved_by_user" else "你已同意此版本，可继续入库"
    lines = ["# " + report["book"].get("book_title", report["book"]["source_label"]) + " · 切分审核", "", state + "。", ""]
    scope = report["book"].get("source_scope", {})
    if scope.get("chapter"):
        lines += ["本次范围：" + scope["chapter"] + "。", ""]
    if reader:
        lines += [f"- [打开切分稿通读页]({quote(package.name + '/' + reader, safe='/.-_')})", ""]
    for folder in sorted(p for p in package.iterdir() if p.is_dir() and not p.name.startswith(".")):
        count = len(list(folder.rglob("*.md"))) + len(list(folder.rglob("*.canvas")))
        lines.append(f"- `{folder.name}/`：{count} 份笔记或画布")
    lines += ["", "请检查教材层级、知识与问题边界、原文和配图、习题解析及图谱。你修改切分稿后，需要重新校验并审核当前版本。", ""]
    Path(record["entry_path"]).write_text("\n".join(lines), encoding="utf-8")


def publish_package(vault, chunks, run_dir, spec):
    """Copy the complete sealed package to a visible folder; never import it."""
    from subject_profiles import artifact_subject, vault_subject
    vault, chunks, run_dir = Path(vault).resolve(), Path(chunks).resolve(), Path(run_dir).resolve()
    validate_package(chunks)
    report = json.loads((chunks / "chunking-report.json").read_text(encoding="utf-8"))
    if report["book"]["source_id"] != spec["source_id"]:
        raise ValueError("Review source identity differs from the recipe")
    artifact_subject(report["book"], expected=vault_subject(vault))
    destination = review_path(vault, spec)
    if destination != chunks and destination.is_relative_to(chunks):
        raise ValueError("Review folder cannot be inside its source package")
    source_snapshot = snapshot(chunks)
    marker = {"schema_version": "mathmap-review/v1", "run_dir": str(run_dir),
              "vault": str(vault), "package_path": str(destination), "source_id": spec["source_id"]}
    if destination.exists() and destination != chunks:
        previous = destination / MARKER
        if not previous.is_file():
            raise ValueError("Existing review folder has no ownership record; preserving it")
        old = json.loads(previous.read_text(encoding="utf-8"))
        if old.get("source_id") != spec["source_id"] or old.get("vault") != str(vault):
            raise ValueError("Existing review folder belongs to a different source")
        old_record = json.loads((Path(old["run_dir"]) / "textbook-review.json").read_text(encoding="utf-8"))
        if snapshot(destination)["sha256"] != old_record.get("snapshot_sha256"):
            raise ValueError("Review folder has manual changes; preserving them for re-review")
        if source_snapshot["sha256"] != old_record["snapshot_sha256"]:
            backup = run_dir / "backups/review-packages" / str(time.time_ns())
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(destination), str(backup))
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        temp = Path(tempfile.mkdtemp(prefix=".mathmap-review-", dir=destination.parent))
        try:
            shutil.copytree(chunks, temp, dirs_exist_ok=True, ignore=shutil.ignore_patterns(MARKER, ".DS_Store"))
            if snapshot(temp) != source_snapshot:
                raise ValueError("Review copy differs from the sealed source package")
            temp.rename(destination)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
    _write(destination / MARKER, marker)
    entry = destination.with_name(destination.name + "（切分审核）.md")
    record = {**marker, "entry_path": str(entry), "status": "awaiting_user_review",
              "snapshot_sha256": source_snapshot["sha256"], "report_sha256": _sha(destination / "chunking-report.json")}
    _write(run_dir / "textbook-review.json", record)
    _entry(record)
    return record


def approve_package(run_dir, state, step):
    """Check a current Gate 1 result before the runner records the user's decision."""
    package = Path(step["requires_approval"]["review_package"])
    marker = json.loads((package / MARKER).read_text(encoding="utf-8"))
    if marker["run_dir"] != str(Path(run_dir).resolve()) or marker["vault"] != state["target_vault"]:
        raise ValueError("Review package belongs to another run or vault")
    result = state["execution"]["results"].get("textbook-gate1", {})
    if result.get("status") != "passed":
        raise ValueError("Complete cutting and Gate 1 before requesting user approval")
    for path, sha in result.get("outputs", {}).items():
        if not Path(path).is_file() or _sha(path) != sha:
            raise ValueError("Gate 1 evidence changed; recheck the package before user approval")
    validate_package(package)
    report = package / "chunking-report.json"
    gate = next(s for s in state["execution"]["steps"] if s["id"] == "textbook-gate1")
    gate_evidence = json.loads(Path(gate["result"]).read_text(encoding="utf-8"))
    record = json.loads((Path(run_dir) / "textbook-review.json").read_text(encoding="utf-8"))
    if gate_evidence.get("passed") is not True or record["report_sha256"] != _sha(report):
        raise ValueError("The current package has not completed its reviewed Gate 1")
    if record["snapshot_sha256"] != snapshot(package)["sha256"]:
        raise ValueError("Review package changed; regenerate and recheck it before approval")
    return snapshot(package)["sha256"]


def mark_approved(run_dir):
    path = Path(run_dir) / "textbook-review.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["status"] = "approved_by_user"
    _write(path, record)
    _entry(record)


def mark_pending(run_dir):
    path = Path(run_dir) / "textbook-review.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    if record["status"] != "awaiting_user_review":
        record["status"] = "awaiting_user_review"
        _write(path, record)
        _entry(record)


def require_approved_package(package, *, vault=None, destination=None):
    """Used at write boundaries, including direct Linker/Canvas invocations."""
    package = Path(package).resolve()
    binding = package / ".mathmap-book-review.json"
    if binding.is_file():
        sys.path.insert(0, str(ROOT / "mathmap-pipeline-orchestrator/scripts"))
        from pipeline_state import load_state
        from runtime_guard import require_state
        from book_workflow import approved
        marker = json.loads(binding.read_text())
        state = load_state(Path(marker["run_dir"]))
        require_state(state, vault=vault)
        record = state.get("book_workflow", {}).get("full", {})
        if (marker["scope"] != "full" or record.get("package") != str(package)
                or not approved(state, "full") or not approved(state, "pilot")):
            raise RuntimeError("此书需要本版全书审核通过后才能入库")
    path = package / MARKER
    if not path.is_file():
        # Legacy packages outside the visible review area retain their old API.
        if any(p.name == "课本" and p.parent.name in {"高中", "初中"} for p in package.parents):
            raise RuntimeError("Visible textbook package requires an explicit user review record")
        return
    marker = json.loads(path.read_text(encoding="utf-8"))
    if marker["package_path"] != str(package):
        raise RuntimeError("Review package was moved; user approval does not cover this path")
    if vault is not None and Path(vault).resolve() != Path(marker["vault"]):
        raise RuntimeError("User approval does not cover this target vault")
    sys.path.insert(0, str(ROOT / "mathmap-pipeline-orchestrator/scripts"))
    from pipeline_runner import _fingerprint
    from pipeline_state import load_state
    from runtime_guard import require_state
    state = load_state(Path(marker["run_dir"]))
    require_state(state, vault=Path(marker["vault"]))
    step = next(s for s in state["execution"]["steps"]
                if s.get("requires_approval", {}).get("action") == ACTION)
    if destination is not None and Path(destination).resolve() != Path(step["requires_approval"]["destination"]).resolve():
        raise RuntimeError("User approval does not cover this import destination")
    approval = state["execution"]["approvals"].get(step["id"], {})
    if approval.get("fingerprint") != _fingerprint(step, state):
        raise RuntimeError("Textbook review requires the user's explicit approval of this snapshot")
