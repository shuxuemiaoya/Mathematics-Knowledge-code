#!/usr/bin/env python3
"""执行未分类文档入库：check 取 digest → apply；记录结果到 apply-intake1.json。"""
import json, os, subprocess

from build_intake_proposal import validate_intake_proposal

ROOT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-intake"
TASK_DIR = ROOT + "/organize-o4Bage"
PROP = TASK_DIR + "/proposal-intake1.json"
NODE = "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node"
CLI = "/Users/oven/.gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs"
ENV = {"HOME": "/Users/oven", "PATH": "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin:/usr/bin:/bin:/usr/sbin:/sbin", "ANTIGRAVITY_AGENT": "1"}
SID = "1797900000-intake1"
SINPUT = "未分类文档入库：扫描→预检→确认→入库→更新清单"


def run(args):
    return subprocess.run([NODE, CLI] + args, env=ENV, capture_output=True, text=True)


with open(PROP, encoding="utf-8") as stream:
    validate_intake_proposal(json.load(stream))

chk = run(["file-organize", "check", "--task-dir", TASK_DIR, "--proposal-file", PROP,
           "--session-input", SINPUT, "--session-id", SID])
digest = None
for line in chk.stdout.splitlines():
    if line.strip().startswith("{"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("type") == "result":
            r0 = (o.get("data") or {}).get("results", [{}])[0]
            if r0.get("valid"):
                digest = r0["preview"]["plan_digest"]
            else:
                print("CHECK ERRORS:", json.dumps(r0.get("errors", [])[:3], ensure_ascii=False))
print("digest:", digest, flush=True)
if not digest:
    raise SystemExit(1)

app = run(["file-organize", "apply", "--task-dir", TASK_DIR, "--proposal-file", PROP,
           "--digest", digest, "--session-input", SINPUT, "--session-id", SID])
lines = []
for line in app.stdout.splitlines():
    line = line.strip()
    if line.startswith("{"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        lines.append(o)
        if o.get("type") in ("result", "summary") or o.get("action") == "file_organize_apply":
            print(json.dumps(o, ensure_ascii=False)[:1200])
    elif line:
        print("TEXT:", line[:200])
if app.stderr:
    print("STDERR:", app.stderr[:500])
json.dump({"digest": digest, "output": lines}, open(ROOT + "/apply-intake1.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("saved apply-intake1.json")
