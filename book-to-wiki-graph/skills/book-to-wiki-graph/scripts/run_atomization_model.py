#!/usr/bin/env python3
"""Optionally execute atomization packets with Responses API Structured Outputs."""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from semantic_atomization import ROLE_INSTRUCTIONS, SOURCE_ROLES, TEACHING_ROLE_POLICY, atomic_json, seal_artifact, verify_artifact
from validate_book_graph import artifact_digest, load_json


RESPONSES_URL = "https://api.openai.com/v1/responses"


class ModelRunnerError(RuntimeError):
    pass


INDEPENDENCE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        **{name: {"type": "string", "enum": ["closed", "not-needed", "missing"]} for name in ("subject", "conditions_notation", "figures_references", "reasoning_conclusion")},
        "can_study_independently": {"type": "boolean"},
        "rationale": {"type": "string"},
        "evidence_ranges": {"type": "array", "minItems": 1, "items": {"type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 2, "maxItems": 2}},
    },
    "required": ["subject", "conditions_notation", "figures_references", "reasoning_conclusion", "can_study_independently", "rationale", "evidence_ranges"],
}


ATOM_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "atom_id": {"type": "string"}, "owner_key": {"type": "string"},
        "source_range": {"type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 2, "maxItems": 2},
        "category": {"type": "string", "enum": ["knowledge", "worked-example", "exercise", "scenario"]},
        "title": {"type": "string"}, "boundary_reason": {"type": "string"},
        "cohesion_reason": {"type": "string"}, "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "standalone_kind": {"type": ["string", "null"], "enum": ["formal-definition", "theorem", "law", "method", "property", None]},
        "standalone_reason": {"type": ["string", "null"]},
        "learning_objective": {"type": ["string", "null"]},
        "independence_review": {"anyOf": [INDEPENDENCE_SCHEMA, {"type": "null"}]},
        "scenario_role": {"type": ["string", "null"], "enum": ["book-introduction", "chapter-introduction", "section-introduction", "knowledge-motivation", "reflection-question", None]},
    },
    "required": ["atom_id", "owner_key", "source_range", "category", "title", "boundary_reason", "cohesion_reason", "confidence", "standalone_kind", "standalone_reason", "scenario_role", "learning_objective", "independence_review"],
}


SIGNATURE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "atom_id": {"type": "string"}, "teaches": {"type": "array", "items": {"type": "string"}},
        "assumes": {"type": "array", "items": {"type": "string"}}, "outputs": {"type": "array", "items": {"type": "string"}},
        "global_relation_needed": {"type": "boolean"}, "independent_reason": {"type": "string"},
    },
    "required": ["atom_id", "teaches", "assumes", "outputs", "global_relation_needed", "independent_reason"],
}
EVIDENCE_SCHEMA = {"type": "object", "additionalProperties": False, "properties": {"atom_id": {"type": "string"}, "source_range": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2}}, "required": ["atom_id", "source_range"]}
LOCAL_RELATION_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "from_atom_id": {"type": "string"}, "to_atom_id": {"type": "string"},
        "type": {"type": "string", "enum": ["prerequisite", "develops", "derives", "motivates", "contrasts", "analogous", "synthesizes", "illustrates", "applies"]},
        "tier": {"type": "string", "enum": ["backbone", "supporting"]}, "evidence_kind": {"type": "string", "enum": ["explicit", "pedagogical-inference"]},
        "evidence": {"type": "array", "items": EVIDENCE_SCHEMA}, "rationale": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1}, "recall_source": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["from_atom_id", "to_atom_id", "type", "tier", "evidence_kind", "evidence", "rationale", "confidence", "recall_source"],
}
DERIVED_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "candidate_id": {"type": "string"}, "from_atom_id": {"type": "string"}, "category": {"type": "string", "enum": ["concept", "formula"]},
        "title": {"type": "string"}, "source_range": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2},
        "selection_reason": {"type": "string"}, "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "expression": {"type": "string"}, "variables": {"type": "array", "items": {"type": "string"}},
        "conditions": {"type": "array", "items": {"type": "string"}}, "example_role": {"type": "string", "enum": ["", "bridge"]},
    },
    "required": ["candidate_id", "from_atom_id", "category", "title", "source_range", "selection_reason", "confidence", "expression", "variables", "conditions", "example_role"],
}
ACTIVITY_DISPOSITION_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "line": {"type": "integer", "minimum": 1}, "atom_id": {"type": "string"},
        "disposition": {"type": "string", "enum": ["scenario", "exercise", "merged-with-knowledge"]},
        "rationale": {"type": "string"},
    },
    "required": ["line", "atom_id", "disposition", "rationale"],
}


def output_schema(round_number: int, category_aware_mode: bool = False, source_roles: bool = False,
                  boundaries_only: bool = False) -> dict[str, Any]:
    semantic_properties = {"knowledge_signatures": {"type": "array", "items": SIGNATURE_SCHEMA}, "local_relations": {"type": "array", "items": LOCAL_RELATION_SCHEMA}, "derived_card_candidates": {"type": "array", "items": DERIVED_SCHEMA}, "activity_dispositions": {"type": "array", "items": ACTIVITY_DISPOSITION_SCHEMA}}
    atom_schema = ATOM_SCHEMA
    if source_roles:
        span_schema = {
            "type": "object", "additionalProperties": False,
            "properties": {
                "role": {"type": "string", "enum": list(SOURCE_ROLES)},
                "source_range": ATOM_SCHEMA["properties"]["source_range"],
            },
            "required": ["role", "source_range"],
        }
        atom_schema = {
            **ATOM_SCHEMA,
            "properties": {**ATOM_SCHEMA["properties"], "role_spans": {"type": "array", "minItems": 1, "items": span_schema}},
            "required": [*ATOM_SCHEMA["required"], "role_spans"],
        }
        disposition = ACTIVITY_DISPOSITION_SCHEMA["properties"]["disposition"]
        semantic_properties["activity_dispositions"] = {
            "type": "array", "items": {
                **ACTIVITY_DISPOSITION_SCHEMA,
                "properties": {
                    **ACTIVITY_DISPOSITION_SCHEMA["properties"],
                    "disposition": {**disposition, "enum": [*disposition["enum"], "worked-example"]},
                },
            },
        }
    if round_number == 1 and boundaries_only:
        semantic_properties = {"activity_dispositions": semantic_properties["activity_dispositions"]}
    semantic_required = list(semantic_properties) if category_aware_mode else []
    if round_number == 1:
        return {"type": "object", "additionalProperties": False, "properties": {"job_id": {"type": "string"}, "packet_sha256": {"type": "string"}, "atoms": {"type": "array", "minItems": 1, "items": atom_schema}, **semantic_properties}, "required": ["job_id", "packet_sha256", "atoms", *semantic_required]}
    boundary = {"type": "object", "additionalProperties": False, "properties": {"boundary_id": {"type": "string"}, "action": {"type": "string", "enum": ["keep", "merge", "resegment"]}, "reason": {"type": "string"}, "confidence": {"type": "number", "minimum": 0, "maximum": 1}}, "required": ["boundary_id", "action", "reason", "confidence"]}
    return {"type": "object", "additionalProperties": False, "properties": {"audit_id": {"type": "string"}, "packet_sha256": {"type": "string"}, "boundary_reviews": {"type": "array", "items": boundary}, "atoms": {"type": "array", "minItems": 1, "items": atom_schema}, **semantic_properties}, "required": ["audit_id", "packet_sha256", "boundary_reviews", "atoms", *semantic_required]}


def prompt(round_number: int, category_aware_mode: bool = False, source_roles: bool = False,
           boundaries_only: bool = False) -> str:
    shared = (
        "Audit book atomization using numbered source lines only. The LLM alone decides knowledge partition and atom count; "
        "baseline spans are nonbinding coverage hints. Return source ranges and metadata only; never rewrite or omit source text. "
        "Preserve organizer ownership and hard boundaries (exclusions, explicit worked examples, top-level exercises with subparts). "
        "Classify scenarios by scope: whole-book preface as book-introduction, chapter opening as chapter-introduction, "
        "cross-topic framing prompt as section-introduction before sibling topics, single-topic motivating questions or context as knowledge-motivation "
        "(kept separate from the following formal definition), and standalone inquiry columns or post-teaching open questions (with only the question stem, leaving textbook answers/derivations in knowledge) as reflection-question. "
        "Preserve every printed activity marker (观察/思考/尝试/交流/探究/回顾·反思) and record an explicit activity_disposition. "
        "Keep independently reusable parallel formal definitions or named methods separate even without transition words."
    )
    category = (
        " Jointly return knowledge_signatures (teaches/assumes/outputs), local_relations, derived_card_candidates (concise definition/formula excerpts), and activity_dispositions."
        if category_aware_mode
        else ""
    )
    if round_number == 1 and boundaries_only:
        category = " Return teaching role spans and activity dispositions with the provisional boundaries."
    objective = (
        " Before keeping any boundary, verify each note stands alone cleanly with its subject, conditions/notation, figures/captions, reasoning, and conclusion; "
        "never isolate captions, bare calculations, detached solutions, or allow an activity prompt to swallow a formal definition/property block or an inline exercise to swallow subsequent teaching prose. "
        "Give every knowledge atom a concrete disciplinary title (never code IDs, generic suffixes, bare list numbers, or noise) and learning_objective (null for other categories). "
        "Under knowledge_unit_policy=objective-and-context-closed, round two must also return independence_review (subject/conditions_notation/figures_references/reasoning_conclusion, can_study_independently, rationale, evidence_ranges); "
        "short complete methods/laws (<150 chars) remain valid with grounded evidence and confidence >= 0.95."
    )
    tail = (
        " Produce a complete contiguous first-pass partition."
        if round_number == 1
        else " Review every adjacency (keep/merge/resegment) and return the final contiguous partition."
    )
    return shared + category + objective + (" " + ROLE_INSTRUCTIONS if source_roles else "") + tail


def default_transport(request: urllib.request.Request, timeout: float) -> bytes:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise ModelRunnerError(f"Responses API returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise ModelRunnerError(f"Responses API request failed: {exc.reason}") from exc


def extract_output(response: dict[str, Any]) -> dict[str, Any]:
    texts: list[str] = []
    if isinstance(response.get("output_text"), str):
        texts.append(response["output_text"])
    for item in response.get("output", []):
        if isinstance(item, dict):
            for content in item.get("content", []):
                if isinstance(content, dict) and content.get("type") == "output_text" and isinstance(content.get("text"), str):
                    texts.append(content["text"])
    if not texts:
        raise ModelRunnerError("Responses API returned no output text")
    try:
        result = json.loads("".join(texts))
    except json.JSONDecodeError as exc:
        raise ModelRunnerError("Responses API output was not valid JSON") from exc
    if not isinstance(result, dict):
        raise ModelRunnerError("Structured output must be an object")
    return result


def request_packet(packet: dict[str, Any], round_number: int, model: str, api_key: str, timeout: float, transport: Callable[[urllib.request.Request, float], bytes] = default_transport, category_aware_mode: bool = False, source_roles: bool = False, boundaries_only: bool = False) -> dict[str, Any]:
    body = {"model": model, "store": False, "instructions": prompt(round_number, category_aware_mode, source_roles, boundaries_only), "input": json.dumps(packet, ensure_ascii=False, separators=(",", ":")), "text": {"format": {"type": "json_schema", "name": f"book_atomization_round_{round_number}", "strict": True, "schema": output_schema(round_number, category_aware_mode, source_roles, boundaries_only)}}}
    request = urllib.request.Request(RESPONSES_URL, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, method="POST")
    try:
        response = json.loads(transport(request, timeout).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelRunnerError("Responses API returned invalid JSON") from exc
    if not isinstance(response, dict) or response.get("status") not in {None, "completed"}:
        raise ModelRunnerError(f"Responses API did not complete: {getattr(response, 'get', lambda *_: None)('status')}")
    return extract_output(response)


def run_packets(input_path: Path, output_path: Path, round_number: int, model: str, api_key: str, execute: bool, timeout: float = 120.0, transport: Callable[[urllib.request.Request, float], bytes] = default_transport) -> dict[str, Any]:
    if not execute:
        raise ModelRunnerError("External model calls require explicit --execute")
    if not model.strip():
        raise ModelRunnerError("--model is required and has no implicit default")
    if not api_key:
        raise ModelRunnerError("OPENAI_API_KEY is missing")
    input_path, output_path = input_path.expanduser().resolve(), output_path.expanduser().resolve()
    source = load_json(input_path)
    input_kind = "atomization-jobs" if round_number == 1 else "round-2-jobs"
    output_kind = "round-1-decisions" if round_number == 1 else "round-2-decisions"
    binding = "jobs_sha256" if round_number == 1 else "round_2_jobs_sha256"
    packet_field, packets_field = ("job_id", "jobs") if round_number == 1 else ("audit_id", "audits")
    verify_artifact(source, input_kind)
    config = source.get("atomization", {})
    category_mode = config.get("mode") == "llm-category-aware-graph"
    source_roles = config.get("teaching_role_policy") == TEACHING_ROLE_POLICY
    boundaries_only = config.get("round1_metadata") == "boundaries-and-roles"
    packets = source[packets_field]
    completed: dict[str, dict[str, Any]] = {}
    if output_path.exists():
        existing = load_json(output_path)
        verify_artifact(existing, output_kind)
        if existing.get(binding) != source["artifact_sha256"] or existing.get("reviewer", {}).get("model") != model:
            raise ModelRunnerError("Existing output binds a different input or model")
        completed = {str(item.get(packet_field)): item for item in existing.get("decisions", []) if isinstance(item, dict)}
    for packet in packets:
        packet_id = str(packet[packet_field])
        if packet_id in completed:
            continue
        decision = request_packet(packet, round_number, model, api_key, timeout, transport, category_mode, source_roles, boundaries_only)
        if decision.get(packet_field) != packet_id or decision.get("packet_sha256") != packet.get("packet_sha256"):
            raise ModelRunnerError(f"Model returned a wrong ID or stale digest for {packet_id}")
        completed[packet_id] = decision
        partial = seal_artifact({"schema_version": 1, "kind": output_kind, binding: source["artifact_sha256"], "reviewer": {"type": "openai-responses-api", "model": model}, "status": "incomplete", "decisions": [completed[str(item[packet_field])] for item in packets if str(item[packet_field]) in completed]})
        atomic_json(output_path, partial, overwrite=True)
    final = seal_artifact({"schema_version": 1, "kind": output_kind, binding: source["artifact_sha256"], "reviewer": {"type": "openai-responses-api", "model": model}, "status": "complete", "decisions": [completed[str(item[packet_field])] for item in packets]})
    atomic_json(output_path, final, overwrite=True)
    return {"status": "complete", "output": str(output_path), "model": model, "packets": len(packets), "artifact_sha256": artifact_digest(final)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--round", type=int, choices=(1, 2), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()
    try:
        report, code = run_packets(args.input, args.output, args.round, args.model, os.environ.get(args.api_key_env, ""), args.execute, args.timeout), 0
    except Exception as exc:
        report, code = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}, 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
