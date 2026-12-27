#!/usr/bin/env python3
"""根据 proposal-review.json 生成 file-organize 方案（v4）并跑 check 校验（不执行）。"""
import json, os, subprocess, sys

from build_intake_proposal import validate_intake_proposal

ROOT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-intake"
TASK_DIR = ROOT + "/organize-o4Bage"
NODE = "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node"
CLI = "/Users/oven/.gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs"
ENV = {"HOME": "/Users/oven", "PATH": "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin:/usr/bin:/bin:/usr/sbin:/sbin", "ANTIGRAVITY_AGENT": "1"}
SID = "1797900000-intake1"
SINPUT = "未分类文档入库：扫描→预检→确认→入库→更新清单"
PROP = TASK_DIR + "/proposal-intake1.json"


def main():
    review = json.load(open(ROOT + "/proposal-review/proposal-review.json", encoding="utf-8"))
    top = {t["fid"]: t for t in json.load(open(ROOT + "/top.json", encoding="utf-8"))}
    ingest = [i for i in review["items"] if i["status"] == "ingest"]
    groups = {}
    for it in ingest:
        groups.setdefault(it["dest"], []).append(it)

    new_folders, operations = [], []
    for idx, path in enumerate(sorted(groups), 1):
        pid = f"in1_{idx:03d}"
        new_folders.append({"plan_id": pid, "parent_fid": "0", "path": path})
        operations.append({
            "op": "move", "to": pid,
            "items": [{"fid": i["fid"], "parent_fid": top[i["fid"]]["parent_fid"], "origin_name": i["name"]} for i in groups[path]],
        })
    proposal = {"version": 4, "new_folders": new_folders, "operations": operations}
    validate_intake_proposal(proposal)
    json.dump(proposal, open(PROP, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"proposal: {len(ingest)} items -> {len(groups)} target folders; file={PROP}")

    p = subprocess.run([NODE, CLI, "file-organize", "check", "--task-dir", TASK_DIR, "--proposal-file", PROP,
                        "--session-input", SINPUT, "--session-id", SID], env=ENV, capture_output=True, text=True)
    result = None
    for line in p.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "result":
                result = o
    if result is None:
        print("NO RESULT", p.stdout[-800:], p.stderr[-500:])
        sys.exit(1)
    r0 = (result.get("data") or {}).get("results", [{}])[0]
    if r0.get("valid"):
        prev = r0["preview"]
        print("CHECK PASSED", {k: prev.get(k) for k in ("affected_object_count", "new_folder_count", "unplanned_total", "plan_digest")})
    else:
        print("CHECK FAILED")
        for e in r0.get("errors", []):
            print("  ", e.get("location"), e.get("code"), e.get("msg"), e.get("hint", ""))
    json.dump(result, open(TASK_DIR + "/check-intake1.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
