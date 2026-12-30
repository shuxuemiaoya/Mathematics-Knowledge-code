#!/usr/bin/env python3
"""Optional zero-dependency LLM API driver & prompt composer for book-llmwiki-chunks-agent v3.

Supports two execution modes:
1. Interactive Agent Mode (default): `compose_stage_prompt()` packages the prompt schema from
   `prompts/` together with the bounded job JSON so the host coding agent (Antigravity / Codex / Claude)
   executes each cognitive pass directly.
2. Autonomous API Mode (`--llm-mode api`): invokes any OpenAI-compatible (`/chat/completions`)
   or Gemini REST (`:generateContent`) endpoint via Python stdlib `urllib.request` using env vars:
   - `CHUNKS_LLM_PROVIDER` (`openai` | `gemini`, default `openai`)
   - `CHUNKS_LLM_API_KEY` (or `OPENAI_API_KEY` / `GEMINI_API_KEY`)
   - `CHUNKS_LLM_BASE_URL` (optional override)
   - `CHUNKS_LLM_MODEL` (required in API mode)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"

STAGE_PROMPTS = {
    "structure": "01_structure_tree.md",
    "chunking": "02_lumber_chunking.md",
    "semantics": "03_semantics_gleaning.md",
    "gleaning": "03_semantics_gleaning.md",
    "lint": "04_critic_lint.md",
}


@dataclass
class LLMConfig:
    provider: str
    api_key: str
    model: str
    base_url: str
    temperature: float = 0.1
    timeout: float = 180.0


def load_llm_config() -> LLMConfig:
    provider = os.environ.get("CHUNKS_LLM_PROVIDER", "openai").strip().lower()
    if provider == "gemini":
        api_key = os.environ.get("CHUNKS_LLM_API_KEY") or os.environ.get("GEMINI_API_KEY", "")
        model = os.environ.get("CHUNKS_LLM_MODEL", "gemini-2.5-pro")
        base_url = os.environ.get(
            "CHUNKS_LLM_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta/models",
        ).rstrip("/")
    else:
        provider = "openai"
        api_key = os.environ.get("CHUNKS_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
        model = os.environ.get("CHUNKS_LLM_MODEL", "gpt-4.1")
        base_url = os.environ.get("CHUNKS_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not api_key:
        raise RuntimeError(
            "API mode requires CHUNKS_LLM_API_KEY (or OPENAI_API_KEY / GEMINI_API_KEY). "
            "Use interactive mode when running inside an AI agent host."
        )
    return LLMConfig(provider=provider, api_key=api_key, model=model, base_url=base_url)


def load_stage_prompt(stage: str) -> str:
    fname = STAGE_PROMPTS.get(stage)
    if not fname:
        raise ValueError(f"Unknown LLM stage: {stage}")
    path = PROMPTS_DIR / fname
    return path.read_text(encoding="utf-8")


def compact_numbered_lines(items: list[dict[str, Any]], *, drop_blank: bool = True) -> str:
    """Render [{'line': N, 'text': '...'}] in LumberChunker-style compact `L<N>| <text>` blocks."""
    out: list[str] = []
    for item in items:
        if not isinstance(item, dict) or "line" not in item:
            continue
        text = str(item.get("text", ""))
        if drop_blank and not text.strip():
            continue
        out.append(f"L{item['line']}| {text}")
    return "\n".join(out)


def compact_job_for_prompt(stage: str, job_payload: dict[str, Any]) -> dict[str, Any]:
    """Produce a lossless, token-compact projection of a job payload for LLM prompting.

    Disk artifacts keep their full backward-compatible JSON schemas (`numbered_lines`,
    `body_text`, `indent=2`), while LLM requests strip duplicated line representations
    (LumberChunker/PageIndex style) and avoid sending `subject_rules` twice.
    """
    payload = json.loads(json.dumps(job_payload, ensure_ascii=False))
    # `subject_rules` is appended to `system_prompt` in `compose_stage_messages`.
    payload.pop("subject_rules", None)

    if stage == "structure" and isinstance(payload.get("headings"), list):
        hdrs = payload["headings"]
        if hdrs and isinstance(hdrs[0], dict) and "line" in hdrs[0] and "text" in hdrs[0]:
            payload["headings_block"] = "\n".join(
                f"L{h['line']}| H{h.get('level', 1)}: {h['text']}" for h in hdrs
            )
            payload.pop("headings", None)

    if stage == "chunking" and isinstance(payload.get("jobs"), list):
        for job in payload["jobs"]:
            if not isinstance(job, dict):
                continue
            for ctx_key, blk_key in (
                ("context_before", "context_before_block"),
                ("context_after", "context_after_block"),
            ):
                if isinstance(job.get(ctx_key), list):
                    job[blk_key] = compact_numbered_lines(job[ctx_key])
                    job.pop(ctx_key, None)
            if isinstance(job.get("windows"), list) and job["windows"]:
                # Windows already partition the scope; do not send `numbered_lines` a second time.
                job.pop("numbered_lines", None)
                for win in job["windows"]:
                    if not isinstance(win, dict):
                        continue
                    for src_k, dst_k in (
                        ("context_before", "context_before_block"),
                        ("numbered_lines", "lines_block"),
                        ("context_after", "context_after_block"),
                    ):
                        if isinstance(win.get(src_k), list):
                            win[dst_k] = compact_numbered_lines(win[src_k])
                            win.pop(src_k, None)
            elif isinstance(job.get("numbered_lines"), list):
                job["lines_block"] = compact_numbered_lines(job["numbered_lines"])
                job.pop("numbered_lines", None)

    if stage in {"semantics", "gleaning"}:
        for group_key in ("kp_jobs", "problem_refs"):
            if isinstance(payload.get(group_key), list):
                for item in payload[group_key]:
                    if not isinstance(item, dict):
                        continue
                    if isinstance(item.get("numbered_body_lines"), list):
                        item["body_block"] = compact_numbered_lines(item["numbered_body_lines"])
                        item.pop("numbered_body_lines", None)
                        item.pop("body_text", None)

    return payload


def estimate_tokens(text: str) -> int:
    """Estimate token count across mixed CJK/ASCII text (~1.6 chars/token CJK, ~4 chars/token ASCII)."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(round(cjk / 1.5 + other / 3.8)))


def build_delta_gleaning_payload(
    previous_review: dict[str, Any], gleaning_job: dict[str, Any]
) -> dict[str, Any]:
    """Build a delta-only GraphRAG gleaning payload omitting already-complete KPs."""
    items = list(gleaning_job.get("items_needing_gleaning") or [])
    target_ids = {
        str(item.get("knowledge_local_id") or "")
        for item in items
        if item.get("knowledge_local_id")
    }
    existing_index: dict[str, list[dict[str, Any]]] = {}
    for concept in previous_review.get("concepts") or []:
        if not isinstance(concept, dict):
            continue
        kids = [str(k) for k in (concept.get("source_knowledge_ids") or [])]
        if not target_ids or target_ids.intersection(kids):
            for kid in kids:
                if not target_ids or kid in target_ids:
                    existing_index.setdefault(kid, []).append(
                        {
                            "local_id": concept.get("local_id"),
                            "subtype": concept.get("subtype"),
                            "title": concept.get("title"),
                        }
                    )
    return {
        "mode": "delta_gleaning",
        "target_knowledge_ids": sorted(target_ids),
        "existing_concepts_for_targets": existing_index,
        "gleaning_job": gleaning_job,
    }


def merge_gleaning_delta(
    previous_review: dict[str, Any], delta_or_full: dict[str, Any]
) -> dict[str, Any]:
    """Merge a delta gleaning response (or full replacement review) into `previous_review`."""
    merged = json.loads(json.dumps(previous_review, ensure_ascii=False))
    if not isinstance(delta_or_full, dict):
        return merged

    if "concepts" in delta_or_full:
        by_id: dict[str, int] = {}
        out_concepts: list[dict[str, Any]] = []
        for idx, c in enumerate(merged.get("concepts") or []):
            out_concepts.append(c)
            if isinstance(c, dict) and c.get("local_id"):
                by_id[str(c["local_id"])] = idx
        for c in delta_or_full.get("concepts") or []:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("local_id") or "")
            if cid and cid in by_id:
                existing = out_concepts[by_id[cid]]
                cov = list(
                    dict.fromkeys(
                        list(existing.get("covered_signal_ids") or [])
                        + list(c.get("covered_signal_ids") or [])
                    )
                )
                if cov:
                    c = {**c, "covered_signal_ids": cov}
                out_concepts[by_id[cid]] = {**existing, **c}
            else:
                if cid:
                    by_id[cid] = len(out_concepts)
                out_concepts.append(c)
        merged["concepts"] = out_concepts

    if "signal_dispositions" in delta_or_full:
        by_sid: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for disp in (merged.get("signal_dispositions") or []) + (delta_or_full.get("signal_dispositions") or []):
            if not isinstance(disp, dict):
                continue
            sid = str(disp.get("signal_id") or "")
            if not sid:
                continue
            if sid not in by_sid:
                order.append(sid)
            by_sid[sid] = disp
        merged["signal_dispositions"] = [by_sid[s] for s in order]

    for list_key in ("relations", "focuses"):
        if delta_or_full.get(list_key):
            existing_list = list(merged.get(list_key) or [])
            seen = {json.dumps(x, sort_keys=True, ensure_ascii=False) for x in existing_list}
            for item in delta_or_full[list_key]:
                sig = json.dumps(item, sort_keys=True, ensure_ascii=False)
                if sig not in seen:
                    seen.add(sig)
                    existing_list.append(item)
            merged[list_key] = existing_list

    for map_key in ("inline_anchors", "atom_inline_anchors"):
        if isinstance(delta_or_full.get(map_key), dict):
            cur_map = dict(merged.get(map_key) or {})
            for k, anchors in delta_or_full[map_key].items():
                cur_list = list(cur_map.get(k) or [])
                seen_a = {json.dumps(a, sort_keys=True, ensure_ascii=False) for a in cur_list}
                for a in anchors or []:
                    sig = json.dumps(a, sort_keys=True, ensure_ascii=False)
                    if sig not in seen_a:
                        seen_a.add(sig)
                        cur_list.append(a)
                cur_map[k] = cur_list
            merged[map_key] = cur_map

    return merged


def compose_stage_messages(
    stage: str,
    job_payload: dict[str, Any],
    *,
    extra_instruction: str = "",
    compact: bool = True,
) -> tuple[str, str]:
    """Return `(system_prompt, user_prompt)` for a pipeline cognitive pass."""
    system_prompt = load_stage_prompt(stage)
    if job_payload.get("subject_rules"):
        system_prompt += "\n\n" + job_payload["subject_rules"]
    rendered_payload = compact_job_for_prompt(stage, job_payload) if compact else job_payload
    user_parts = [
        f"## 当前阶段：{stage}",
        "请严格按照系统规范输出合法的单个 JSON 对象（不要在 JSON 外输出解释文字；可使用 ```json 代码块包裹）。",
    ]
    if compact:
        user_parts.append("（说明：原文行数组已压缩为紧凑的 `L<行号>| <正文>` 格式以节省 Token；请严格依据 `L<行号>` 填写精确起止行号。）")
    if extra_instruction:
        user_parts.append(f"## 补充任务指令\n{extra_instruction}")
    payload_str = (
        json.dumps(rendered_payload, ensure_ascii=False, separators=(",", ":"))
        if compact
        else json.dumps(rendered_payload, ensure_ascii=False, indent=2)
    )
    user_parts.append("## 输入任务包（JSON）\n```json\n" + payload_str + "\n```")
    return system_prompt, "\n\n".join(user_parts)


def measure_prompt_savings(stage: str, job_payload: dict[str, Any]) -> dict[str, Any]:
    """Compute exact character and estimated token reduction from compact prompt encoding."""
    _, legacy_usr = compose_stage_messages(stage, job_payload, compact=False)
    _, compact_usr = compose_stage_messages(stage, job_payload, compact=True)
    l_tok = estimate_tokens(legacy_usr)
    c_tok = estimate_tokens(compact_usr)
    ratio = round((l_tok - c_tok) / l_tok, 4) if l_tok else 0.0
    return {
        "legacy_chars": len(legacy_usr),
        "compact_chars": len(compact_usr),
        "legacy_est_tokens": l_tok,
        "compact_est_tokens": c_tok,
        "saved_ratio": ratio,
    }


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly parse a JSON object from raw LLM output (with or without ```json fences)."""
    text = raw_text.strip()
    fenced = re.search(r"```(?:json)?\s*\n([\s\S]*?)\n```", text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        first = text.find("{")
        last = text.rfind("}")
        if first == -1 or last == -1 or last <= first:
            raise ValueError("LLM response did not contain a valid JSON object")
        obj = json.loads(text[first : last + 1])
    if not isinstance(obj, dict):
        raise ValueError("Expected top-level JSON object from LLM")
    return obj


def build_http_request(cfg: LLMConfig, system_prompt: str, user_prompt: str) -> tuple[str, dict[str, str], bytes]:
    """Build `(url, headers, body_bytes)` for OpenAI-compatible or Gemini REST APIs."""
    if cfg.provider == "gemini":
        url = f"{cfg.base_url}/{cfg.model}:generateContent?key={cfg.api_key}"
        headers = {"Content-Type": "application/json"}
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": cfg.temperature,
                "responseMimeType": "application/json",
            },
        }
        return url, headers, json.dumps(payload, ensure_ascii=False).encode("utf-8")

    url = f"{cfg.base_url}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {cfg.api_key}",
    }
    payload = {
        "model": cfg.model,
        "temperature": cfg.temperature,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    return url, headers, json.dumps(payload, ensure_ascii=False).encode("utf-8")


def parse_provider_response(provider: str, response_body: dict[str, Any]) -> dict[str, Any]:
    if provider == "gemini":
        candidates = response_body.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(str(p.get("text", "")) for p in parts)
        return extract_json_object(text)
    choices = response_body.get("choices") or []
    msg = (choices[0].get("message") or {}) if choices else {}
    return extract_json_object(str(msg.get("content", "")))


def save_provider_usage(provider, response):
    directory = os.environ.get("MATHMAP_PROVIDER_USAGE_DIR")
    stage = os.environ.get("MATHMAP_PROVIDER_USAGE_STAGE")
    if not directory or not stage:
        return
    if provider == "gemini":
        usage = response.get("usageMetadata") or {}
        request_id = response.get("responseId")
        prompt, candidates = usage.get("promptTokenCount"), usage.get("candidatesTokenCount")
        reasoning = usage.get("thoughtsTokenCount")
        tools = usage.get("toolUsePromptTokenCount", 0)
        if any(type(v) is not int or v < 0 for v in (prompt, candidates, tools, reasoning or 0)):
            return
        input_tokens, output_tokens = prompt + tools, candidates + (reasoning or 0)
        cached = usage.get("cachedContentTokenCount")
    else:
        usage = response.get("usage") or {}
        request_id = response.get("id")
        input_tokens, output_tokens = usage.get("prompt_tokens"), usage.get("completion_tokens")
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    if not request_id or any(type(v) is not int or v < 0 for v in (input_tokens, output_tokens)):
        return
    if any(v is not None and (type(v) is not int or not 0 <= v <= limit)
           for v, limit in ((cached, input_tokens), (reasoning, output_tokens))):
        return
    receipt = {"provider": provider, "stage": stage, "request_id": request_id,
               "input_tokens": input_tokens, "output_tokens": output_tokens,
               "cached_input_tokens": cached, "reasoning_output_tokens": reasoning}
    data = json.dumps(receipt, sort_keys=True).encode()
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    # A killed worker can leave a temporary file, which the ledger ignores.
    with tempfile.NamedTemporaryFile(dir=target, delete=False) as stream:
        stream.write(data)
    os.replace(stream.name, target / (hashlib.sha256(data).hexdigest() + ".json"))


def invoke_llm_json(
    stage: str,
    job_payload: dict[str, Any],
    *,
    cfg: LLMConfig | None = None,
    extra_instruction: str = "",
    transport: Callable[[str, dict[str, str], bytes, float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Invoke configured LLM endpoint and return parsed JSON decision object."""
    config = cfg or load_llm_config()
    sys_p, usr_p = compose_stage_messages(stage, job_payload, extra_instruction=extra_instruction)
    url, headers, body = build_http_request(config, sys_p, usr_p)

    if transport is not None:
        resp_json = transport(url, headers, body, config.timeout)
    else:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=config.timeout) as resp:
                resp_json = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_detail = exc.read().decode("utf-8", errors="ignore")[:500]
            raise RuntimeError(f"LLM API HTTP {exc.code}: {err_detail}") from exc

    save_provider_usage(config.provider, resp_json)
    parsed = parse_provider_response(config.provider, resp_json)
    parsed.setdefault("review_method", "llm")
    return parsed
