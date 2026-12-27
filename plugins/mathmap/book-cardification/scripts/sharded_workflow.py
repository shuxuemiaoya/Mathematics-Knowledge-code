#!/usr/bin/env python3
"""Reusable bounded-concurrency sharded `run_workflow` generator & resume planner.

Solves two large-book production issues observed on 500+ page cardification runs:
1. Subagent tool-permission mismatch: defaults to write-enabled `type_name="self"` in
   `run_workflow` (configurable via `--agent-type` when the host grants write tools to
   `cardification-grouper`).
2. Rate-limit resilience: chunks shards into sequential waves of at most `max_concurrency`
   (default 5), retries transient HTTP 429 / RESOURCE_EXHAUSTED errors per shard with
   exponential backoff, and skips already-valid window outputs on resume.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from common import read_json

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
VISUAL_PROMPT_PATH = PLUGIN_ROOT / "prompts" / "01_visual_cardify_window.md"
VISUAL_PROTOCOL_PATH = PLUGIN_ROOT / "skills" / "book-cardification" / "references" / "visual-block-protocol.md"
MINERU_PROMPT_PATH = PLUGIN_ROOT / "prompts" / "03_group_mineru_blocks.md"


def is_valid_window_output(job: dict[str, Any], mode: str) -> bool:
    """Return True if a window's expected_output already exists and matches this job."""
    out_path = Path(str(job.get("expected_output") or ""))
    if not out_path.is_file():
        return False
    try:
        data = read_json(out_path)
    except Exception:
        return False
    pages = data.get("pages")
    if not isinstance(pages, list) or not pages:
        return False
    if mode == "mineru":
        expected_jid = job.get("job_id")
        if expected_jid and data.get("job_id") != expected_jid:
            return False
    return True


def filter_pending_jobs(book_dir: Path, *, force: bool = False) -> tuple[str, list[str], int]:
    """Return `(mode, pending_job_paths, total_jobs)` from `_cardification/windows-manifest.json`."""
    work_dir = book_dir.resolve() / "_cardification"
    manifest = read_json(work_dir / "windows-manifest.json")
    mode = str(manifest.get("mode") or "visual").strip().lower()
    all_jobs = [str(p) for p in manifest.get("jobs", [])]
    if force:
        return mode, all_jobs, len(all_jobs)

    pending: list[str] = []
    for jp in all_jobs:
        job_path = Path(jp)
        if not job_path.is_file():
            continue
        job = read_json(job_path)
        if not is_valid_window_output(job, mode):
            pending.append(jp)
    return mode, pending, len(all_jobs)


def plan_shard_waves(
    job_paths: list[str],
    *,
    shard_size: int = 5,
    max_concurrency: int = 5,
) -> list[list[list[str]]]:
    """Group jobs into shards of `shard_size`, then split shards into waves of `max_concurrency`."""
    shard_size = max(1, int(shard_size))
    max_concurrency = max(1, int(max_concurrency))
    shards = [job_paths[i : i + shard_size] for i in range(0, len(job_paths), shard_size)]
    return [shards[i : i + max_concurrency] for i in range(0, len(shards), max_concurrency)]


def render_workflow_script(
    book_dir: Path,
    *,
    batch_name: str = "CardifyBatch",
    shard_size: int = 5,
    max_concurrency: int = 5,
    agent_type: str = "self",
    model: str | None = None,
    max_retries: int = 3,
    force: bool = False,
) -> str:
    """Render a self-contained Antigravity `run_workflow` Python script with bounded waves & 429 retry."""
    resolved_dir = book_dir.resolve()
    work_dir = resolved_dir / "_cardification"
    manifest_path = work_dir / "windows-manifest.json"
    mode = "visual"
    if manifest_path.is_file():
        mode = str(read_json(manifest_path).get("mode") or "visual").strip().lower()
    effective_model = model or ("flash" if mode == "mineru" else "inherit")

    return f'''import asyncio
import json
from pathlib import Path

BOOK_DIR = Path({str(resolved_dir)!r})
WORK_DIR = BOOK_DIR / "_cardification"
VISUAL_PROMPT_PATH = {str(VISUAL_PROMPT_PATH)!r}
VISUAL_PROTOCOL_PATH = {str(VISUAL_PROTOCOL_PATH)!r}
MINERU_PROMPT_PATH = {str(MINERU_PROMPT_PATH)!r}

SHARD_SIZE = max(1, int(args.get("shard_size", {int(shard_size)})))
MAX_CONCURRENCY = max(1, int(args.get("max_concurrency", {int(max_concurrency)})))
MAX_RETRIES = max(1, int(args.get("max_retries", {int(max_retries)})))
AGENT_TYPE = str(args.get("agent_type", {agent_type!r}))
AGENT_MODEL = str(args.get("model", {effective_model!r}))
FORCE_RERUN = bool(args.get("force", {bool(force)!r}))
BATCH_NAME = str(args.get("batch_name", {batch_name!r}))

manifest = json.loads((WORK_DIR / "windows-manifest.json").read_text(encoding="utf-8"))
MODE = str(manifest.get("mode") or "visual").strip().lower()
all_jobs = manifest.get("jobs", [])


def _is_done(job: dict) -> bool:
    if FORCE_RERUN:
        return False
    out = Path(str(job.get("expected_output") or ""))
    if not out.is_file():
        return False
    try:
        data = json.loads(out.read_text(encoding="utf-8"))
    except Exception:
        return False
    pages = data.get("pages")
    if not isinstance(pages, list) or not pages:
        return False
    if MODE == "mineru" and job.get("job_id") and data.get("job_id") != job.get("job_id"):
        return False
    return True


pending_jobs = []
for jp in all_jobs:
    jpath = Path(jp)
    if not jpath.is_file():
        continue
    job = json.loads(jpath.read_text(encoding="utf-8"))
    if not _is_done(job):
        pending_jobs.append(jp)

shards = [pending_jobs[i : i + SHARD_SIZE] for i in range(0, len(pending_jobs), SHARD_SIZE)]
waves = [shards[i : i + MAX_CONCURRENCY] for i in range(0, len(shards), MAX_CONCURRENCY)]

phase(f"{{BATCH_NAME}} [{{MODE}}] ({{len(pending_jobs)}}/{{len(all_jobs)}} pending -> {{len(shards)}} shards in {{len(waves)}} waves, max_concurrency={{MAX_CONCURRENCY}})")

RESULT_SCHEMA = {{
    "type": "object",
    "properties": {{
        "shard_index": {{"type": "integer"}},
        "completed_files": {{"type": "array", "items": {{"type": "string"}}}},
        "total_items": {{"type": "integer"}},
        "needs_review_pages": {{"type": "array", "items": {{"type": "integer"}}}},
        "notes": {{"type": "string"}},
    }},
    "required": ["shard_index", "completed_files", "total_items"],
}}


def make_prompt(shard_idx: int, job_paths: list[str]) -> str:
    jobs_list = "\\n".join(f"- `{{p}}`" for p in job_paths)
    if MODE == "mineru":
        return f"""你是并行分片 MinerU 语义分组 Worker（{{BATCH_NAME}} 分片 #{{shard_idx + 1}}），负责处理以下 {{len(job_paths)}} 个窗口任务：
{{jobs_list}}

### 必读规范
1. 读取 `{{MINERU_PROMPT_PATH}}`（或每个 job JSON 中的 `prompt_file`）。

### 执行步骤
1. 对分片内的每个 `*-job.json`：
   - 若 `job["expected_output"]` 已存在、为合法 JSON 且 `job_id == job["job_id"]`，直接跳过（断点续跑）；
   - 按 `job["guidance"]` 书型策略，仅输出块 ID 分组与 Mathmap 语义属性；
   - 参考 `job["previous_page_tail"]` 判断跨页/跨分片延续块（`continues_from_prev_page`）与例题/解析配对（`pair_with_block_id`），切勿为上一页生成分组；
   - 遇到图表、空块页、跨栏或 OCR 可疑页时，用 `read_file` 查看对应页 `preview` 图复核；
   - 将合法 JSON 写入 `job["expected_output"]`（严禁修改其他窗口或全局文件）。
2. 校验本分片所有输出文件均为合法 JSON 且 `job_id` 与页码匹配。
3. 调用 `finish` 返回本分片完成情况。"""

    return f"""你是并行分片视觉卡片化 Worker（{{BATCH_NAME}} 分片 #{{shard_idx + 1}}），负责处理以下 {{len(job_paths)}} 个视觉窗口任务：
{{jobs_list}}

### 必读规范
1. 读取 `{{VISUAL_PROMPT_PATH}}`
2. 读取 `{{VISUAL_PROTOCOL_PATH}}`

### 执行步骤
1. 对分片内的每个 `*-job.json`：
   - 若 `job["expected_output"]` 已存在且为包含非空 `pages` 的合法 JSON，直接跳过（断点续跑）；
   - 如本分片首页存在 `job["previous_page_ref"]`，可按需只读查看该前一页尾部以确认跨分片延续块（`continues_from_prev_page`）或例题/解析配对，但**严禁为该前一页输出任何 blocks**；
   - 读取 `job["pages"]` 的每一张 `vlm_image`，严格遵循 `job["book_profile"]` 书型策略输出 `book-cardification/v2` JSON；
   - 保证行内公式 `$...$` 绝不跨行换行，`$ `与 `$$` 成对闭合；
   - 将合法 JSON 写入 `job["expected_output"]`（严禁写其他窗口或全局文件）。
2. 用 `python3 -c` 校验本分片所有 `expected_output` 均为合法 JSON 且公式定界符成对闭合。
3. 调用 `finish` 返回本分片完成情况。"""


async def run_shard_with_retry(shard_idx: int, job_paths: list[str]) -> dict:
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return await agent(
                prompt=make_prompt(shard_idx, job_paths),
                schema=RESULT_SCHEMA,
                role=f"{{BATCH_NAME}} Shard {{shard_idx + 1}}/{{len(shards)}}",
                type_name=AGENT_TYPE,
                workspace="inherit",
                model=AGENT_MODEL,
            )
        except Exception as exc:
            last_err = exc
            err_text = str(exc).lower()
            is_transient = any(
                tok in err_text
                for tok in ("429", "resource_exhausted", "rate", "quota", "timeout", "503", "unavailable")
            )
            if not is_transient or attempt >= MAX_RETRIES:
                raise
            delay = min(60, (2 ** attempt) * 5)
            log(f"Shard {{shard_idx + 1}} transient error (attempt {{attempt}}/{{MAX_RETRIES}}), retrying in {{delay}}s: {{exc}}")
            await asyncio.sleep(delay)
    raise RuntimeError(f"Shard {{shard_idx + 1}} failed after {{MAX_RETRIES}} attempts: {{last_err}}")


all_results = []
if not waves:
    log(f"{{BATCH_NAME}}: all {{len(all_jobs)}} windows already complete (nothing to run).")
else:
    global_shard_offset = 0
    for wave_idx, wave in enumerate(waves, start=1):
        phase(f"{{BATCH_NAME}} Wave {{wave_idx}}/{{len(waves)}} ({{len(wave)}} parallel shards)")
        indexed_wave = [(global_shard_offset + i, s) for i, s in enumerate(wave)]
        wave_results = await parallel(
            indexed_wave,
            lambda pair: run_shard_with_retry(pair[0], pair[1]),
        )
        all_results.extend(wave_results)
        global_shard_offset += len(wave)

log(f"{{BATCH_NAME}}: finished {{len(all_results)}} shard(s). Total items: {{sum(r['total_items'] for r in all_results)}}")
print(json.dumps({{"batch": BATCH_NAME, "mode": MODE, "shards": len(all_results), "results": all_results}}, ensure_ascii=False, indent=2))
'''


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a bounded-concurrency sharded run_workflow script.")
    parser.add_argument("--book-dir", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=None, help="Optional file path to write the generated script")
    parser.add_argument("--batch-name", default="CardifyBatch")
    parser.add_argument("--shard-size", type=int, default=5)
    parser.add_argument("--max-concurrency", type=int, default=5)
    parser.add_argument(
        "--agent-type",
        default="self",
        help="Workflow agent type_name (default 'self' guarantees write_file/run_command permissions)",
    )
    parser.add_argument("--model", default=None, help="Optional model override (defaults to flash for mineru, inherit for visual)")
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    mode, pending, total = filter_pending_jobs(args.book_dir, force=args.force)
    waves = plan_shard_waves(pending, shard_size=args.shard_size, max_concurrency=args.max_concurrency)
    script_text = render_workflow_script(
        args.book_dir,
        batch_name=args.batch_name,
        shard_size=args.shard_size,
        max_concurrency=args.max_concurrency,
        agent_type=args.agent_type,
        model=args.model,
        max_retries=args.max_retries,
        force=args.force,
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(script_text, encoding="utf-8")

    summary: dict[str, Any] = {
        "book_dir": str(args.book_dir.resolve()),
        "mode": mode,
        "total_windows": total,
        "pending_windows": len(pending),
        "shard_size": args.shard_size,
        "max_concurrency": args.max_concurrency,
        "shard_count": sum(len(w) for w in waves),
        "wave_count": len(waves),
        "agent_type": args.agent_type,
        "script_path": str(args.output.resolve()) if args.output else None,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
