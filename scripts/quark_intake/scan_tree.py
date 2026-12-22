#!/usr/bin/env python3
"""递归扫描未分类下所有顶层文件夹（BFS，按目录 browse --all），缓存每个目录的直接子项。"""
import json, os, subprocess, sys, time, threading
from concurrent.futures import ThreadPoolExecutor

NODE = "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node"
CLI = "/Users/oven/.gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs"
ENV = {
    "HOME": "/Users/oven",
    "PATH": "/Users/oven/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin:/usr/bin:/bin:/usr/sbin:/sbin",
    "ANTIGRAVITY_AGENT": "1",
}
ROOT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-intake"
CACHE = ROOT + "/dirs"
os.makedirs(CACHE, exist_ok=True)

lock = threading.Lock()
counter = {"dirs": 0, "files": 0, "fail": 0}


def key(fid):
    return fid.replace("|", "_").replace("/", "_").replace(":", "_").replace("~", "_")[:64]


def browse(fid):
    k = key(fid)
    p_json = f"{CACHE}/{k}.json"
    if os.path.exists(p_json):
        return json.load(open(p_json))
    td = f"{ROOT}/tmp/{k[-16:]}"
    os.makedirs(td, exist_ok=True)
    rows = None
    for attempt in range(3):
        p = subprocess.run([NODE, CLI, "browse", "--parent-fid", fid, "--all", "--task-dir", td],
                           env=ENV, capture_output=True, text=True)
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
        if fp and os.path.exists(fp):
            rows = [json.loads(l) for l in open(fp) if l.strip()]
            break
        time.sleep(2 + attempt * 2)
    if rows is None:
        rows = "__FAIL__"
        with lock:
            counter["fail"] += 1
    json.dump(rows, open(p_json, "w", encoding="utf-8"), ensure_ascii=False)
    return rows


def main():
    max_depth = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    top = json.load(open(ROOT + "/top.json"))
    frontier = [(t["fid"], t["filename"]) for t in top]
    seen = set()
    depth = 0
    while frontier and depth < max_depth:
        depth += 1
        nxt = []
        lock2 = threading.Lock()

        def work(item):
            fid, path = item
            rows = browse(fid)
            if rows == "__FAIL__":
                return []
            out = []
            with lock:
                counter["dirs"] += 1
                nonlocal_n = sum(1 for r in rows if str(r.get("file_type")) != "0")
                counter["files"] += nonlocal_n
            for r in rows:
                if str(r.get("file_type")) == "0":
                    out.append((r["fid"], path + "/" + r["filename"]))
            return out

        with ThreadPoolExecutor(max_workers=8) as ex:
            for res in ex.map(work, frontier):
                for x in res:
                    if x[0] not in seen:
                        seen.add(x[0])
                        nxt.append(x)
        msg = f"depth={depth} dirs_done={counter['dirs']} files_seen={counter['files']} next_dirs={len(nxt)} fail={counter['fail']}"
        print(msg, flush=True)
        open(ROOT + "/scan_progress.log", "a", encoding="utf-8").write(msg + "\n")
        frontier = nxt
    print("DONE", counter, flush=True)


if __name__ == "__main__":
    main()
