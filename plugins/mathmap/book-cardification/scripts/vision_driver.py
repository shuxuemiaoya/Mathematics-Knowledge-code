#!/usr/bin/env python3
"""External multimodal VLM driver (zero local ML deployment).

Supports two external-model modes:
1. Interactive Host Agent Mode (`prepare_windows`): packages bounded 1-3 page visual window
   jobs for the host frontier multimodal agent (Antigravity / Claude / Codex) to inspect
   directly via read_file.
2. External Cloud VLM API Mode (`run_api_windows`): zero-dependency HTTP client (`urllib.request`)
   for Google Gemini (`:generateContent`), OpenAI-compatible Vision APIs (GPT-4.1/4o, Qwen-VL,
   OpenRouter, SiliconFlow, etc.), and Anthropic Claude (`/v1/messages`).
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common import SCHEMA_VERSION, read_json, write_json
from semantic_windows import matches_window

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PROMPT_CARDIFY = PLUGIN_ROOT / "prompts" / "01_visual_cardify_window.md"
PROTOCOL_DOC = PLUGIN_ROOT / "skills" / "book-cardification" / "references" / "visual-block-protocol.md"


@dataclass
class VLMConfig:
    provider: str
    api_key: str
    model: str
    base_url: str
    temperature: float = 0.1
    timeout: float = 240.0
    max_retries: int = 3


def _load_ancestor_env(env_file: Path | None = None) -> dict[str, str]:
    try:
        from mineru_client import parse_env_file, resolve_env_file

        resolved = resolve_env_file(Path.cwd() / "profile.json", env_file)
        return parse_env_file(resolved) if resolved else {}
    except Exception:
        return {}


def load_vlm_config(
    provider_override: str | None = None,
    model_override: str | None = None,
    base_url_override: str | None = None,
    env_file: Path | None = None,
) -> VLMConfig:
    env_map = _load_ancestor_env(env_file)

    def _get(key: str) -> str:
        return os.environ.get(key) or env_map.get(key, "")

    provider = (provider_override or _get("CARDIFY_VLM_PROVIDER") or "").strip().lower()
    if not provider:
        if _get("GEMINI_API_KEY"):
            provider = "gemini"
        elif _get("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        elif _get("DASHSCOPE_API_KEY") or _get("DEEPSEEK_API_KEY") or _get("OPENAI_API_KEY") or _get("LLM_API_KEY"):
            provider = "openai"
        else:
            provider = "gemini"

    if provider == "gemini":
        api_key = _get("CARDIFY_VLM_API_KEY") or _get("GEMINI_API_KEY")
        model = model_override or _get("CARDIFY_VLM_MODEL") or "gemini-2.5-pro"
        base_url = (
            base_url_override
            or _get("CARDIFY_VLM_BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta/models"
        ).rstrip("/")
    elif provider == "anthropic":
        api_key = _get("CARDIFY_VLM_API_KEY") or _get("ANTHROPIC_API_KEY")
        model = model_override or _get("CARDIFY_VLM_MODEL") or "claude-sonnet-4-20250514"
        base_url = (
            base_url_override
            or _get("CARDIFY_VLM_BASE_URL")
            or "https://api.anthropic.com/v1"
        ).rstrip("/")
    else:
        provider = "openai"
        api_key = (
            _get("CARDIFY_VLM_API_KEY")
            or _get("OPENAI_API_KEY")
            or _get("DASHSCOPE_API_KEY")
            or _get("DEEPSEEK_API_KEY")
            or _get("LLM_API_KEY")
        )
        default_model = "qwen-vl-max" if (_get("DASHSCOPE_API_KEY") and not _get("OPENAI_API_KEY")) else "gpt-4.1"
        default_base = (
            "https://dashscope.aliyuncs.com/compatible-mode/v1"
            if (_get("DASHSCOPE_API_KEY") and not _get("OPENAI_API_KEY"))
            else ("https://api.deepseek.com/v1" if (_get("DEEPSEEK_API_KEY") and not _get("OPENAI_API_KEY")) else "https://api.openai.com/v1")
        )
        model = model_override or _get("CARDIFY_VLM_MODEL") or _get("LLM_MODEL") or default_model
        base_url = (
            base_url_override
            or _get("CARDIFY_VLM_BASE_URL")
            or _get("LLM_BASE_URL")
            or _get("OPENAI_BASE_URL")
            or default_base
        ).rstrip("/")

    if not api_key:
        raise RuntimeError(
            "External VLM API mode requires CARDIFY_VLM_API_KEY (or GEMINI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY / DASHSCOPE_API_KEY / DEEPSEEK_API_KEY / LLM_API_KEY in env or .env). "
            "No local models are used; alternatively run `prepare` in interactive mode with your host multimodal agent."
        )
    return VLMConfig(provider=provider, api_key=api_key, model=model, base_url=base_url)


def prepare_windows(
    work_dir: Path,
    *,
    book_title: str,
    source_label: str,
    window_size: int = 2,
    book_profile: dict[str, Any] | None = None,
    pages_filter: list[int] | None = None,
    page_named_windows: bool = False,
) -> list[dict[str, Any]]:
    """Slice rendered pages into bounded visual windows and write window-*-job.json."""
    index = read_json(work_dir / "pages-index.json")
    all_pages = index["pages"]
    if pages_filter is not None:
        filter_set = set(pages_filter)
        pages = [p for p in all_pages if int(p["page_number"]) in filter_set]
    else:
        pages = all_pages
    outline = index.get("outline", [])
    jobs_dir = work_dir / "jobs"
    windows_dir = work_dir / "windows"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    windows_dir.mkdir(parents=True, exist_ok=True)

    all_pages_by_num = {int(p["page_number"]): p for p in all_pages}
    window_size = max(1, int(window_size))
    jobs: list[dict[str, Any]] = []
    for idx in range(0, len(pages), window_size):
        chunk = pages[idx : idx + window_size]
        win_num = (idx // window_size) + 1
        p_lo = int(chunk[0]["page_number"])
        p_hi = int(chunk[-1]["page_number"])
        if page_named_windows:
            win_id = f"window-p{p_lo:04d}-{p_hi:04d}"
        else:
            win_id = f"window-{win_num:04d}"
        nearby_outline = [
            item for item in outline if item.get("page", 0) == 0 or (p_lo - 2 <= item.get("page", 0) <= p_hi + 2)
        ]
        prev_page = all_pages_by_num.get(p_lo - 1)
        prev_page_ref = (
            {
                "page_number": int(prev_page["page_number"]),
                "vlm_image": prev_page["vlm_image"],
                "note": "Read-only boundary context from the previous page; use only to detect cross-page continuations or question/answer pairing, and do NOT emit blocks for this page.",
            }
            if prev_page
            else None
        )
        job = {
            "schema_version": SCHEMA_VERSION,
            "window_id": win_id,
            "book_title": book_title,
            "source_label": source_label,
            "book_profile": book_profile or {},
            "page_numbers": [p["page_number"] for p in chunk],
            "pages": chunk,
            "previous_page_ref": prev_page_ref,
            "nearby_outline": nearby_outline[:20],
            "prompt_file": str(PROMPT_CARDIFY),
            "protocol_file": str(PROTOCOL_DOC),
            "expected_output": str(windows_dir / f"{win_id}-blocks.json"),
        }
        job_path = jobs_dir / f"{win_id}-job.json"
        write_json(job_path, job)
        jobs.append(job)

    write_json(
        work_dir / "windows-manifest.json",
        {
            "schema_version": SCHEMA_VERSION,
            "book_title": book_title,
            "source_label": source_label,
            "window_size": window_size,
            "window_count": len(jobs),
            "jobs": [str(jobs_dir / f"{j['window_id']}-job.json") for j in jobs],
        },
    )
    return jobs


def _encode_png_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def _compose_window_instructions(job: dict[str, Any], prev_open_blocks: list[dict[str, Any]]) -> str:
    base_prompt = PROMPT_CARDIFY.read_text(encoding="utf-8")
    context = {
        "window_id": job["window_id"],
        "book_title": job["book_title"],
        "source_label": job["source_label"],
        "book_profile": job.get("book_profile") or {},
        "page_numbers": job["page_numbers"],
        "nearby_outline": job.get("nearby_outline", []),
        "prev_open_blocks": prev_open_blocks,
    }
    return (
        f"{base_prompt}\n\n"
        f"## 当前视觉窗口上下文\n"
        f"```json\n{json.dumps(context, ensure_ascii=False, indent=2)}\n```\n\n"
        f"请按输入图像顺序逐页输出符合 `book-cardification/v1` 协议的纯 JSON 对象。"
    )


def _call_gemini(cfg: VLMConfig, prompt: str, image_paths: list[Path]) -> str:
    parts: list[dict[str, Any]] = [{"text": prompt}]
    for img_path in image_paths:
        parts.append({"text": f"[Image: {img_path.name}]"})
        parts.append(
            {
                "inlineData": {
                    "mimeType": "image/png",
                    "data": _encode_png_b64(img_path),
                }
            }
        )
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": cfg.temperature,
            "responseMimeType": "application/json",
        },
    }
    url = f"{cfg.base_url}/{cfg.model}:generateContent?key={cfg.api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _call_openai_compat(cfg: VLMConfig, prompt: str, image_paths: list[Path]) -> str:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for img_path in image_paths:
        b64 = _encode_png_b64(img_path)
        content.append({"type": "text", "text": f"[Image: {img_path.name}]"})
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{b64}",
                    "detail": "high",
                },
            }
        )
    payload = {
        "model": cfg.model,
        "temperature": cfg.temperature,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": content}],
    }
    url = f"{cfg.base_url}/chat/completions"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg.api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def _call_anthropic(cfg: VLMConfig, prompt: str, image_paths: list[Path]) -> str:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for img_path in image_paths:
        content.append({"type": "text", "text": f"[Image: {img_path.name}]"})
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": _encode_png_b64(img_path),
                },
            }
        )
    payload = {
        "model": cfg.model,
        "max_tokens": 16384,
        "temperature": cfg.temperature,
        "messages": [{"role": "user", "content": content}],
    }
    url = f"{cfg.base_url}/messages"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": cfg.api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")


def _extract_open_tail_blocks(window_result: dict[str, Any]) -> list[dict[str, Any]]:
    pages = window_result.get("pages", [])
    if not pages:
        return []
    last_page = pages[-1]
    open_blocks = []
    for blk in last_page.get("blocks", []):
        if blk.get("continued_on_next_page") or blk.get("block_type") == "question":
            open_blocks.append(
                {
                    "page_number": last_page.get("page_number"),
                    "block_id": blk.get("block_id"),
                    "block_type": blk.get("block_type"),
                    "title": blk.get("title", ""),
                    "continued_on_next_page": bool(blk.get("continued_on_next_page")),
                    "tail_excerpt": str(blk.get("markdown", ""))[-240:],
                }
            )
    return open_blocks


def run_api_windows(
    work_dir: Path,
    cfg: VLMConfig,
    *,
    resume: bool = True,
) -> list[Path]:
    """Execute all prepared windows against an external cloud VLM API."""
    manifest = read_json(work_dir / "windows-manifest.json")
    outputs: list[Path] = []
    prev_open: list[dict[str, Any]] = []

    for job_file in manifest["jobs"]:
        job = read_json(Path(job_file))
        out_path = Path(job["expected_output"])
        if resume and out_path.exists():
            try:
                existing = read_json(out_path)
            except json.JSONDecodeError:
                existing = {}
            if matches_window(job, existing, "visual"):
                prev_open = _extract_open_tail_blocks(existing)
                outputs.append(out_path)
                continue

        prompt = _compose_window_instructions(job, prev_open)
        image_paths = [Path(p["vlm_image"]) for p in job["pages"]]

        last_err: Exception | None = None
        raw_text = ""
        for attempt in range(1, cfg.max_retries + 1):
            try:
                if cfg.provider == "gemini":
                    raw_text = _call_gemini(cfg, prompt, image_paths)
                elif cfg.provider == "anthropic":
                    raw_text = _call_anthropic(cfg, prompt, image_paths)
                else:
                    raw_text = _call_openai_compat(cfg, prompt, image_paths)
                break
            except urllib.error.HTTPError as exc:
                last_err = exc
                if attempt < cfg.max_retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    if retry_after and str(retry_after).strip().isdigit():
                        delay = min(60.0, float(retry_after))
                    elif exc.code in {429, 500, 502, 503, 504}:
                        delay = min(60.0, (2 ** attempt) * 2.5)
                    else:
                        delay = 2.5 * attempt
                    time.sleep(delay)
            except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_err = exc
                if attempt < cfg.max_retries:
                    time.sleep(min(60.0, (2 ** attempt) * 2.0))
        else:
            raise RuntimeError(f"External VLM API failed on {job['window_id']}: {last_err}")

        parsed = _extract_json_object(raw_text)
        parsed.setdefault("schema_version", SCHEMA_VERSION)
        parsed.setdefault("window_id", job["window_id"])
        if not matches_window(job, parsed, "visual"):
            raise ValueError(f"Window ID or pages mismatch: {job['window_id']}")
        write_json(out_path, parsed)
        prev_open = _extract_open_tail_blocks(parsed)
        outputs.append(out_path)

    return outputs
