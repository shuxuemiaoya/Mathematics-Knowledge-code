#!/usr/bin/env python3
"""通用入库方案生成 + 校验 + 执行。
用法: python3 intake_batch.py <task_dir> <session_id> <proposal_name> [--apply]
"""
import json, os, subprocess, sys

from build_intake_proposal import validate_intake_proposal

ROOT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-intake"
NODE = "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node"
CLI = "/Users/oven/.gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs"
ENV = {"HOME": "/Users/oven", "PATH": "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin:/usr/bin:/bin:/usr/sbin:/sbin", "ANTIGRAVITY_AGENT": "1"}


def run(args):
    return subprocess.run([NODE, CLI] + args, env=ENV, capture_output=True, text=True)


def parse_result(out):
    res = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "result":
                res = o
    return res


def main():
    task_dir, sid, prop_name = sys.argv[1], sys.argv[2], sys.argv[3]
    do_apply = "--apply" in sys.argv
    sinput = "未分类文档入库：" + prop_name
    prop = os.path.join(task_dir, f"proposal-{prop_name}.json")
    if not os.path.exists(prop):
        review = json.load(open(ROOT + "/proposal-review/proposal-review.json", encoding="utf-8"))
        top = {t["fid"]: t for t in json.load(open(ROOT + "/top.json", encoding="utf-8"))}
        ingest = [i for i in review["items"] if i["status"] == "ingest"]
        groups = {}
        for it in ingest:
            groups.setdefault(it["dest"], []).append(it)
        new_folders, operations = [], []
        for idx, path in enumerate(sorted(groups), 1):
            pid = f"{prop_name}_{idx:03d}"
            new_folders.append({"plan_id": pid, "parent_fid": "0", "path": path})
            operations.append({"op": "move", "to": pid,
                               "items": [{"fid": i["fid"], "parent_fid": top[i["fid"]]["parent_fid"], "origin_name": i["name"]} for i in groups[path]]})
        proposal = {"version": 4, "new_folders": new_folders, "operations": operations}
        validate_intake_proposal(proposal)
        json.dump(proposal,
                  open(prop, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"proposal: {len(ingest)} items -> {len(groups)} targets")
    else:
        with open(prop, encoding="utf-8") as stream:
            validate_intake_proposal(json.load(stream))
    chk = run(["file-organize", "check", "--task-dir", task_dir, "--proposal-file", prop, "--session-input", sinput, "--session-id", sid])
    res = parse_result(chk.stdout)
    if not res:
        print("NO CHECK RESULT", chk.stdout[-500:], chk.stderr[-300:])
        sys.exit(1)
    r0 = (res.get("data") or {}).get("results", [{}])[0]
    if not r0.get("valid"):
        print("CHECK FAILED", json.dumps(r0.get("errors", [])[:5], ensure_ascii=False))
        sys.exit(1)
    prev = r0["preview"]
    digest = prev["plan_digest"]
    print("CHECK OK", {k: prev.get(k) for k in ("affected_object_count", "new_folder_count")}, "digest", digest[:16])
    if not do_apply:
        return
    app = run(["file-organize", "apply", "--task-dir", task_dir, "--proposal-file", prop, "--digest", digest,
               "--session-input", sinput, "--session-id", sid])
    ares = parse_result(app.stdout)
    print(json.dumps(ares, ensure_ascii=False)[:800] if ares else app.stdout[-500:])
    json.dump({"digest": digest, "result": ares}, open(os.path.join(ROOT, f"apply-{prop_name}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
