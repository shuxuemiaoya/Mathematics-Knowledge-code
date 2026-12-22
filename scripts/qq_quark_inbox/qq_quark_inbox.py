#!/usr/bin/env python3
"""QQ 群聊文本里的夸克网盘链接 -> 自动转存到夸克网盘。

用法:
  python3 qq_quark_inbox.py scan [路径...]        只解析、去重，列出将要转存的链接
  python3 qq_quark_inbox.py run  [路径...]        真正调用夸克 CLI 转存（--dry-run 只演练）
  python3 qq_quark_inbox.py watch                 轮询 inbox/，发现新文本自动 run

路径缺省为本目录下的 inbox/（递归读取 *.txt *.md *.jsonl *.csv）。
状态与日志写在 <项目>/.work/quark-qq-inbox/ 下：state.json / history.jsonl / 报告-*.md
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
WORK = PROJECT / ".work" / "quark-qq-inbox"
STATE = WORK / "state.json"
HISTORY = WORK / "history.jsonl"
CONFIG_PATH = HERE / "config.json"

DEFAULT_CONFIG = {
    "quark_cli": str(Path.home() / ".gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs"),
    "node_bin": "",
    "target_folder": "未分类",
    "min_interval_sec": 2,
    "max_attempts": 2,
}

TEXT_EXTS = {".txt", ".md", ".jsonl", ".csv", ".log"}
# 一条链接：https://pan.quark.cn/s/xxxx 或 pan.quark.cn/s/xxxx，可带 ?pwd=xxxx
URL_RE = re.compile(r"(?:https?://)?pan\.quark\.cn/s/([0-9A-Za-z]+)(\?[^\s\u4e00-\u9fff\"'<>）)]*)?")
PWD_QUERY_RE = re.compile(r"[?&]pwd=([0-9A-Za-z]{4})")
# 同一行或后两行内的提取码写法
PWD_CTX_RE = re.compile(r"(?:提取码|提取碼|提取密码|访问码|密码|口令|pwd|code)\s*[:：=]?\s*([0-9A-Za-z]{4})(?![0-9A-Za-z])", re.I)
FATAL_CODES = {32003: "主盘空间不足", 32004: "单文件大小超限", 41014: "转存数量限制", 41035: "转存数量限制"}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] config.json 解析失败，用默认值: {exc}", file=sys.stderr)
    if not cfg.get("node_bin") or not Path(cfg["node_bin"]).exists():
        found = shutil.which("node")
        for cand in [
            Path.home() / ".workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node",
        ]:
            if not found and cand.exists():
                found = str(cand)
        cfg["node_bin"] = found or "node"
    return cfg


def quark_cmd(cfg, args):
    env = {
        "HOME": str(Path.home()),
        "PATH": f"{Path(cfg['node_bin']).parent}:/usr/bin:/bin:/usr/sbin:/sbin",
        "ANTIGRAVITY_AGENT": "1",
    }
    return [cfg["node_bin"], cfg["quark_cli"], *args], env


def run_quark(cfg, args, timeout=900):
    cmd, env = quark_cmd(cfg, args)
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"code": -1, "msg": "夸克 CLI 超时"}
    out = (proc.stdout or "").strip()
    result = None
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if obj.get("type") == "result":
            result = obj
    if result is None:
        tail = "\n".join((out + "\n" + (proc.stderr or "")).strip().splitlines()[-3:])
        return {"code": -1, "msg": f"夸克 CLI 无 result 输出: {tail[:300]}"}
    return result


def load_state():
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return {"links": {}}


def save_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def read_text(path: Path):
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def extract_links(text, source_name, group):
    """返回 [{pwd_id, url, passcode, title, source, group, found_at}]，同一 pwd_id 取首次出现。"""
    lines = text.splitlines()
    seen = {}
    for i, line in enumerate(lines):
        for m in URL_RE.finditer(line):
            pwd_id, query = m.group(1), (m.group(2) or "")
            url = f"https://pan.quark.cn/s/{pwd_id}{query}"
            passcode = None
            qm = PWD_QUERY_RE.search(query)
            if qm:
                passcode = qm.group(1)
            if passcode is None:
                ctx = "\n".join([line[m.end():]] + lines[i + 1:i + 3])
                # 仅取链接之后较近的一段，避免把下一本书的提取码错配过来
                cm = PWD_CTX_RE.search(ctx[:160])
                if cm:
                    passcode = cm.group(1)
            # 标题：取链接上方 1~3 行里最有信息量的一行
            title = ""
            for back in range(1, 4):
                if i - back < 0:
                    break
                cand = lines[i - back].strip().rstrip("：:").strip()
                if cand.startswith("【") and "】" not in cand:
                    cand = cand
                if 4 <= len(cand) <= 80 and not URL_RE.search(cand) and not cand.startswith(("提取", "链接", "地址")):
                    title = cand
                    break
            if pwd_id not in seen:
                seen[pwd_id] = {
                    "pwd_id": pwd_id,
                    "url": url,
                    "passcode": passcode,
                    "title": title,
                    "source": source_name,
                    "group": group,
                    "found_at": dt.datetime.now().isoformat(timespec="seconds"),
                }
    return list(seen.values())


def gather_files(paths):
    files = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            files += [f for f in sorted(path.rglob("*")) if f.is_file() and f.suffix.lower() in TEXT_EXTS]
        elif path.is_file():
            files.append(path)
        else:
            print(f"[warn] 路径不存在: {p}", file=sys.stderr)
    return files


def group_of(path: Path):
    """文件名形如 '群名_2026-12-20.txt' -> 群名；否则用文件所在目录名/文件名。"""
    stem = path.stem
    m = re.match(r"^(.+?)[_-]20\d{2}[-_]?\d{2}[-_]?\d{2}", stem)
    if m:
        return m.group(1)
    return stem


def list_dir(cfg, fid):
    """用 browse 列出某个目录的直接子项（返回 jsonl 里的条目列表）。"""
    tmp = WORK / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    res = run_quark(cfg, ["browse", "--parent-fid", str(fid), "--all", "--task-dir", str(tmp)])
    if res.get("code") != 0:
        return []
    fp = (res.get("data") or {}).get("file_path")
    if not fp or not Path(fp).exists():
        return []
    items = []
    for line in Path(fp).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if "fid" in obj and "filename" in obj:
            items.append(obj)
    return items


def ensure_target_folder(cfg, state):
    """确保目标目录存在（browse 逐级定位，缺失才 create-folder），返回 fid。缓存到 state['folders']。"""
    folder = cfg["target_folder"].strip("/")
    state.setdefault("folders", {})
    if folder in state["folders"]:
        return state["folders"][folder]
    parent_fid = "0"
    cur_path = ""
    for part in [p for p in folder.split("/") if p]:
        cur_path = f"{cur_path}/{part}" if cur_path else part
        if cur_path not in state["folders"]:
            hit = next((it for it in list_dir(cfg, parent_fid)
                        if it.get("filename") == part and str(it.get("file_type")) == "0"), None)
            if not hit:
                run_quark(cfg, ["create-folder", "--dir-path", part, "--parent-fid", parent_fid])
                hit = next((it for it in list_dir(cfg, parent_fid)
                            if it.get("filename") == part and str(it.get("file_type")) == "0"), None)
            if not hit:
                raise RuntimeError(f"无法创建/定位目标目录「{cur_path}」")
            state["folders"][cur_path] = str(hit["fid"])
        parent_fid = str(state["folders"][cur_path])
    return parent_fid


def do_saveas(cfg, link, fid):
    args = ["saveas", "--url", link["url"]]
    if link.get("passcode"):
        args += ["--passcode", link["passcode"]]
    if fid:
        args += ["--to-pdir-fid", str(fid)]
    res = run_quark(cfg, args)
    code = res.get("code", -1)
    data = res.get("data") or {}
    return {
        "ok": code == 0,
        "code": code,
        "msg": res.get("msg", ""),
        "detail": res.get("action"),
        "save_path": data.get("save_path") or ((data.get("save_as") or {}).get("to_pdir_name")),
    }


def append_history(rec):
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def collect(paths, state):
    files = gather_files(paths or [HERE / "inbox"])
    todo, skipped = [], []
    for f in files:
        group = group_of(f)
        for link in extract_links(read_text(f), f.name, group):
            prev = state["links"].get(link["pwd_id"])
            if prev and prev.get("status") == "success":
                skipped.append(link)
                continue
            if prev and prev.get("status") == "fatal":
                skipped.append(link)
                continue
            if prev and prev.get("attempts", 0) >= 3:
                skipped.append(link)
                continue
            link["attempts"] = (prev or {}).get("attempts", 0)
            todo.append(link)
    return todo, skipped


def print_plan(todo, skipped):
    print(f"待转存 {len(todo)} 条，已存在/跳过 {len(skipped)} 条")
    for i, l in enumerate(todo, 1):
        pwd = f" 提取码 {l['passcode']}" if l["passcode"] else ""
        print(f"  {i:>2}. [{l['group']}] {l['title'] or '(无标题)'}  {l['url'].split('?')[0]}{pwd}")


def cmd_scan(args):
    cfg = load_config()
    state = load_state()
    todo, skipped = collect(args.paths, state)
    print_plan(todo, skipped)
    if args.json:
        print(json.dumps(todo, ensure_ascii=False, indent=1))


def cmd_run(args):
    cfg = load_config()
    if args.folder:
        cfg["target_folder"] = args.folder
    state = load_state()
    todo, skipped = collect(args.paths, state)
    print_plan(todo, skipped)
    if not todo:
        return
    if args.limit:
        todo = todo[: args.limit]
    if args.dry_run:
        print("[dry-run] 不实际转存")
        return
    fid = ensure_target_folder(cfg, state)
    save_state(state)
    print(f"目标目录: {cfg['target_folder']} (fid={fid})")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    rows, fatal = [], False
    for i, link in enumerate(todo, 1):
        if i > 1:
            time.sleep(float(cfg["min_interval_sec"]))
        res = do_saveas(cfg, link, fid)
        rec = dict(link)
        rec.update({
            "status": "success" if res["ok"] else "failed",
            "code": res["code"], "msg": res["msg"], "save_path": res.get("save_path"),
            "done_at": dt.datetime.now().isoformat(timespec="seconds"),
            "attempts": link.get("attempts", 0) + 1,
        })
        if res["code"] in FATAL_CODES:
            rec["status"] = "fatal"
            fatal = True
        state["links"][link["pwd_id"]] = rec
        append_history(rec)
        rows.append(rec)
        flag = "OK " if res["ok"] else f"ERR {res['code']}"
        print(f"  [{i}/{len(todo)}] {flag} {link['title'] or link['pwd_id']}  {res['msg']}")
        save_state(state)
        if fatal:
            print(f"遇到硬限制 {res['code']}（{FATAL_CODES[res['code']]}），停止后续转存")
            break
    ok = sum(1 for r in rows if r["status"] == "success")
    report = WORK / f"转存报告-{stamp}.md"
    lines = [f"# QQ群链接转存报告 {stamp}", "", f"- 成功 {ok} / 处理 {len(rows)}，跳过 {len(skipped)}", f"- 目标目录：{cfg['target_folder']}", ""]
    for r in rows:
        mark = "✅" if r["status"] == "success" else "❌"
        lines.append(f"- {mark} [{r['group']}] {r['title'] or r['pwd_id']} — {r['msg']}（{r['save_path'] or '-'}）")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"完成：成功 {ok}/{len(rows)}。报告: {report}")


def cmd_watch(args):
    print(f"监视 {HERE / 'inbox'}，每 {args.interval}s 检查一次（Ctrl+C 退出）")
    while True:
        try:
            ns = argparse.Namespace(paths=[HERE / "inbox"], json=False, folder=None, limit=None, dry_run=False)
            cmd_run(ns)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] 本轮失败: {exc}", file=sys.stderr)
        time.sleep(args.interval)


def main():
    ap = argparse.ArgumentParser(description="QQ群文本 -> 夸克网盘自动转存")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="只解析与去重，列出待转存")
    p_scan.add_argument("paths", nargs="*")
    p_scan.add_argument("--json", action="store_true")
    p_scan.set_defaults(func=cmd_scan)

    p_run = sub.add_parser("run", help="解析并转存")
    p_run.add_argument("paths", nargs="*")
    p_run.add_argument("--folder", help="目标目录（覆盖 config.json）")
    p_run.add_argument("--limit", type=int)
    p_run.add_argument("--dry-run", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_watch = sub.add_parser("watch", help="轮询 inbox 目录")
    p_watch.add_argument("--interval", type=int, default=60)
    p_watch.set_defaults(func=cmd_watch)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
