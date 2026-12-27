#!/usr/bin/env python3
"""Durable local commands and review handoffs; concise output, no shell or automatic retries."""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from pipeline_state import (CORE_STAGES, RUN_MODES, STAGES, _atomic_write_json, advance_stage, require_pre_ingest_review,
                            configure_github_publish, configure_optional_beautify, init_run, load_state)
from runtime_guard import (CONTRACT_PATH, ROOT, contract, create_lock, digest, file_sha,
                           inspect_lock, require_state, tool_snapshot)
from runtime_metrics import append_event, record_usage, summarize


@contextmanager
def run_lock(run_dir):
    path = Path(run_dir) / "runtime/runner.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("This run already has an active executor")
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def _save(run_dir, state):
    _atomic_write_json(Path(run_dir) / "state.json", state)


def _bound_state(run_dir):
    state = load_state(Path(run_dir))
    if not state.get("runtime_lock") or "execution" not in state:
        raise ValueError("Legacy run is read-only here; start a new bound run instead of silently resuming it")
    return state


def start(run_dir, source, *, vault=None, expected_remote=None, mode="full-import", project_root=ROOT,
          subject=None, book_spec=None, force_route=None, triage_decision=None):
    from intake_triage import triage_source
    route_hint = "textbook-knowledge" if book_spec is not None else force_route
    intake = None
    decision_path = Path(triage_decision).expanduser().resolve() if triage_decision else None
    if mode in {"full-import", "reimport-migration"}:
        intake = triage_source(
            Path(source),
            explicit_subject=subject,
            force_route=route_hint,
            triage_decision=decision_path,
        )
        if intake.get("prepared_book_dir"):
            source = Path(intake["source_path"])
        subject = intake["subject"]
        if subject == "unknown":
            conflicts = intake.get("subject_conflicts") or []
            cands = [c["subject"] for c in intake.get("subject_candidates") or []]
            detail = f"（冲突：{conflicts[0]['detail']}）" if conflicts else (f"（候选：{cands}）" if cands else "")
            raise ValueError(f"学科证据不足或存在冲突{detail}，请查看封面、目录或代表页，再用 --subject 或 --triage-decision 绑定该学科")
        if intake["route"] == "review-required":
            reasons = ", ".join(intake.get("review_reasons") or ["evidence_insufficient"])
            cands = [c.get("route") for c in intake.get("candidate_routes") or [] if c.get("route")]
            raise ValueError(
                f"资料体裁需要复核（原因：{reasons}；候选路由：{cands}），请检查封面、目录、代表页及答案入口后用 --triage-decision 或 --force-route 绑定"
            )
    elif subject is None:
        from subject_profiles import vault_subject
        subject = vault_subject(Path(vault)) if vault else "math"
    lock = create_lock(source, vault, expected_remote=expected_remote, project_root=project_root, subject=subject)
    if book_spec is not None and mode != "full-import":
        raise ValueError("教材配方仅用于完整入库流程")
    if book_spec is not None:
        from textbook_recipe import plan_steps
        textbook_steps = plan_steps(Path(run_dir).resolve(), lock, Path(book_spec).resolve())
    state = init_run(Path(run_dir), source=lock["source"]["path"], route="review-required",
                     target_vault=lock["target"]["path"], mode=mode, runtime_lock=lock)
    report = str(Path(run_dir).resolve() / "triage-report.json")
    steps = []
    if mode in {"full-import", "reimport-migration"}:
        from plan_processing import build_processing_plan, write_processing_plan

        pre_plan = build_processing_plan(
            Path(lock["source"]["path"]),
            explicit_subject=subject,
            force_route=route_hint,
            triage_decision=decision_path,
            intake=intake,
        )
        write_processing_plan(pre_plan, Path(run_dir).resolve())
        state["processing_plan"] = {
            "schema_version": pre_plan["schema_version"],
            "task_graph_schema": pre_plan.get("task_graph_schema"),
            "subject": pre_plan["subject"],
            "document_genre": pre_plan["document_genre"],
            "document_subtype": pre_plan.get("document_subtype"),
            "upstream_engine": pre_plan.get("upstream_engine"),
            "cardification_profile": pre_plan.get("cardification_profile"),
            "knowledge_kind": pre_plan.get("knowledge_profile", {}).get("kind"),
            "has_worked_examples": pre_plan.get("question_profile", {}).get("has_worked_examples"),
            "exercise_organization": pre_plan.get("question_profile", {}).get("exercise_organization"),
            "collaboration_mode": pre_plan["collaboration_mode"],
            "canvas_eligible": bool(pre_plan["canvas_policy"]["canvas_eligible"]),
            "task_ids": [t["id"] for t in pre_plan.get("task_graph", [])],
        }
        from book_workflow import GENRES, prepare_adapter
        from series_templates import observed_headings
        prepared = pre_plan.get("prepared_book_dir") or (book_spec and json.loads(Path(book_spec).read_text()).get("prepared_package"))
        if pre_plan.get("prepared_book_dir"):
            state["processing_plan"]["prepared_book_dir"] = prepared
        if mode == "full-import" and pre_plan["document_genre"] in GENRES and not prepared:
            state["book_workflow"] = {}
            probe = Path(source)
            headings, raw_source = [], None
            if probe.suffix.lower() in {".md", ".txt"}:
                with probe.open(encoding="utf-8-sig") as stream:
                    headings = observed_headings(stream.read(16000))
                raw_source = {k: lock["source"][k] for k in ("path", "sha256")}
            prepare_adapter(run_dir, state, probe.stem, headings, {}, raw_source=raw_source)
        steps = [
            {
                "id": "triage",
                "stage": STAGES[0],
                "argv": [
                    sys.executable,
                    str(Path(__file__).with_name("intake_triage.py")),
                    lock["source"]["path"],
                    "--subject",
                    str(subject),
                    "--out",
                    report,
                ],
                "inputs": [lock["source"]["path"]] + ([str(decision_path)] if decision_path else []),
                "outputs": [report],
                "result": report,
                "complete_stage": True,
            }
        ]
    if steps and decision_path is not None:
        steps[0]["argv"].extend(["--triage-decision", str(decision_path)])
    if steps and (book_spec is not None or force_route):
        steps[0]["argv"].extend(["--force-route", "textbook-knowledge" if book_spec else force_route])
    state["execution"] = {"steps": steps, "results": {}, "approvals": {}, "limits": {}}
    _save(run_dir, state)
    if book_spec is not None:
        return add_steps(run_dir, textbook_steps)
    return status(run_dir)


def _validate_step(step, *, canvas_eligible=None):
    if not re.fullmatch(r"[A-Za-z0-9._-]+", step.get("id", "")) or step.get("stage") not in STAGES:
        raise ValueError("Step requires a safe ID and a known stage")
    argv = step.get("argv")
    if not isinstance(argv, list) or not argv or any(not isinstance(v, str) or "\0" in v for v in argv):
        raise ValueError("Step argv must be a nonempty string array; shell commands are not accepted")
    for key in ("inputs", "outputs"):
        if not isinstance(step.get(key), list) or not step[key] or any(not isinstance(p, str) for p in step[key]):
            raise ValueError("Declare nonempty input and output file lists")
    if not set(step["inputs"]).isdisjoint(step["outputs"]):
        raise ValueError("Use immutable inputs and reports as outputs; do not cache mutable in-place files")
    if step.get("complete_stage") and step.get("result") not in step["outputs"]:
        raise ValueError("Completing a stage requires a declared JSON result artifact")
    if "depends_on" in step:
        deps = step["depends_on"]
        if not isinstance(deps, list) or any(not isinstance(d, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", d) for d in deps):
            raise ValueError("Step depends_on must be a list of safe step IDs")
        if step["id"] in deps:
            raise ValueError("Step cannot depend on itself")
    if "terminal" in step:
        if type(step["terminal"]) is not bool:
            raise ValueError("Step terminal flag must be a boolean")
        if step["terminal"] and not step.get("complete_stage"):
            raise ValueError("A terminal delivery step must also complete its stage")
    if step.get("agent") is not None or step.get("capability") is not None or step.get("canvas_allowed") is not None:
        registry = contract().get("agent_capabilities", {})
        agent = step.get("agent")
        cap = step.get("capability")
        if agent is not None:
            if agent not in registry:
                raise ValueError("Step declares an unknown agent: " + str(agent))
            if cap is not None and cap not in registry[agent].get("capabilities", []):
                raise ValueError(f"Agent {agent} does not declare capability {cap}")
        canvas_requested = bool(step.get("canvas_allowed")) or cap in {"source-canvas", "canvas-migrate-fuse"}
        if canvas_requested:
            if canvas_eligible is False or (agent is not None and not registry[agent].get("canvas_allowed", False)):
                raise ValueError("Step violates Canvas asset boundary policy")
    handoff = step.get("handoff_codes", [])
    if (not isinstance(handoff, list) or any(type(n) is not int or n == 0 for n in handoff)
            or (handoff and not step.get("review_action"))):
        raise ValueError("Review handoffs need explicit nonzero codes, an action, and may not complete a stage")
    timeout = step.get("timeout_seconds", 300)
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 10800:
        raise ValueError("Command timeout must be between 0 and 10800 seconds")
    if type(step.get("max_log_bytes", 8 * 1024 * 1024)) is not int or step.get("max_log_bytes", 1) <= 0:
        raise ValueError("Log limit must be a positive byte count")
    if step.get("requires_approval") and (not isinstance(step["requires_approval"], dict)
            or not all(step["requires_approval"].get(k) for k in ("action", "destination", "scope"))):
        raise ValueError("Approval payload must name its action, destination and content scope")
    if (step.get("stage") == STAGES[3] and any(Path(p).name == "textbook_recipe.py" for p in argv)
            and step.get("requires_approval", {}).get("action") != "import-reviewed-textbook"):
        raise ValueError("Legacy textbook step has no user-review barrier; create a new reviewed textbook run")
    if STAGES.index(step["stage"]) >= 7 and not step.get("requires_approval"):
        raise ValueError("Beautification and publishing must declare a reviewable approval payload")


def add_steps(run_dir, steps):
    with run_lock(run_dir):
        state = _bound_state(run_dir)
        require_state(state)
        execution = state["execution"]
        canvas_eligible = state.get("processing_plan", {}).get("canvas_eligible")
        known = {s["id"] for s in execution["steps"]}
        stage_by_id = {s["id"]: STAGES.index(s["stage"]) for s in execution["steps"]}
        previous_stage = STAGES.index(execution["steps"][-1]["stage"]) if execution["steps"] else -1
        for step in steps:
            if step.get("book_scope") == "pilot" and "book_workflow" in state:
                pilot_input = state["book_workflow"].get("pilot_input", {}).get("path")
                inputs = [str(Path(p).resolve()) for p in step["inputs"]]
                if pilot_input not in inputs or state["runtime_lock"]["source"]["path"] in inputs:
                    raise ValueError("首章步骤必须绑定 prepare-pilot 的截取文件")
            _validate_step(step, canvas_eligible=canvas_eligible)
            if (state.get("processing_plan", {}).get("prepared_book_dir") and step["stage"] == STAGES[1]
                    and step.get("complete_stage") and not step.get("requires_approval")):
                raise ValueError("Existing cardification package requires explicit user review")
            step["inputs"] = [str(Path(p).resolve()) for p in step["inputs"]]
            step["outputs"] = [str(Path(p).resolve()) for p in step["outputs"]]
            if step.get("result"):
                step["result"] = str(Path(step["result"]).resolve())
            _validate_step(step, canvas_eligible=canvas_eligible)
            if (any(Path(p).name == "quality_gate.py" for p in step["argv"])
                    and step["stage"] in {STAGES[4], STAGES[6]} and "--run-dir" not in step["argv"]):
                step["argv"].extend(["--run-dir", str(Path(run_dir).resolve())])
            if (any(Path(p).name == "github_worklog.py" for p in step["argv"])
                    and step["stage"] == STAGES[8] and "--run-dir" not in step["argv"]):
                step["argv"].extend(["--run-dir", str(Path(run_dir).resolve())])
            if step["id"] in known or STAGES.index(step["stage"]) < previous_stage:
                raise ValueError("Steps must have unique IDs and follow stage order")
            for dep in step.get("depends_on", []):
                if dep not in stage_by_id:
                    raise ValueError("Step depends on an unknown or later step: " + dep)
                if stage_by_id[dep] > STAGES.index(step["stage"]):
                    raise ValueError("Step cannot depend on a later stage: " + dep)
            if state["stages"][step["stage"]]["status"] == "passed":
                raise ValueError("Do not append commands to a completed stage")
            if step["stage"] in CORE_STAGES and step["stage"] not in RUN_MODES[state["mode"]]:
                raise ValueError("Stage is not applicable to the run mode")
            known.add(step["id"])
            stage_by_id[step["id"]] = STAGES.index(step["stage"])
            previous_stage = STAGES.index(step["stage"])
        execution["steps"].extend(steps)
        completed = set()
        for step in execution["steps"]:
            if step["stage"] in completed:
                raise ValueError("A stage-completion command must be last in that stage")
            if step.get("complete_stage"):
                completed.add(step["stage"])
        _save(run_dir, state)
    return status(run_dir)


def _fingerprint(step, state):
    files = {}
    for raw in step["inputs"]:
        p = Path(raw)
        if not p.is_file():
            raise ValueError("Step input is missing or is not a file: " + raw)
        files[str(p.resolve())] = file_sha(p)
    owner_tools = {p: value for p, value in state["runtime_lock"]["tools"].items()
                   if STAGES.index(value["stage"]) <= STAGES.index(step["stage"])}
    programs = {str(Path(p).resolve()): file_sha(p) for p in step["argv"][:2] if Path(p).is_file()}
    review_snapshot = None
    from textbook_review import ACTION, MARKER, snapshot
    approval = step.get("requires_approval", {})
    prepared = state.get("processing_plan", {}).get("prepared_book_dir")
    if prepared and step["stage"] == STAGES[1] and step.get("complete_stage"):
        from runtime_guard import MATHMAP_PLUGINS
        linker = str(MATHMAP_PLUGINS / "mathmap-linker-agent/scripts")
        if linker not in sys.path:
            sys.path.insert(0, linker)
        from cardification_review import package_sha256
        review_snapshot = {"content": package_sha256(prepared)}
    if approval.get("action") == ACTION:
        package = Path(approval["review_package"])
        if not package.is_dir() or not (package / MARKER).is_file():
            raise ValueError("Complete the visible textbook review package before requesting approval")
        review_snapshot = {"content": snapshot(package)["sha256"], "marker": file_sha(package / MARKER)}
    return digest({"step": step, "inputs": files, "programs": programs, "tools": owner_tools,
                   "target": state["runtime_lock"]["target"], "review_snapshot": review_snapshot})


def approve_step(run_dir, step_id, reason):
    if not reason.strip():
        raise ValueError("Record the user's explicit authorization and its scope")
    with run_lock(run_dir):
        state = _bound_state(run_dir)
        require_state(state)
        step = next(s for s in state["execution"]["steps"] if s["id"] == step_id)
        if not step.get("requires_approval"):
            raise ValueError("This step does not request approval")
        from textbook_review import ACTION, approve_package, mark_approved
        if step["requires_approval"]["action"] == ACTION:
            approve_package(run_dir, state, step)
        if step["stage"] == STAGES[3] and "book_workflow" in state:
            from book_workflow import approve_review
            full = state["book_workflow"].get("full", {})
            package = step["requires_approval"].get("review_package")
            if package and full.get("package") != str(Path(package).resolve()):
                raise ValueError("该步骤的入库目录与提交的全书版本不一致")
            approve_review(state, "full", reason)
        state["execution"]["approvals"][step_id] = {"fingerprint": _fingerprint(step, state),
                                                    "reason": reason, "payload": step["requires_approval"]}
        _save(run_dir, state)
        if step["requires_approval"]["action"] == ACTION:
            mark_approved(run_dir)
            if state.get("status") == "awaiting_book_review":
                state["status"] = "active"
                _save(run_dir, state)
        if step["stage"] == STAGES[7]:
            configure_optional_beautify(Path(run_dir), enabled=True,
                                       theme=step["requires_approval"].get("theme"))
        elif step["stage"] == STAGES[8]:
            if state["stages"][STAGES[7]]["status"] == "disabled_by_default":
                configure_optional_beautify(Path(run_dir), enabled=False)
            configure_github_publish(Path(run_dir), enabled=True)
        append_event(run_dir, {"kind": "approval", "step": step_id, "reason": reason})
    return status(run_dir)


def _execute(step, run_dir, attempt):
    logs = Path(run_dir) / "runtime/logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / f"{step['id']}-{attempt}.log"
    started = time.monotonic()
    outcome = "failed"
    env = {**os.environ, "MATHMAP_PROVIDER_USAGE_DIR": str((logs.parent / "provider-usage").resolve()),
           "MATHMAP_PROVIDER_USAGE_STAGE": step["stage"]}
    with path.open("wb") as log:
        try:
            proc = subprocess.Popen(step["argv"], cwd=step.get("cwd", str(ROOT)),
                                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=env)
        except OSError as exc:
            log.write(str(exc).encode("utf-8"))
            log.flush()
            return {"outcome": "spawn_failed", "returncode": None,
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                    "output_bytes": path.stat().st_size, "log": str(path.resolve())}
        try:
            while proc.poll() is None:
                if time.monotonic() - started >= step.get("timeout_seconds", 300):
                    outcome = "timeout"
                    break
                if path.stat().st_size > step.get("max_log_bytes", 8 * 1024 * 1024):
                    outcome = "output_limit"
                    break
                time.sleep(0.05)
            else:
                outcome = ("passed" if proc.returncode == 0 else
                           "handoff" if proc.returncode in step.get("handoff_codes", []) else "failed")
            if path.stat().st_size > step.get("max_log_bytes", 8 * 1024 * 1024):
                outcome = "output_limit"
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
    return {"outcome": outcome, "returncode": proc.returncode,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "output_bytes": path.stat().st_size, "log": str(path.resolve())}


def _next_required(state):
    for stage in RUN_MODES[state["mode"]]:
        if state["stages"][stage]["status"] not in {"passed", "not_applicable"}:
            return stage
    return None


def _check_result(step):
    outputs = {p: file_sha(p) for p in step["outputs"]}
    data = json.loads(Path(step["result"]).read_text(encoding="utf-8")) if step.get("result") else {}
    if data.get("passed") is False or data.get("errors") or data.get("conflicts"):
        raise ValueError("Command completed but its result contains blocking findings")
    if step["stage"] in {STAGES[2], STAGES[4], STAGES[6]} and data.get("passed") is not True:
        raise ValueError("A quality-gate step must produce an explicit passed=true result")
    return outputs, data


def resume(run_dir, *, retry=False):
    """Run ready steps until completion, review handoff, approval, or a failure."""
    run_dir = Path(run_dir).resolve()
    with run_lock(run_dir):
        state = _bound_state(run_dir)
        require_state(state)
        if state.get("status") == "awaiting_tier2_adaptation_approval":
            return {"status": state["status"], "next_action": "approve the prepared core adaptation"}
        execution = state["execution"]
        canvas_eligible = state.get("processing_plan", {}).get("canvas_eligible")
        from book_workflow import approved, required_review
        verified_scopes = set()
        for step in execution["steps"]:
            scope = required_review(state, step)
            if scope and scope not in verified_scopes:
                if not approved(state, scope):
                    return {"status": "awaiting_" + scope + "_review", "step": step["id"],
                            "next_action": "submit-review and request explicit user approval for this scope"}
                verified_scopes.add(scope)
            _validate_step(step, canvas_eligible=canvas_eligible)
            unmet_deps = [dep for dep in step.get("depends_on", [])
                          if execution["results"].get(dep, {}).get("status") != "passed"]
            if unmet_deps:
                return {"status": "dependency_blocked", "step": step["id"], "blocked_by": unmet_deps,
                        "next_action": "complete upstream dependencies before resuming"}
            try:
                key = _fingerprint(step, state)
            except ValueError as exc:
                return {"status": "review_required", "step": step["id"], "detail": str(exc),
                        "next_action": step.get("review_action", "prepare the declared reviewed inputs")}
            old = execution["results"].get(step["id"], {})
            live_gate = step["stage"] in {STAGES[4], STAGES[6]}
            refresh_gate = live_gate and old.get("status") == "passed"
            if old.get("status") == "passed" and not live_gate:
                if old.get("fingerprint") != key or any(not Path(p).is_file() or file_sha(p) != h
                                                         for p, h in old["outputs"].items()):
                    return {"status": "evidence_changed", "step": step["id"],
                            "next_action": "review the change and invalidate the affected stages"}
                append_event(run_dir, {"kind": "cache_hit", "step": step["id"], "stage": step["stage"]})
                if step.get("complete_stage") and state["stages"][step["stage"]]["status"] != "passed":
                    advance_stage(run_dir, step["stage"], artifact=old.get("evidence", step["result"]))
                    state = load_state(run_dir)
                    execution = state["execution"]
                continue
            if old.get("status") == "running":
                return {"status": "interrupted", "step": step["id"],
                        "next_action": "inspect partial outputs, then explicitly invalidate or recover", "log": old.get("log")}
            if old.get("status") == "failed" and not retry:
                return {"status": "failed", "step": step["id"], "next_action": "inspect the saved log; retry explicitly", "log": old.get("log")}
            required = _next_required(state)
            if step["stage"] in CORE_STAGES and step["stage"] != required and not refresh_gate:
                return {"status": "review_required", "next_stage": required}
            if step["stage"] == STAGES[3]:
                argv = step["argv"]
                audit_script = Path(__file__).resolve().parents[2] / "mathmap-linker-agent/scripts/pre_ingest_audit.py"
                precheck = (len(argv) >= 2 and Path(argv[1]).resolve() == audit_script
                            and not step.get("complete_stage"))
                if not precheck:
                    try:
                        require_pre_ingest_review(state, step)
                    except (RuntimeError, OSError, ValueError, KeyError) as exc:
                        return {"status": "awaiting_pre_ingest_review", "step": step["id"],
                                "detail": str(exc), "next_action": "核对预检方案和缺口，经用户批准后登记 approve-pre-ingest"}
                g1_sum = state["stages"].get(STAGES[2], {}).get("summary") or {}
                needs_map = (
                    state.get("route") in {"exercise-question-type", "exercise-tree", "chapter-exercise"}
                    or g1_sum.get("source_kind") == "exercise-tree"
                    or g1_sum.get("requires_mapping_review") is True
                )
                if needs_map and (state.get("pre_import_mapping_review") or {}).get("status") != "approved":
                    return {
                        "status": "awaiting_mapping_review",
                        "step": step["id"],
                        "next_action": "run match_type_knowledge.py, present type-knowledge-mapping.md to the user, and run pipeline_state.py approve-mapping after approval",
                    }
            if step.get("requires_approval") and execution["approvals"].get(step["id"], {}).get("fingerprint") != key:
                if execution.setdefault("waiting_approvals", {}).get(step["id"]) != key:
                    execution["waiting_approvals"][step["id"]] = key
                    _save(run_dir, state)
                    append_event(run_dir, {"kind": "awaiting_approval", "step": step["id"], "stage": step["stage"]})
                from textbook_review import ACTION, mark_pending
                if step["requires_approval"]["action"] == ACTION:
                    state["status"] = "awaiting_book_review"
                    _save(run_dir, state)
                    mark_pending(run_dir)
                return {"status": "awaiting_approval", "step": step["id"], "payload": step["requires_approval"]}
            usage = summarize(run_dir)
            limits = execution.get("limits", {})
            if limits.get("max_active_seconds") is not None and usage["active_seconds"] >= limits["max_active_seconds"]:
                return {"status": "budget_exhausted", "metric": "active_seconds"}
            if limits.get("max_total_tokens") is not None and step.get("uses_llm"):
                total = usage["total_measured_tokens"]
                if total is None or total >= limits["max_total_tokens"]:
                    return {"status": "budget_unmeasured" if total is None else "budget_exhausted", "metric": "tokens"}
            attempt = execution.setdefault("attempt_counts", {}).get(step["id"], 0) + 1
            failures = execution.setdefault("failure_counts", {}).get(step["id"], 0)
            if failures >= state["max_rework_rounds"]:
                return {"status": "attempt_limit", "step": step["id"]}
            record = {"status": "running", "fingerprint": key, "attempt": attempt,
                      "log": str(run_dir / "runtime/logs" / f"{step['id']}-{attempt}.log")}
            execution["attempt_counts"][step["id"]] = attempt
            execution["results"][step["id"]] = record
            output_before = {p: (file_sha(p), Path(p).stat().st_mtime_ns)
                             for p in step["outputs"] if Path(p).is_file()}
            _save(run_dir, state)
            result = _execute(step, run_dir, attempt)
            record["log"] = result["log"]
            if result["outcome"] == "handoff" and step.get("complete_stage"):
                record.update(status="review_required", next_action=step["review_action"])
                append_event(run_dir, {"kind": "command", "step": step["id"], "stage": step["stage"], "attempt": attempt, **result})
                _save(run_dir, state)
                return {"status": "review_required", "step": step["id"], "next_action": step["review_action"], "log": result["log"]}
            try:
                if result["outcome"] not in {"passed", "handoff"}:
                    raise ValueError("Command " + result["outcome"])
                require_state(state)
                outputs, data = _check_result(step)
                if step["stage"] == STAGES[0] and data.get("route"):
                    state["route"] = data["route"]
                if step.get("complete_stage") and step.get("result") in output_before:
                    p = Path(step["result"])
                    if output_before[str(p)] == (file_sha(p), p.stat().st_mtime_ns):
                        raise ValueError("Stage result was not refreshed by this command")
                record.update(status="passed", outputs=outputs)
            except (OSError, ValueError, RuntimeError) as exc:
                record.update(status="failed", error=str(exc)[:1000])
                result["outcome"] = "failed" if result["outcome"] == "passed" else result["outcome"]
            if step.get("result") and Path(step["result"]).is_file():
                raw = Path(step["result"]).read_bytes()
                evidence = run_dir / "runtime/evidence" / (digest({"content_sha256": file_sha(step["result"])}) + ".json")
                evidence.parent.mkdir(parents=True, exist_ok=True)
                if not evidence.exists():
                    evidence.write_bytes(raw)
                record["evidence"] = str(evidence)
            append_event(run_dir, {"kind": "command", "step": step["id"], "stage": step["stage"],
                                   "attempt": attempt, "evidence": record.get("evidence"), **result})
            _save(run_dir, state)
            if record["status"] != "passed":
                if live_gate:
                    _invalidate_state(state, step["stage"])
                    state["execution"]["results"][step["id"]] = record
                state["execution"].setdefault("failure_counts", {})[step["id"]] = failures + 1
                _save(run_dir, state)
                return {"status": "failed", "step": step["id"], "error": record["error"], "log": result["log"]}
            if result["outcome"] == "handoff":
                record["next_action"] = step["review_action"]
                _save(run_dir, state)
                return {"status": "review_required", "step": step["id"], "next_action": step["review_action"],
                        "log": result["log"]}
            if step.get("complete_stage"):
                try:
                    advance_stage(run_dir, step["stage"], artifact=record.get("evidence", step["result"]), summary={"step": step["id"]})
                except (OSError, ValueError, RuntimeError) as exc:
                    record.update(status="failed", error=str(exc)[:1000])
                    execution.setdefault("failure_counts", {})[step["id"]] = failures + 1
                    _save(run_dir, state)
                    return {"status": "failed", "step": step["id"], "error": record["error"], "log": result["log"]}
                state = load_state(run_dir)
                execution = state["execution"]
                if step.get("terminal"):
                    return _finish_delivery(run_dir, state, step["stage"])
        if any(s.get("terminal") for s in execution["steps"]) and state.get("pending_delivery"):
            return _finish_delivery(run_dir, state, state["pending_delivery"])
        return status(run_dir)


def _finish_delivery(run_dir, state, stage):
    from book_workflow import approved
    if "book_workflow" in state and not approved(state, "full"):
        state["pending_delivery"] = stage
        _save(run_dir, state)
        return {"status": "awaiting_full_review", "next_action": "submit the completed package for full review"}
    state.pop("pending_delivery", None)
    for later in STAGES[STAGES.index(stage) + 1:]:
        if state["stages"][later]["status"] in {"pending", "disabled_by_default", "awaiting_user_confirmation"}:
            state["stages"][later]["status"] = "not_applicable"
    state["status"] = "completed"
    _save(run_dir, state)
    return status(run_dir)


def _invalidate_state(state, first):
    if "book_workflow" in state and STAGES.index(first) <= 2:
        state["book_workflow"].pop("full", None)
    for stage in STAGES[STAGES.index(first):]:
        row = state["stages"][stage]
        if row["status"] == "passed":
            row["previous_evidence"] = {"artifact": row.get("artifact"), "summary": row.get("summary")}
            row["status"] = "pending"
    for step in state["execution"]["steps"]:
        if STAGES.index(step["stage"]) >= STAGES.index(first):
            state["execution"]["results"].pop(step["id"], None)
            state["execution"]["approvals"].pop(step["id"], None)
    state["status"] = "active"


def invalidate_task(run_dir, step_id, reason):
    """Invalidate one task and only its transitive downstream dependents, preserving unrelated cached siblings."""
    if not step_id or not reason.strip():
        raise ValueError("A target step ID and reviewed recovery reason are required")
    with run_lock(run_dir):
        state = _bound_state(run_dir)
        require_state(state)
        steps = state["execution"]["steps"]
        by_id = {s["id"]: s for s in steps}
        if step_id not in by_id:
            raise ValueError("Unknown step ID: " + step_id)
        affected = {step_id}
        affected_outputs = set(by_id[step_id]["outputs"])
        changed = True
        while changed:
            changed = False
            for step in steps:
                if step["id"] in affected:
                    continue
                dep_hit = bool(set(step.get("depends_on", [])) & affected)
                io_hit = bool(set(step["inputs"]) & affected_outputs)
                if dep_hit or io_hit:
                    affected.add(step["id"])
                    affected_outputs.update(step["outputs"])
                    changed = True
        affected_stages = {by_id[sid]["stage"] for sid in affected}
        earliest = min(affected_stages, key=STAGES.index)
        if "book_workflow" in state and STAGES.index(earliest) <= 2:
            state["book_workflow"].pop("full", None)
            if by_id[step_id].get("book_scope") == "pilot":
                state["book_workflow"].pop("pilot", None)
        for stage in STAGES[STAGES.index(earliest):]:
            row = state["stages"][stage]
            if row["status"] == "passed":
                row["previous_evidence"] = {"artifact": row.get("artifact"), "summary": row.get("summary")}
                row["status"] = "pending"
        for sid in affected:
            state["execution"]["results"].pop(sid, None)
            state["execution"]["approvals"].pop(sid, None)
        state["status"] = "active"
        _save(run_dir, state)
        append_event(run_dir, {"kind": "task_invalidation", "step": step_id,
                               "affected_steps": sorted(affected), "reason": reason})
    return status(run_dir)


def invalidate(run_dir, first, reason):
    if first not in STAGES or not reason.strip():
        raise ValueError("An affected stage and reviewed recovery reason are required")
    with run_lock(run_dir):
        state = _bound_state(run_dir)
        require_state(state)
        _invalidate_state(state, first)
        _save(run_dir, state)
        append_event(run_dir, {"kind": "invalidation", "first_affected_stage": first, "reason": reason})
    return status(run_dir)


def rebase_tools(run_dir, reason):
    if not reason.strip():
        raise ValueError("Explain the requested tool update")
    with run_lock(run_dir):
        state = _bound_state(run_dir)
        lock = state["runtime_lock"]
        identity = inspect_lock(lock, include_tools=False)
        if not identity["ok"]:
            raise RuntimeError("A tool rebase cannot change source or target identity")
        drift = inspect_lock(lock)
        first = drift["first_affected_stage"]
        if first:
            _invalidate_state(state, first)
            lock["tools"] = tool_snapshot(lock["project_root"])
            lock["contract_sha256"] = digest(contract())
            state["status"] = "active"
            _save(run_dir, state)
            append_event(run_dir, {"kind": "tool_rebase", "first_affected_stage": first, "reason": reason})
    return status(run_dir)


def status(run_dir):
    state = load_state(Path(run_dir))
    guard = inspect_lock(state["runtime_lock"]) if state.get("runtime_lock") else {"ok": False, "legacy_unlocked": True}
    execution = state.get("execution", {})
    pending = [s for s in execution.get("steps", []) if execution.get("results", {}).get(s["id"], {}).get("status") != "passed"]
    action = "prepare reviewed command steps for the next stage"
    if not guard["ok"]:
        action = "review source/target/version drift before resuming"
    elif state["status"] == "completed" and not pending:
        action = None
    elif state["status"] == "awaiting_book_review":
        action = "present the visible textbook package and wait for the user's explicit approval of this version"
    elif pending:
        record = execution["results"].get(pending[0]["id"], {})
        action = ("inspect saved log and partial outputs before retry/recovery" if record.get("status") in {"failed", "running"}
                  else "resume the next ready step: " + pending[0]["id"])
    elif execution.get("steps"):
        last = execution["results"].get(execution["steps"][-1]["id"], {})
        action = last.get("next_action", action)
    display_status = state["status"]
    if guard["ok"] and "book_workflow" in state and (pending or state.get("pending_delivery")):
        from book_workflow import approved, required_review
        scope = required_review(state, pending[0]) if pending else "full"
        if scope and not approved(state, scope):
            display_status = "awaiting_" + scope + "_review"
            action = "prepare and present the " + scope + " package for explicit user approval"
    return {"status": display_status, "target_vault": state["target_vault"], "guard": guard,
            "next_stage": _next_required(state), "next_action": action,
            "steps": {k: v["status"] for k, v in state.get("execution", {}).get("results", {}).items()},
            "metrics": summarize(run_dir)}


def set_limits(run_dir, *, max_active_seconds=None, max_total_tokens=None):
    limits = {k: v for k, v in {"max_active_seconds": max_active_seconds,
                                "max_total_tokens": max_total_tokens}.items() if v is not None}
    if any(type(v) is not int or v <= 0 for v in limits.values()):
        raise ValueError("Limits must be positive integers")
    with run_lock(run_dir):
        state = _bound_state(run_dir)
        state["execution"]["limits"] = limits
        _save(run_dir, state)
    return status(run_dir)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    begin = sub.add_parser("start")
    begin.add_argument("run_dir", type=Path)
    begin.add_argument("--source", type=Path, required=True)
    begin.add_argument("--target-vault", type=Path)
    begin.add_argument("--expected-remote")
    begin.add_argument("--subject", choices=__import__("subject_profiles").subject_keys(), default=None)
    begin.add_argument("--force-route", choices=["textbook-knowledge", "summary-knowledge", "cooperative-hybrid", "exercise-question-type", "exam-paper", "paper-monograph"])
    begin.add_argument("--triage-decision", type=Path, help="Path to verified orchestrator-triage-decision/v1 JSON")
    begin.add_argument("--book-spec", type=Path, help="Schedule the shared textbook recipe with reviewed source metadata")
    begin.add_argument("--mode", choices=sorted(RUN_MODES), default="full-import")
    for name in ("status", "resume", "add", "approve", "rebase-tools", "invalidate", "invalidate-task", "usage", "limits"):
        cmd = sub.add_parser(name)
        cmd.add_argument("run_dir", type=Path)
        if name == "resume":
            cmd.add_argument("--retry", action="store_true")
        elif name == "add":
            cmd.add_argument("--spec", type=Path, required=True)
        elif name == "approve":
            cmd.add_argument("--step", required=True)
            cmd.add_argument("--reason", required=True)
        elif name == "rebase-tools":
            cmd.add_argument("--reason", required=True)
        elif name == "invalidate":
            cmd.add_argument("--from-stage", choices=STAGES, required=True)
            cmd.add_argument("--reason", required=True)
        elif name == "invalidate-task":
            cmd.add_argument("--step", required=True)
            cmd.add_argument("--reason", required=True)
        elif name == "usage":
            cmd.add_argument("--report", type=Path)
        elif name == "limits":
            cmd.add_argument("--max-active-seconds", type=int)
            cmd.add_argument("--max-total-tokens", type=int)
    view = sub.add_parser("show-diff")
    view.add_argument("run_dir", type=Path)
    view.add_argument("--scope", choices=("adapter", "pilot", "full"), default="adapter")
    view.add_argument("--offset", type=int, default=0)
    view.add_argument("--group")
    view.add_argument("--member", type=int, default=1)
    for name in ("prepare-adapter", "prepare-pilot", "submit-review", "approve-review"):
        cmd = sub.add_parser(name)
        cmd.add_argument("run_dir", type=Path)
        if name == "prepare-pilot":
            cmd.add_argument("--first", type=int, required=True)
            cmd.add_argument("--last", type=int, required=True)
        elif name == "prepare-adapter":
            cmd.add_argument("--series", required=True)
            cmd.add_argument("--scope", choices=("pilot", "full"))
            cmd.add_argument("--observations", type=Path)
            cmd.add_argument("--raw", type=Path, help="本次范围的冻结 OCR Markdown")
            cmd.add_argument("--questions", type=Path, help="本次范围的 question-type-manifest.json")
            cmd.add_argument("--local", type=Path)
            cmd.add_argument("--group", help="对该组已有观察回放一次栏目规则增量")
            cmd.add_argument("--role", help="组内各成员应命中的目标角色")
            cmd.add_argument("--full-output", action="store_true", help="输出完整机器报告")
        else:
            cmd.add_argument("--scope", choices=("pilot", "full"), required=True)
            if name == "submit-review":
                cmd.add_argument("--package", required=True, type=Path)
            else:
                cmd.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "start":
            out = start(args.run_dir, args.source, vault=args.target_vault,
                        expected_remote=args.expected_remote, mode=args.mode, subject=args.subject,
                        book_spec=args.book_spec, force_route=args.force_route,
                        triage_decision=args.triage_decision)
        elif args.action == "show-diff":
            from diff_views import diff_view
            out = diff_view(args.run_dir, args.scope, group=args.group, member=args.member, offset=args.offset)
        elif args.action in {"prepare-adapter", "prepare-pilot", "submit-review", "approve-review"}:
            from book_workflow import prepare_adapter, prepare_pilot, submit, approve_review
            with run_lock(args.run_dir):
                state = _bound_state(args.run_dir)
                require_state(state)
                if "book_workflow" not in state:
                    raise ValueError("此任务未绑定新书流程")
                if args.action == "prepare-adapter":
                    from series_templates import inspect_source
                    from diff_views import diff_summary
                    if bool(args.group) != bool(args.role) or (args.group and (args.raw or args.observations or args.questions)):
                        raise ValueError("--group 与 --role 一起使用，并复用当前冻结观察")
                    if args.questions and not args.raw:
                        raise ValueError("--questions 需与 --raw 一起使用")
                    rows = json.loads(args.observations.read_text()) if args.observations else []
                    raw_source = None
                    if args.raw:
                        raw_source = {"path": str(args.raw.resolve()), "sha256": file_sha(args.raw)}
                        rows = inspect_source(args.raw, args.questions, rows)
                    if not rows and not args.group:
                        raise ValueError("请提供 --raw 或 --observations 的原文结构证据")
                    report = prepare_adapter(args.run_dir, state, args.series, rows,
                                             json.loads(args.local.read_text()) if args.local else {}, scope=args.scope,
                                             raw_source=raw_source, group=args.group, role=args.role)
                    out = report if args.full_output else diff_summary(report, args.run_dir / "adapter-diff.json")
                elif args.action == "prepare-pilot":
                    out = prepare_pilot(args.run_dir, state, args.first, args.last)
                elif args.action == "submit-review":
                    out = submit(args.run_dir, state, args.scope, args.package)
                else:
                    out = approve_review(state, args.scope, args.reason)
                _save(args.run_dir, state)
        elif args.action == "resume":
            out = resume(args.run_dir, retry=args.retry)
        elif args.action == "add":
            out = add_steps(args.run_dir, json.loads(args.spec.read_text(encoding="utf-8")))
        elif args.action == "approve":
            out = approve_step(args.run_dir, args.step, args.reason)
        elif args.action == "rebase-tools":
            out = rebase_tools(args.run_dir, args.reason)
        elif args.action == "invalidate":
            out = invalidate(args.run_dir, args.from_stage, args.reason)
        elif args.action == "invalidate-task":
            out = invalidate_task(args.run_dir, args.step, args.reason)
        elif args.action == "usage":
            if args.report:
                with run_lock(args.run_dir):
                    record_usage(args.run_dir, **json.loads(args.report.read_text(encoding="utf-8")))
            out = summarize(args.run_dir)
        elif args.action == "limits":
            out = set_limits(args.run_dir, max_active_seconds=args.max_active_seconds,
                             max_total_tokens=args.max_total_tokens)
        else:
            out = status(args.run_dir)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "blocked", "error": str(exc)[:1800]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("status") not in {"failed", "blocked", "evidence_changed", "interrupted"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
