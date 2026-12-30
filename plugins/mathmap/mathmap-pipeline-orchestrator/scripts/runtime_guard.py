"""Bind a run to its source, repository identity and relevant tool versions."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
MATHMAP_PLUGINS = PLUGIN_ROOT.parent
ROOT = MATHMAP_PLUGINS.parents[1]
CONTRACT_PATH = PLUGIN_ROOT / "contracts/pipeline.json"
sys.path.insert(0, str(MATHMAP_PLUGINS))
from subject_profiles import subject_identity, subject_profile, vault_subject
STAGES = (
    "stage0_triage", "stage1_upstream_cut", "stage2_gate1_chunks",
    "stage3_linker_import", "stage4_gate2_linker", "stage5_curator_govern",
    "stage6_gate3_final", "stage7_optional_beautify", "stage8_github_publish",
)


def contract():
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def _git(vault, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", str(vault), *args],
                                   text=True, stderr=subprocess.PIPE, timeout=15).strip()


def remote_identity(url):
    """Treat SSH and HTTPS spellings of the same repository as one identity."""
    if re.match(r"^[^/@]+@[^:]+:", url):
        host, path = url.split(":", 1)
        host = host.split("@", 1)[1]
    else:
        parsed = urlsplit(url)
        host, path = parsed.hostname, parsed.path
        if not host:
            return str(Path(url).expanduser().resolve())
    return str(host).lower() + "/" + path.strip("/").removesuffix(".git").lower()


def target_identity(vault, *, local_only=False):
    vault = Path(vault).expanduser().resolve(strict=True)
    top = Path(_git(vault, "rev-parse", "--show-toplevel")).resolve()
    if top != vault:
        raise ValueError("Target must be the Git repository root")
    common = Path(_git(vault, "rev-parse", "--git-common-dir"))
    common = (vault / common).resolve() if not common.is_absolute() else common.resolve()
    st = common.stat()
    remote = None if local_only else remote_identity(_git(vault, "remote", "get-url", "origin"))
    return {"path": str(vault), "git_common_dir": str(common),
            "git_identity": [st.st_dev, st.st_ino],
            "branch": _git(vault, "symbolic-ref", "--short", "HEAD"),
            "remote": remote}


def tool_snapshot(project_root=ROOT):
    """Never traverse run archives, shadow vaults, tests or bytecode caches."""
    project_root = Path(project_root).resolve()
    dependencies = dict(contract()["agent_stage_dependencies"])
    dependencies["mathmap-pipeline-orchestrator"] = STAGES[0]
    result = {}
    for agent, first_stage in dependencies.items():
        locations = (project_root / "plugins" / MATHMAP_PLUGINS.name / agent,
                     project_root / "plugins" / "弃用" / agent,
                     project_root / "plugins" / agent, project_root / agent)
        base = next((location for location in locations if location.is_dir()), locations[0])
        candidates = {base / "AGENT.md", base / "AGENTS.md", base / "plugin.json"}
        for name in ("scripts", "rules", "prompts", "skills", "contracts"):
            folder = base / name
            if folder.is_dir():
                candidates.update(p for p in folder.rglob("*")
                                  if p.is_file() and p.suffix in {".py", ".md", ".json"}
                                  and "__pycache__" not in p.parts)
        for p in sorted(candidates):
            if not p.is_file():
                continue
            stage = first_stage
            if agent == "mathmap-pipeline-orchestrator":
                stage = {"quality_gate.py": STAGES[2], "github_worklog.py": STAGES[8],
                         "knowledge_catalog.py": STAGES[5], "pipeline_runner.py": STAGES[2],
                         "runtime_guard.py": STAGES[2], "runtime_metrics.py": STAGES[2],
                         "pipeline_state.py": STAGES[2]}.get(p.name, first_stage)
            # Run locks identify tools by agent and path within its package.
            key = (Path(agent) / p.relative_to(base)).as_posix()
            result[key] = {"sha256": file_sha(p), "stage": stage}
    for name, stage in (
        ("subject_profiles.py", STAGES[0]),
        ("physics_review.py", STAGES[1]),
        ("chemistry_review.py", STAGES[1]),
        ("subject_review.py", STAGES[1]),
        ("textbook_review.py", STAGES[1]),
        ("source_explanation_inventory.py", STAGES[1]),
    ):
        path = project_root / "plugins" / MATHMAP_PLUGINS.name / name
        if path.is_file():
            result[name] = {"sha256": file_sha(path), "stage": stage}
    shared = project_root / "plugins" / MATHMAP_PLUGINS.name / "subject-prompts"
    for path in sorted(shared.glob("*.md")):
        result["subject-prompts/" + path.name] = {"sha256": file_sha(path), "stage": STAGES[1]}
    return result


def create_lock(source, vault=None, *, expected_remote=None, project_root=ROOT, subject="math"):
    cfg = contract()
    profile = subject_profile(subject)
    local_only = profile.get("local_only", False)
    target = Path(vault or profile.get("default_target", cfg["default_target"])).expanduser().resolve()
    if vault_subject(target) != subject:
        raise ValueError("目标金库与选定学科不一致")
    if local_only and expected_remote:
        raise ValueError("本地学科库不接受远程发布目标")
    if not local_only and target != Path(cfg["default_target"]).resolve() and not expected_remote:
        raise ValueError("A non-default target requires an explicit --expected-remote")
    identity = target_identity(target, local_only=local_only)
    if not local_only and identity["remote"] != remote_identity(expected_remote or cfg["default_remote"]):
        raise ValueError("Target repository does not match the expected remote")
    source = Path(source).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("Source must be an existing file")
    return {"schema_version": "mathmap-run-lock/v1", "target": identity,
            "subject_profile": subject_identity(subject),
            "source": {"path": str(source), "sha256": file_sha(source)},
            "contract_sha256": digest(cfg), "project_root": str(Path(project_root).resolve()),
            "tools": tool_snapshot(project_root)}


def inspect_lock(lock, *, vault=None, include_tools=True):
    issues = []
    target = Path(vault or lock["target"]["path"]).expanduser().resolve()
    subject = lock.get("subject_profile", {}).get("key", "math")
    try:
        if vault_subject(target) != subject or target_identity(
            target, local_only=subject_profile(subject).get("local_only", False)
        ) != lock["target"]:
            issues.append({"code": "target_identity_changed"})
        if lock.get("subject_profile") not in (None, subject_identity(subject)):
            issues.append({"code": "subject_profile_changed"})
    except (OSError, ValueError, subprocess.SubprocessError):
        issues.append({"code": "target_unavailable"})
    source = lock["source"]
    try:
        if file_sha(source["path"]) != source["sha256"]:
            issues.append({"code": "source_changed"})
    except OSError:
        issues.append({"code": "source_unavailable"})
    changes = []
    if include_tools:
        from contract_audit import audit_documents
        policy = audit_documents(target)
        if not policy["passed"]:
            issues.append({"code": "policy_contract_drift", "paths": [r["path"] for r in policy["issues"]]})
        if digest(contract()) != lock["contract_sha256"]:
            issues.append({"code": "pipeline_contract_changed"})
        current = tool_snapshot(lock["project_root"])
        for path in sorted(current.keys() | lock["tools"].keys()):
            old, new = lock["tools"].get(path), current.get(path)
            if old != new:
                stages = [v["stage"] for v in (old, new) if v]
                changes.append({"path": path, "stage": min(stages, key=STAGES.index)})
        if changes:
            issues.append({"code": "tool_versions_changed", "count": len(changes)})
    stages = [row["stage"] for row in changes]
    if any(i["code"] in {"pipeline_contract_changed", "policy_contract_drift"} for i in issues):
        stages.append(STAGES[0])
    return {"ok": not issues, "issues": issues, "changed_tools": changes[:20],
            "first_affected_stage": min(stages, key=STAGES.index) if stages else None}


def require_lock(lock, *, vault=None):
    result = inspect_lock(lock, vault=vault)
    if not result["ok"]:
        raise RuntimeError("Run identity/version guard blocked execution: " +
                           json.dumps(result, ensure_ascii=False))
    return result


def require_state(state, *, vault=None):
    if state.get("runtime_lock"):
        if Path(state["target_vault"]).resolve() != Path(state["runtime_lock"]["target"]["path"]):
            raise RuntimeError("State target differs from its locked target")
        return require_lock(state["runtime_lock"], vault=vault)
    return {"ok": True, "legacy_unlocked": True}
