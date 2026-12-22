#!/usr/bin/env python3
"""扫描网盘「未分类」全部顶层文件夹（browse --all），落盘每个文件夹的完整子树清单。"""
import json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

NODE = "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node"
CLI = "/Users/oven/.gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs"
ENV = {
    "HOME": "/Users/oven",
    "PATH": "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin:/usr/bin:/bin:/usr/sbin:/sbin",
    "ANTIGRAVITY_AGENT": "1",
}
ROOT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-intake"
SCAN = ROOT + "/scan"


def browse_all(fid, task_sub):
    td = f"{ROOT}/tmp/{task_sub}"
    os.makedirs(td, exist_ok=True)
    p = subprocess.run(
        [NODE, CLI, "browse", "--parent-fid", fid, "--all", "--task-dir", td],
        env=ENV, capture_output=True, text=True,
    )
    fp = None
    for line in p.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "result" and o.get("code") == 0:
                fp = (o.get("data") or {}).get("file_path")
    if not fp or not os.path.exists(fp):
        return None, (p.stdout[-300:] + p.stderr[-300:])
    return fp, None


def main():
    top = json.load(open(sys.argv[1]))
    os.makedirs(SCAN, exist_ok=True)

    def work(t):
        out = f"{SCAN}/{t['fid'].replace('|', '_').replace('/', '_')[:32]}.json"
        if os.path.exists(out):
            return t["filename"], "cached", 0
        for _ in range(3):
            fp, err = browse_all(t["fid"], t["fid"].replace("|", "_")[-12:])
            if fp:
                rows = [json.loads(l) for l in open(fp) if l.strip()]
                json.dump({"top": t, "rows": rows}, open(out, "w", encoding="utf-8"), ensure_ascii=False)
                return t["filename"], "ok", len(rows)
            time.sleep(3)
        return t["filename"], "FAIL:" + str(err)[:120], -1

    with ThreadPoolExecutor(max_workers=4) as ex:
        for name, st, n in ex.map(work, top):
            print(f"{st:8} {n:6} {name}", flush=True)


if __name__ == "__main__":
    main()
