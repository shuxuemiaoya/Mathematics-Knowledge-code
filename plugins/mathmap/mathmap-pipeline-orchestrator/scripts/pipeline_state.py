#!/usr/bin/env python3
"""Stateful pipeline ledger and bounded ReworkTicket manager for mathmap-pipeline-orchestrator."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STAGES = (
    "stage0_triage",
    "stage1_upstream_cut",
    "stage2_gate1_chunks",
    "stage3_linker_import",
    "stage4_gate2_linker",
    "stage5_curator_govern",
    "stage6_gate3_final",
    "stage7_optional_beautify",
    "stage8_github_publish",
)
CORE_STAGES = STAGES[:7]
RUN_MODES: dict[str, tuple[str, ...]] = {
    "full-import": CORE_STAGES,
    "reimport-migration": CORE_STAGES,
    "chapter-repair": ("stage5_curator_govern", "stage6_gate3_final"),
    "canvas-refresh": ("stage5_curator_govern", "stage6_gate3_final"),
}
MAX_REWORK_ROUNDS = 3


def default_run_dir(vault: Path, run_id: str) -> Path:
    """Return canonical per-vault run directory `<vault>/.mathmap-runs/<run_id>`."""
    return vault.expanduser().resolve() / ".mathmap-runs" / run_id


def _required_core_stages(state: dict[str, Any]) -> tuple[str, ...]:
    mode = str(state.get("mode") or "full-import")
    return RUN_MODES.get(mode, CORE_STAGES)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".orch-tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _state_path(run_dir: Path) -> Path:
    return run_dir.expanduser().resolve() / "state.json"


def init_run(
    run_dir: Path,
    *,
    source: str,
    route: str,
    target_vault: str,
    mode: str = "full-import",
    max_rework_rounds: int = MAX_REWORK_ROUNDS,
    runtime_lock: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if mode not in RUN_MODES:
        raise ValueError(f"Unknown run mode: {mode}. Expected one of {sorted(RUN_MODES)}")
    run_dir = run_dir.expanduser().resolve()
    sp = _state_path(run_dir)
    if sp.is_file():
        raise FileExistsError(f"Run state already exists: {sp}")
    active_core = set(RUN_MODES[mode])
    stages_map = {
        s: {
            "status": "pending" if s in active_core else "not_applicable",
            "artifact": None,
            "rework_rounds": 0,
        }
        for s in CORE_STAGES
    }
    # Agent 5 (mathmap-beautifier-agent) is disabled by default; only activated after Gate 3 upon user confirmation.
    stages_map["stage7_optional_beautify"] = {
        "status": "disabled_by_default",
        "enabled": False,
        "theme": None,
        "artifact": None,
        "rework_rounds": 0,
    }
    # Stage 8 asks once: record the completed work, then commit and push it with 工作记录.md.
    stages_map["stage8_github_publish"] = {
        "status": "awaiting_user_confirmation",
        "enabled": False,
        "remote": "origin",
        "branch": "main",
        "artifact": None,
        "rework_rounds": 0,
    }
    state = {
        "schema_version": "orchestrator-state/v2",
        "run_dir": str(run_dir),
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "status": "active",
        "mode": mode,
        "source": source,
        "route": route,
        "target_vault": target_vault,
        "max_rework_rounds": max_rework_rounds,
        "beautifier_enabled": False,
        "pre_import_mapping_review": {
            "status": "pending" if route in {"exercise-question-type", "exercise-tree", "chapter-exercise"} else "not_required",
            "mapping_artifact": None,
            "mapping_sha256": None,
            "approved_by_user": False,
            "approved_by": None,
            "approved_at": None,
        },
        "pre_ingest_review": {
            "status": "not_required",
            "plan_artifact": None,
            "plan_sha256": None,
            "alignment_artifact": None,
            "approved_by_user": False,
            "approved_by": None,
            "approved_at": None,
        },
        "stages": stages_map,
        "shards": {},
        "rework_tickets": [],
        "adaptation_proposals": [],
    }
    if runtime_lock is not None:
        from runtime_guard import require_lock
        require_lock(runtime_lock, vault=Path(target_vault))
        state["runtime_lock"] = runtime_lock
        from subject_profiles import subject_profile
        subject_key = runtime_lock.get("subject_profile", {}).get("key", "math")
        if subject_profile(subject_key).get("local_only", False):
            state["stages"]["stage7_optional_beautify"]["status"] = "not_applicable"
            state["stages"]["stage8_github_publish"]["status"] = "not_applicable"
    _atomic_write_json(sp, state)
    return state


def load_state(run_dir: Path) -> dict[str, Any]:
    return json.loads(_state_path(run_dir).read_text(encoding="utf-8"))


def _recompute_post_core_status(state: dict[str, Any]) -> str:
    """Compute overall pipeline status once all CORE_STAGES have passed."""
    opt = state["stages"].get("stage7_optional_beautify", {})
    opt_status = opt.get("status", "disabled_by_default")
    if opt.get("enabled") and opt_status != "passed":
        return "awaiting_optional_beautification"
    if opt_status == "disabled_by_default":
        return "completed_prompt_beautify"

    pub = state["stages"].get("stage8_github_publish", {})
    pub_status = pub.get("status", "awaiting_user_confirmation")
    if pub_status == "awaiting_user_confirmation":
        return "completed_prompt_github"
    if pub.get("enabled") and pub_status != "passed":
        return "awaiting_github_publish"
    return "completed"


def require_pre_ingest_review(state, step=None):
    """Check the same approved artifacts before spawning Linker and when advancing."""
    from runtime_guard import file_sha, MATHMAP_PLUGINS
    from subject_profiles import content_directory

    gate = state["stages"][STAGES[2]]
    evidence = gate.get("summary") or {}
    review = state.get("pre_ingest_review") or {}
    prepared = state.get("processing_plan", {}).get("prepared_book_dir")
    import_command = step and any(Path(arg).name == "import_cardification.py" for arg in step["argv"])
    if (not prepared and not import_command and evidence.get("source_kind") != "book-cardification-v2"
            and review.get("status", "not_required") == "not_required"):
        return
    if (gate.get("status") != "passed" or review.get("status") != "approved"
            or review.get("approved_by_user") is not True):
        raise RuntimeError("Stage 2.5 pre-ingest plan and gap review require user approval")
    for name in ("plan", "alignment"):
        path = review.get(name + "_artifact")
        if name == "alignment" and not path and not review.get("alignment_sha256"):
            continue
        if not path or not Path(path).is_file() or file_sha(path) != review.get(name + "_sha256"):
            raise RuntimeError(f"Stage 2.5 {name} drifted since approval")
    plan = json.loads(Path(review["plan_artifact"]).read_text(encoding="utf-8"))
    signature = plan.pop("plan_sha256", None)
    if (plan.get("schema_version") != "kg-pre-ingest-plan/v1" or
            signature != hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True).encode()).hexdigest()):
        raise RuntimeError("Invalid Stage 2.5 plan fingerprint")
    vault = Path(state["target_vault"]).resolve()
    book = Path(plan["book_dir"]).resolve()
    if (plan["vault"] != str(vault) or plan["output_dir"] != content_directory(vault)
            or evidence.get("book_dir") != str(book) or (prepared and prepared != str(book))):
        raise RuntimeError("Stage 2.5 source or target mismatch")
    if plan.get("blocked_deferred_references"):
        raise RuntimeError("Stage 2.5 live cards still reference held-out summaries")
    if plan.get("virtual_reachability", {}).get("passed") is not True:
        raise RuntimeError("Stage 2.5 virtual reachability failed")
    linker = MATHMAP_PLUGINS / "mathmap-linker-agent/scripts"
    if str(linker) not in sys.path:
        sys.path.insert(0, str(linker))
    from cardification_review import package_sha256
    if (not plan.get("package_sha256") or plan["package_sha256"] != evidence.get("package_sha256")
            or plan["package_sha256"] != package_sha256(book)):
        raise RuntimeError("Stage 2.5 package changed since Gate 1")
    if plan.get("alignment_sha256") != review.get("alignment_sha256"):
        raise RuntimeError("Recompute Stage 2.5 plan with the reviewed alignment")
    if plan.get("knowledge_role") == "summary" or evidence.get("knowledge_role") == "summary":
        if not review.get("alignment_sha256") or any(
            not row.get("reviewed") or row.get("decision") not in
            {"MATCHED", "ATTACH_PARENT_K", "CREATE_STUB_K", "DEFER_HOLD_OUT"}
            for row in plan["knowledge_alignments"]
        ):
            raise RuntimeError("Stage 2.5 summary alignment incomplete")
        alignment = json.loads(Path(review["alignment_artifact"]).read_text(encoding="utf-8"))
        if alignment.get("status") != "approved":
            raise RuntimeError("Stage 2.5 alignment pending review")
    if step:
        argv = step["argv"]
        if (len(argv) < 4 or not Path(argv[1]).is_absolute()
                or Path(argv[1]).resolve() != linker / "import_cardification.py"):
            raise RuntimeError("Stage 3 requires the reviewed cardification importer")
        from import_cardification import cli_parser
        try:
            args = cli_parser().parse_args(argv[2:])
        except SystemExit as exc:
            raise RuntimeError("Invalid Stage 3 importer arguments") from exc
        cwd = Path(step.get("cwd") or Path.cwd())
        if ((cwd / args.vault).resolve() != vault or (cwd / args.book_dir).resolve() != book
                or content_directory(vault, args.output) != plan["output_dir"]
                or (str((cwd / args.alignment_review).resolve()) if args.alignment_review else None)
                != review.get("alignment_artifact")):
            raise RuntimeError("Stage 3 arguments differ from approved Stage 2.5 inputs")


def advance_stage(
    run_dir: Path,
    stage: str,
    *,
    artifact: str | None = None,
    summary: dict[str, Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    state = load_state(run_dir)
    from runtime_guard import require_state
    require_state(state)  # --force never bypasses source/repository/version identity.
    if "book_workflow" in state and stage in {STAGES[1], STAGES[3]}:
        from book_workflow import approved
        scope = "pilot" if stage == STAGES[1] else "full"
        if not approved(state, scope):
            raise RuntimeError(f"缺少本版 {scope} 的用户审核")
    if stage == "stage3_linker_import":
        require_pre_ingest_review(state)
        from textbook_review import ACTION, require_approved_package
        for step in state.get("execution", {}).get("steps", []):
            approval = step.get("requires_approval", {})
            if approval.get("action") == ACTION:
                require_approved_package(Path(approval["review_package"]))
    if state.get("runtime_lock") and stage in {"stage4_gate2_linker", "stage6_gate3_final"}:
        from runtime_guard import digest
        evidence = json.loads(Path(artifact).read_text(encoding="utf-8")) if artifact else {}
        if (evidence.get("passed") is not True
                or evidence.get("target_identity") != state["runtime_lock"]["target"]
                or evidence.get("run_lock_sha256") != digest(state["runtime_lock"])):
            raise RuntimeError("Gate evidence does not match this run's source, target and tool versions")
    req_core = _required_core_stages(state)
    if not force:
        if state.get("status") == "awaiting_tier2_adaptation_approval":
            raise RuntimeError(
                "Cannot advance stage while status is 'awaiting_tier2_adaptation_approval'; "
                "approve the pending Tier 2 adaptation proposal first."
            )
        if stage in CORE_STAGES:
            if stage not in req_core:
                raise RuntimeError(f"Stage '{stage}' is not applicable in run mode '{state.get('mode', 'full-import')}'")
            idx = req_core.index(stage)
            unmet = [s for s in req_core[:idx] if state["stages"][s]["status"] != "passed"]
            if unmet:
                raise RuntimeError(
                    f"Cannot advance '{stage}' before prerequisite core stages pass: {', '.join(unmet)}"
                )
            if stage == "stage1_upstream_cut":
                shards = state.get("shards") or {}
                incomplete_shards = [sid for sid, rec in shards.items() if rec.get("status") != "passed"]
                if incomplete_shards:
                    raise RuntimeError(
                        f"Cannot advance 'stage1_upstream_cut' while shards are incomplete: {', '.join(incomplete_shards)}"
                    )
            if stage == "stage3_linker_import":
                g1_summary = state["stages"].get("stage2_gate1_chunks", {}).get("summary") or {}
                requires_mapping = (
                    state.get("route") in {"exercise-question-type", "exercise-tree", "chapter-exercise"}
                    or g1_summary.get("source_kind") == "exercise-tree"
                    or g1_summary.get("requires_mapping_review") is True
                )
                if requires_mapping:
                    mrev = state.get("pre_import_mapping_review") or {}
                    mart = Path(str(mrev.get("mapping_artifact") or ""))
                    if mrev.get("status") != "approved" or not mrev.get("approved_by_user") or not mart.is_file():
                        raise RuntimeError(
                            "Cannot advance 'stage3_linker_import' before pre-import 题型清单 vs Mathmap/知识点清单 mapping is approved by the user."
                        )
                    actual_sha = hashlib.sha256(mart.read_bytes()).hexdigest()
                    if actual_sha != mrev.get("mapping_sha256"):
                        raise RuntimeError("Pre-import mapping artifact drifted since user approval; re-review required.")
                    mdata = json.loads(mart.read_text(encoding="utf-8-sig"))
                    if mdata.get("user_approved") is not True or mdata.get("reviewer_confirmed") is not True:
                        raise RuntimeError("Pre-import mapping JSON lacks explicit user_approved=true and reviewer_confirmed=true.")
        elif stage == "stage7_optional_beautify":
            unmet = [s for s in req_core if state["stages"][s]["status"] != "passed"]
            if unmet:
                raise RuntimeError(f"Cannot advance Stage 7 before core stages pass: {', '.join(unmet)}")
        elif stage == "stage8_github_publish":
            unmet = [s for s in req_core if state["stages"][s]["status"] != "passed"]
            if unmet:
                raise RuntimeError(f"Cannot advance Stage 8 before core stages pass: {', '.join(unmet)}")

    if stage == STAGES[2]:
        if artifact and Path(artifact).suffix == ".json" and Path(artifact).is_file():
            data = json.loads(Path(artifact).read_text(encoding="utf-8"))
            if data.get("source_kind") == "book-cardification-v2":
                if data.get("passed") is not True:
                    raise RuntimeError("Cardification Gate 1 failed")
                summary = {**(summary or {}), **{k: data.get(k) for k in
                           ("source_kind", "book_dir", "knowledge_role", "package_sha256")}}
        if (summary or {}).get("source_kind") == "book-cardification-v2":
            state["pre_ingest_review"] = {"status": "pending", "approved_by_user": False}
    now = _now_iso()
    state["stages"][stage]["status"] = "passed"
    state["stages"][stage]["artifact"] = artifact
    state["stages"][stage]["completed_at"] = now
    if summary is not None:
        state["stages"][stage]["summary"] = summary

    # Auto-resolve any open rework tickets targeting this stage now that it passed
    for ticket in state.get("rework_tickets", []):
        if ticket.get("stage") == stage and ticket.get("status") == "open":
            ticket["status"] = "resolved"
            ticket["resolved_at"] = now
            t_path = run_dir.expanduser().resolve() / f"{ticket['ticket_id']}.json"
            if t_path.is_file():
                _atomic_write_json(t_path, ticket)

    if all(state["stages"][s]["status"] == "passed" for s in req_core):
        state["status"] = _recompute_post_core_status(state)
    elif state.get("status") == "rework_in_progress":
        still_open = any(t.get("status") == "open" for t in state.get("rework_tickets", []))
        if not still_open:
            state["status"] = "active"
    state["updated_at"] = now
    _atomic_write_json(_state_path(run_dir), state)
    return state


def approve_pre_ingest_review(
    run_dir: Path,
    *,
    plan_artifact: Path,
    alignment_artifact: Path | None = None,
    approver: str = "user",
) -> dict[str, Any]:
    """Record user approval of the Stage 2.5 pre-ingest comparison, dedup, and gap review plan."""
    if not approver.strip():
        raise ValueError("approver must be non-empty")
    state = load_state(run_dir)
    from runtime_guard import require_state
    require_state(state)
    pp = Path(plan_artifact).expanduser().resolve()
    if not pp.is_file():
        raise FileNotFoundError(f"Pre-ingest plan artifact not found: {pp}")
    p_sha = hashlib.sha256(pp.read_bytes()).hexdigest()
    now = _now_iso()
    state["pre_ingest_review"] = {
        "status": "approved",
        "plan_artifact": str(pp),
        "plan_sha256": p_sha,
        "alignment_sha256": hashlib.sha256(Path(alignment_artifact).expanduser().read_bytes()).hexdigest() if alignment_artifact else None,
        "alignment_artifact": str(Path(alignment_artifact).expanduser().resolve()) if alignment_artifact else None,
        "approved_by_user": True,
        "approved_by": approver,
        "approved_at": now,
    }
    require_pre_ingest_review(state)
    state["updated_at"] = now
    _atomic_write_json(_state_path(run_dir), state)
    return state


def approve_mapping_review(
    run_dir: Path,
    *,
    mapping_artifact: Path,
    approver: str = "user",
) -> dict[str, Any]:
    """Record user approval of the pre-import 题型清单 vs 知识点清单 matching artifact."""
    if not approver.strip():
        raise ValueError("approver must be non-empty")
    state = load_state(run_dir)
    from runtime_guard import require_state
    require_state(state)
    mp = Path(mapping_artifact).expanduser().resolve()
    if not mp.is_file():
        raise FileNotFoundError(f"Mapping artifact not found: {mp}")
    mdata = json.loads(mp.read_text(encoding="utf-8-sig"))
    if mdata.get("schema_version") != "pre-import-type-knowledge-mapping/v1":
        raise ValueError("Invalid mapping schema_version; expected pre-import-type-knowledge-mapping/v1")
    now = _now_iso()
    mdata["status"] = "approved"
    mdata["user_approved"] = True
    mdata["reviewer_confirmed"] = True
    mdata["approved_by"] = approver
    mdata["approved_at"] = now
    _atomic_write_json(mp, mdata)
    import hashlib
    m_sha = hashlib.sha256(mp.read_bytes()).hexdigest()
    state["pre_import_mapping_review"] = {
        "status": "approved",
        "mapping_artifact": str(mp),
        "mapping_sha256": m_sha,
        "approved_by_user": True,
        "approved_by": approver,
        "approved_at": now,
    }
    state["updated_at"] = now
    _atomic_write_json(_state_path(run_dir), state)
    return state


def configure_optional_beautify(
    run_dir: Path,
    *,
    enabled: bool,
    theme: str | None = None,
) -> dict[str, Any]:
    """Record user's explicit post-Gate-3 decision for Agent 5 (mathmap-beautifier-agent)."""
    state = load_state(run_dir)
    from runtime_guard import require_state
    require_state(state)
    state["beautifier_enabled"] = bool(enabled)
    opt = state["stages"].setdefault(
        "stage7_optional_beautify",
        {"status": "disabled_by_default", "enabled": False, "theme": None, "artifact": None, "rework_rounds": 0},
    )
    opt["enabled"] = bool(enabled)
    opt["decided_at"] = _now_iso()
    if enabled:
        opt["theme"] = theme or "minimal-callout"
        opt["status"] = "pending"
        state["status"] = "awaiting_optional_beautification"
    else:
        opt["status"] = "skipped_by_user"
        if all(state["stages"][s]["status"] == "passed" for s in _required_core_stages(state)):
            state["status"] = _recompute_post_core_status(state)
    state["updated_at"] = _now_iso()
    _atomic_write_json(_state_path(run_dir), state)
    return state


def configure_github_publish(
    run_dir: Path,
    *,
    enabled: bool,
    remote: str = "origin",
    branch: str = "main",
    artifact: str | None = None,
) -> dict[str, Any]:
    """Record user's post-Gate-3 decision for Stage 8 automatic GitHub publish & worklog sync."""
    state = load_state(run_dir)
    from runtime_guard import digest, require_state
    require_state(state)
    if enabled and state.get("runtime_lock"):
        from subject_profiles import subject_profile
        subject_key = state["runtime_lock"].get("subject_profile", {}).get("key", "math")
        profile = subject_profile(subject_key)
        if profile.get("local_only", False):
            raise RuntimeError(f"{profile['display_name']}库首版流程只支持本地交付")
        if any(state["stages"][s]["status"] != "passed" for s in _required_core_stages(state)):
            raise RuntimeError("Publish requires all core stages to pass")
        if artifact:
            report = json.loads(Path(artifact).read_text(encoding="utf-8"))
            if (report.get("push_succeeded") is not True
                    or not report.get("published_sha")
                    or report.get("target_identity") != state["runtime_lock"]["target"]
                    or report.get("run_lock_sha256") != digest(state["runtime_lock"])):
                raise RuntimeError("Publication receipt does not match the locked run")
    pub = state["stages"].setdefault(
        "stage8_github_publish",
        {"status": "awaiting_user_confirmation", "enabled": False, "remote": remote, "branch": branch, "artifact": None, "rework_rounds": 0},
    )
    pub["enabled"] = bool(enabled)
    pub["remote"] = remote
    pub["branch"] = branch
    pub["decided_at"] = _now_iso()
    if artifact is not None:
        pub["artifact"] = artifact
    if enabled:
        pub["status"] = "passed" if artifact else "pending"
        state["status"] = "completed" if pub["status"] == "passed" else "awaiting_github_publish"
    else:
        pub["status"] = "skipped_by_user"
        if all(state["stages"][s]["status"] == "passed" for s in _required_core_stages(state)):
            state["status"] = _recompute_post_core_status(state)
    state["updated_at"] = _now_iso()
    _atomic_write_json(_state_path(run_dir), state)
    return state


def register_adaptation_proposal(
    run_dir: Path,
    proposal_rel_path: str,
    *,
    tier: str,
) -> dict[str, Any] | None:
    """Sync a newly created adaptation proposal into state.json when state exists."""
    sp = _state_path(run_dir)
    if not sp.is_file():
        return None
    state = load_state(run_dir)
    proposals = state.setdefault("adaptation_proposals", [])
    if proposal_rel_path not in proposals:
        proposals.append(proposal_rel_path)
    if tier == "tier-2-core-code":
        state["status"] = "awaiting_tier2_adaptation_approval"
    state["updated_at"] = _now_iso()
    _atomic_write_json(sp, state)
    return state


def record_proposal_approval(
    run_dir: Path,
    proposal_id: str,
    *,
    approver: str = "user",
) -> dict[str, Any] | None:
    """Sync Tier 2 proposal approval into state.json and release block when no pending Tier 2 proposals remain."""
    sp = _state_path(run_dir)
    if not sp.is_file():
        return None
    state = load_state(run_dir)
    prop_dir = run_dir.expanduser().resolve() / "adaptations"
    still_pending = False
    if prop_dir.is_dir():
        for pf in sorted(prop_dir.glob("proposal-*.json")):
            try:
                pdata = json.loads(pf.read_text(encoding="utf-8"))
                if pdata.get("approval_status") == "pending_user_confirmation":
                    still_pending = True
                    break
            except Exception:
                continue
    state["last_approved_proposal"] = {
        "proposal_id": proposal_id,
        "approved_by": approver,
        "approved_at": _now_iso(),
    }
    if not still_pending and state.get("status") == "awaiting_tier2_adaptation_approval":
        has_open_rework = any(t.get("status") == "open" for t in state.get("rework_tickets", []))
        state["status"] = "rework_in_progress" if has_open_rework else "active"
    state["updated_at"] = _now_iso()
    _atomic_write_json(sp, state)
    return state


def reject_stage(
    run_dir: Path,
    stage: str,
    *,
    target_agent: str,
    reason: str,
    failed_scope: str,
    acceptance_criteria: list[str],
    root_cause_type: str = "execution-error",
) -> dict[str, Any]:
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    if root_cause_type not in {"execution-error", "per-book-config-gap", "subagent-core-gap"}:
        raise ValueError(f"Invalid root_cause_type: {root_cause_type}")

    state = load_state(run_dir)
    rec = state["stages"][stage]
    rec["rework_rounds"] = int(rec.get("rework_rounds", 0)) + 1
    round_num = rec["rework_rounds"]
    escalated = round_num > int(state.get("max_rework_rounds", MAX_REWORK_ROUNDS))
    rec["status"] = "escalated_to_user" if escalated else "rework_required"

    ticket_id = f"rework-{len(state['rework_tickets']) + 1:03d}"
    ticket = {
        "ticket_id": ticket_id,
        "created_at": _now_iso(),
        "stage": stage,
        "target_agent": target_agent,
        "root_cause_type": root_cause_type,
        "autonomy_tier": "tier-2-core-code" if root_cause_type == "subagent-core-gap" else "tier-1-auto-rework",
        "failed_scope": failed_scope,
        "reason": reason,
        "acceptance_criteria": acceptance_criteria,
        "round": round_num,
        "escalated": escalated,
        "status": "escalated" if escalated else "open",
    }
    state["rework_tickets"].append(ticket)
    if escalated:
        state["status"] = "escalated_to_user"
    elif root_cause_type == "subagent-core-gap":
        state["status"] = "awaiting_tier2_adaptation_approval"
    else:
        state["status"] = "rework_in_progress"
    state["updated_at"] = _now_iso()

    _atomic_write_json(run_dir.expanduser().resolve() / f"{ticket_id}.json", ticket)
    _atomic_write_json(_state_path(run_dir), state)
    return ticket


def register_shards(run_dir: Path, shards: list[dict[str, Any]]) -> dict[str, Any]:
    """Register chapter/section shards for parallel Stage 1 upstream chunking."""
    state = load_state(run_dir)
    shard_map = state.setdefault("shards", {})
    now = _now_iso()
    for item in shards:
        sid = str(item.get("shard_id") or "").strip()
        if not sid:
            raise ValueError("Each shard entry must specify a non-empty 'shard_id'")
        shard_map[sid] = {
            "shard_id": sid,
            "label": str(item.get("label") or sid),
            "line_range": item.get("line_range"),
            "status": "pending",
            "artifact": None,
            "rework_rounds": 0,
            "error": None,
            "created_at": now,
            "updated_at": now,
        }
    state["updated_at"] = now
    _atomic_write_json(_state_path(run_dir), state)
    return shard_summary(run_dir)


def update_shard(
    run_dir: Path,
    shard_id: str,
    *,
    status: str,
    artifact: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Update status of a single shard without resetting sibling shards."""
    if status not in {"pending", "in_progress", "passed", "failed"}:
        raise ValueError(f"Invalid shard status: {status}")
    state = load_state(run_dir)
    shards = state.setdefault("shards", {})
    if shard_id not in shards:
        raise KeyError(f"Unknown shard_id: {shard_id}")
    rec = shards[shard_id]
    now = _now_iso()
    rec["status"] = status
    if artifact is not None:
        rec["artifact"] = artifact
    rec["error"] = error if status == "failed" else None
    if status == "failed":
        rec["rework_rounds"] = int(rec.get("rework_rounds", 0)) + 1
    elif status == "passed":
        rec["completed_at"] = now
    rec["updated_at"] = now
    state["updated_at"] = now
    _atomic_write_json(_state_path(run_dir), state)
    return rec


def shard_summary(run_dir: Path) -> dict[str, Any]:
    """Return aggregated status of registered shards."""
    state = load_state(run_dir)
    shards = state.get("shards") or {}
    counts: dict[str, int] = {"pending": 0, "in_progress": 0, "passed": 0, "failed": 0}
    for rec in shards.values():
        st = rec.get("status", "pending")
        counts[st] = counts.get(st, 0) + 1
    return {
        "total_shards": len(shards),
        "all_passed": bool(shards) and counts.get("passed", 0) == len(shards),
        "counts": counts,
        "shards": shards,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("run_dir", type=Path)
    p_init.add_argument("--source", required=True)
    p_init.add_argument("--route", required=True)
    p_init.add_argument("--target-vault", required=True)
    p_init.add_argument("--expected-remote", help="Required for a non-default vault")
    p_init.add_argument("--mode", default="full-import", choices=sorted(RUN_MODES.keys()))

    p_st = sub.add_parser("status")
    p_st.add_argument("run_dir", type=Path)

    p_adv = sub.add_parser("advance")
    p_adv.add_argument("run_dir", type=Path)
    p_adv.add_argument("--stage", required=True, choices=STAGES)
    p_adv.add_argument("--artifact")
    p_adv.add_argument("--force", action="store_true", help="Bypass prerequisite order and Tier-2 lock checks")

    p_rej = sub.add_parser("reject")
    p_rej.add_argument("run_dir", type=Path)
    p_rej.add_argument("--stage", required=True, choices=STAGES)
    p_rej.add_argument("--agent", required=True)
    p_rej.add_argument("--reason", required=True)
    p_rej.add_argument("--scope", required=True)
    p_rej.add_argument("--criteria", action="append", required=True)
    p_rej.add_argument("--root-cause-type", default="execution-error")

    p_b = sub.add_parser("beautify")
    p_b.add_argument("run_dir", type=Path)
    p_b.add_argument("--enable", action="store_true", help="User approved enabling optional Agent 5 beautification")
    p_b.add_argument("--skip", action="store_true", help="User declined optional Agent 5 beautification")
    p_b.add_argument("--theme", default="minimal-callout", choices=["minimal-callout", "minimal-clean", "rich-callout"])

    p_g = sub.add_parser("github")
    p_g.add_argument("run_dir", type=Path)
    p_g.add_argument("--enable", action="store_true", help="User approved automatic GitHub push and worklog sync")
    p_g.add_argument("--skip", action="store_true", help="User declined GitHub upload for this run")
    p_g.add_argument("--remote", default="origin")
    p_g.add_argument("--branch", default="main")
    p_g.add_argument("--artifact")

    p_sh_init = sub.add_parser("init-shards")
    p_sh_init.add_argument("run_dir", type=Path)
    p_sh_init.add_argument("--spec", type=Path, help="JSON file containing a list of shard objects")
    p_sh_init.add_argument("--shard", action="append", default=[], help="Inline shard spec as '<shard_id>[:<label>]'")

    p_sh_upd = sub.add_parser("shard-update")
    p_sh_upd.add_argument("run_dir", type=Path)
    p_sh_upd.add_argument("shard_id")
    p_sh_upd.add_argument("--status", required=True, choices=["pending", "in_progress", "passed", "failed"])
    p_sh_upd.add_argument("--artifact")
    p_sh_upd.add_argument("--error")

    p_sh_st = sub.add_parser("shard-status")
    p_sh_st.add_argument("run_dir", type=Path)

    p_map = sub.add_parser("approve-mapping")
    p_map.add_argument("run_dir", type=Path)
    p_map.add_argument("--mapping", type=Path, required=True)
    p_map.add_argument("--approver", default="user")

    p_pre = sub.add_parser("approve-pre-ingest")
    p_pre.add_argument("run_dir", type=Path)
    p_pre.add_argument("--plan", type=Path, required=True)
    p_pre.add_argument("--alignment", type=Path)
    p_pre.add_argument("--approver", default="user")

    args = parser.parse_args(argv)
    if args.cmd == "init":
        from runtime_guard import create_lock
        lock = create_lock(args.source, args.target_vault, expected_remote=args.expected_remote)
        out = init_run(
            args.run_dir,
            source=args.source,
            route=args.route,
            target_vault=args.target_vault,
            mode=args.mode,
            runtime_lock=lock,
        )
    elif args.cmd == "status":
        out = load_state(args.run_dir)
    elif args.cmd == "advance":
        out = advance_stage(args.run_dir, args.stage, artifact=args.artifact, force=args.force)
    elif args.cmd == "beautify":
        if args.enable == args.skip:
            parser.error("Specify exactly one of --enable or --skip")
        out = configure_optional_beautify(args.run_dir, enabled=args.enable, theme=args.theme)
    elif args.cmd == "github":
        if args.enable == args.skip:
            parser.error("Specify exactly one of --enable or --skip")
        out = configure_github_publish(
            args.run_dir,
            enabled=args.enable,
            remote=args.remote,
            branch=args.branch,
            artifact=args.artifact,
        )
    elif args.cmd == "init-shards":
        shard_items: list[dict[str, Any]] = []
        if args.spec:
            loaded = json.loads(args.spec.read_text(encoding="utf-8-sig"))
            shard_items.extend(loaded if isinstance(loaded, list) else loaded.get("shards", []))
        for raw in args.shard:
            if ":" in raw:
                sid, lbl = raw.split(":", 1)
            else:
                sid, lbl = raw, raw
            shard_items.append({"shard_id": sid.strip(), "label": lbl.strip()})
        out = register_shards(args.run_dir, shard_items)
    elif args.cmd == "shard-update":
        out = update_shard(args.run_dir, args.shard_id, status=args.status, artifact=args.artifact, error=args.error)
    elif args.cmd == "shard-status":
        out = shard_summary(args.run_dir)
    elif args.cmd == "approve-mapping":
        out = approve_mapping_review(args.run_dir, mapping_artifact=args.mapping, approver=args.approver)
    elif args.cmd == "approve-pre-ingest":
        out = approve_pre_ingest_review(
            args.run_dir,
            plan_artifact=args.plan,
            alignment_artifact=args.alignment,
            approver=args.approver,
        )
    else:
        out = reject_stage(
            args.run_dir,
            args.stage,
            target_agent=args.agent,
            reason=args.reason,
            failed_scope=args.scope,
            acceptance_criteria=args.criteria,
            root_cause_type=args.root_cause_type,
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
