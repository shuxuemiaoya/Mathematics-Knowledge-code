#!/usr/bin/env python3
"""Stage 0 intake router: triage acquisition/organization requests to the right sub-agent."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from whw_guard import check_volume, load_contract


PAN_URL_RE = re.compile(r"(pan\.baidu\.com|pan\.quark\.cn|yun\.baidu\.com)", re.IGNORECASE)
SMARTEDU_URL_RE = re.compile(r"basic\.smartedu\.cn", re.IGNORECASE)
PAN_KEYWORDS = ("百度网盘", "夸克网盘", "夸克", "网盘", "转存", "提取码", "aria2")
PAN_ORGANIZE_KEYWORDS = ("整理", "归位", "归类", "归档", "未分类", "清理", "分类")
SMARTEDU_SYNC_KEYWORDS = ("智慧教育", "智慧平台", "同步练习", "同步习题", "备课", "课件", "myPaper", "syncClassroom")
TEXTBOOK_KEYWORDS = ("电子课本", "电子教材", "课本", "教科书", "教材", "ChinaTextbook", "人教版", "北师大版", "苏教版", "沪教版")
AUDIT_KEYWORDS = ("体检", "盘点", "审计", "验收", "清理", "整理", "去重", "归档", "/Volumes/Whw", "数学妙呀资料")


def route_request(
    request: str,
    local_source: Path | None = None,
    volume_root: Path | None = None,
    allow_non_mount: bool = False,
) -> dict[str, Any]:
    """Determine execution route, sub-agent, skill, and target library status."""
    contract = load_contract()
    vol_status = check_volume(volume_root, allow_non_mount=allow_non_mount, contract=contract)
    lib_root = vol_status["library_root"]
    text = request.strip()

    route = "whw-audit-organize"
    subagent: str | None = None
    recommended_skill = "materials-acquisition-orchestration"
    pan_task_kind: str | None = None
    rationale: list[str] = []

    if PAN_URL_RE.search(text) or any(k in text for k in PAN_KEYWORDS):
        route = "pan-materials"
        subagent = "pan-materials-agent"
        has_share_url = bool(PAN_URL_RE.search(text))
        wants_organize = any(k in text for k in PAN_ORGANIZE_KEYWORDS)
        if "夸克" in text or "pan.quark.cn" in text.lower():
            if wants_organize and not has_share_url:
                # 网盘内存量整理（未分类/其他归位）：走官方 CLI file-organize，不涉及分享转存/下载
                pan_task_kind = "in-place-organize"
                recommended_skill = "quark-pan-organizer + quarkclouddrive"
                rationale.append("检测到夸克网盘内整理（未分类/其他归位）需求，派发 pan-materials-agent，走 quarkclouddrive file-organize 链路")
            else:
                pan_task_kind = "share-save" if has_share_url else "share-save-or-download"
                recommended_skill = "quark-pan-organizer + pan-materials-downloader"
                rationale.append("检测到夸克分享链接/转存下载需求，派发 pan-materials-agent")
        elif "百度" in text or "pan.baidu.com" in text.lower():
            pan_task_kind = "share-save" if has_share_url else "in-place-organize"
            recommended_skill = "baidu-pan-organizer + pan-materials-downloader"
            rationale.append("检测到百度网盘链接或整理需求，派发 pan-materials-agent")
        else:
            pan_task_kind = "share-save" if has_share_url else "in-place-organize"
            recommended_skill = "pan-materials-downloader"
            rationale.append("检测到网盘关键词，派发 pan-materials-agent")
    elif SMARTEDU_URL_RE.search(text) and (
        "/tchMaterial" in text or any(k in text for k in ("课本", "教材", "电子课本"))
    ):
        route = "web-textbook"
        subagent = "data-acquisition-agent"
        recommended_skill = "textbook-downloader"
        rationale.append("检测到国家智慧教育平台电子教材链接，派发 data-acquisition-agent (textbook-downloader)")
    elif SMARTEDU_URL_RE.search(text) or any(k in text for k in SMARTEDU_SYNC_KEYWORDS):
        route = "smartedu-sync"
        subagent = "data-acquisition-agent"
        recommended_skill = "smartedu-downloader"
        rationale.append("检测到智慧教育平台备课/同步习题关键词，派发 data-acquisition-agent (smartedu-downloader)")
    elif any(k in text for k in TEXTBOOK_KEYWORDS) and any(
        k in text for k in ("下载", "获取", "抓取", "找", "拉取", "搜")
    ):
        route = "web-textbook"
        subagent = "data-acquisition-agent"
        recommended_skill = "textbook-downloader"
        rationale.append("检测到公开电子课本下载需求，派发 data-acquisition-agent (textbook-downloader)")
    elif local_source is not None and local_source.exists():
        resolved_src = local_source.resolve()
        resolved_vol = Path(vol_status["volume_root"]).resolve()
        try:
            resolved_src.relative_to(resolved_vol)
            inside_whw = True
        except ValueError:
            inside_whw = False
        if inside_whw:
            route = "whw-audit-organize"
            subagent = None
            recommended_skill = "materials-acquisition-orchestration"
            rationale.append("输入路径位于 /Volumes/Whw 内，直接进入存量体检与事务整理流水线")
        else:
            route = "local-ingest"
            subagent = None
            recommended_skill = "materials-acquisition-orchestration"
            rationale.append("输入为本地暂存目录，直接执行 Gate 1 验收与 /Volumes/Whw 规范化入库")
    elif any(k in text for k in AUDIT_KEYWORDS):
        route = "whw-audit-organize"
        subagent = None
        recommended_skill = "materials-acquisition-orchestration"
        rationale.append("检测到盘点/体检/整理/验收关键词，进入 /Volumes/Whw 治理流")
    else:
        route = "needs-clarification"
        subagent = None
        recommended_skill = "materials-acquisition-orchestration"
        rationale.append("未能明确判定来源类型（网页教材/智慧平台/网盘/本地目录），建议先向用户确认来源与范围")

    return {
        "request": text,
        "local_source": str(local_source) if local_source else None,
        "route": route,
        "subagent": subagent,
        "recommended_skill": recommended_skill,
        "pan_task_kind": pan_task_kind,
        "rationale": rationale,
        "volume_status": vol_status,
        "target_library": lib_root,
        "skip_stage1_acquisition": subagent is None and route in ("local-ingest", "whw-audit-organize"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 0 资料任务路由分流器")
    parser.add_argument("--request", "-r", required=True, help="用户任务描述、链接或需求说明")
    parser.add_argument("--local-source", type=Path, default=None, help="可选本地暂存或盘内目录")
    parser.add_argument("--volume", type=Path, default=None)
    parser.add_argument("--allow-non-mount", action="store_true")
    parser.add_argument("--out", type=Path, default=None, help="可选输出 JSON 路径")
    args = parser.parse_args(argv)

    result = route_request(
        request=args.request,
        local_source=args.local_source,
        volume_root=args.volume,
        allow_non_mount=args.allow_non_mount,
    )
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
