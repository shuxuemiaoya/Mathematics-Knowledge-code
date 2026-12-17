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

import json
import os
import re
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


def compose_stage_messages(
    stage: str,
    job_payload: dict[str, Any],
    *,
    extra_instruction: str = "",
) -> tuple[str, str]:
    """Return `(system_prompt, user_prompt)` for a pipeline cognitive pass."""
    system_prompt = load_stage_prompt(stage)
    if job_payload.get("subject_rules"):
        system_prompt += "\n\n" + job_payload["subject_rules"]
    user_parts = [
        f"## 当前阶段：{stage}",
        "请严格按照系统规范输出合法的单个 JSON 对象（不要在 JSON 外输出解释文字；可使用 ```json 代码块包裹）。",
    ]
    if extra_instruction:
        user_parts.append(f"## 补充任务指令\n{extra_instruction}")
    user_parts.append("## 输入任务包（JSON）\n```json\n" + json.dumps(job_payload, ensure_ascii=False, indent=2) + "\n```")
    return system_prompt, "\n\n".join(user_parts)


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

    parsed = parse_provider_response(config.provider, resp_json)
    parsed.setdefault("review_method", "llm")
    return parsed
