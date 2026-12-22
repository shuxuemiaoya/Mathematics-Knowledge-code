#!/usr/bin/env python3
"""把 QQ 邮箱 MCP 拿到的邮件（JSON，stdin 或文件）落成 inbox/ 里的 txt，供 qq_quark_inbox.py 转存。

输入可以是单封邮件、邮件数组，或 MCP 返回的 {"data":{"data":[...]}} 包装。
典型流程（由助手在会话里调 qq-mail 连接器）：
  SearchMessages(q="pan.quark.cn") / ListMessages -> GetMessage -> 管道传给本脚本
  python3 mail_to_inbox.py mails.json && python3 qq_quark_inbox.py run
"""
import argparse
import datetime as dt
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
INBOX = HERE / "inbox"
BLOCK_TAGS = {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "section", "article", "blockquote", "pre"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self.skip:
            self.skip -= 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(raw):
    p = _Text()
    try:
        p.feed(raw)
    except Exception:  # noqa: BLE001
        return re.sub(r"<[^>]+>", "\n", raw)
    text = html.unescape("".join(p.parts)).replace("\xa0", " ").replace("\u200b", "")
    lines = [ln.strip() for ln in text.splitlines()]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def unwrap(obj):
    if isinstance(obj, dict) and "data" in obj and isinstance(obj["data"], dict) and "data" in obj["data"]:
        obj = obj["data"]["data"]
    elif isinstance(obj, dict) and "data" in obj and isinstance(obj["data"], list):
        obj = obj["data"]
    return obj if isinstance(obj, list) else [obj]


def sender_name(msg):
    frm = msg.get("from")
    if isinstance(frm, dict):
        return frm.get("name") or (frm.get("email") or "").split("@")[0]
    return str(frm or "未知")


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "", s).strip()
    return s[:30] or "无标题"


def body_text(msg):
    body = msg.get("body") or msg.get("text") or msg.get("content") or ""
    fmt = (msg.get("body_format") or "").upper()
    if fmt == "HTML" or re.search(r"<html|<div|<p\b|<br", body, re.I):
        return html_to_text(body)
    return body


def save(messages, force=False):
    INBOX.mkdir(parents=True, exist_ok=True)
    written = []
    for msg in messages:
        if not isinstance(msg, dict) or not (msg.get("message_id") or msg.get("subject")):
            continue
        mid = str(msg.get("message_id") or "")
        created = str(msg.get("created_at") or "")
        day = (created[:10] if re.match(r"\d{4}-\d{2}-\d{2}", created) else dt.date.today().isoformat())
        subject = msg.get("subject") or "无标题"
        fname = f"QQ邮箱-{safe_name(sender_name(msg))}_{day}_{mid[-8:] or 'x'}.txt"
        path = INBOX / fname
        if path.exists() and not force:
            print(f"跳过已存在: {fname}")
            continue
        text = body_text(msg)
        head = f"主题：{subject}\n发件人：{sender_name(msg)}\n时间：{created}\n"
        path.write_text(head + "\n" + text + "\n", encoding="utf-8")
        written.append(fname)
        print(f"已写入: {fname}")
    return written


def main():
    ap = argparse.ArgumentParser(description="QQ 邮箱邮件 JSON -> inbox txt")
    ap.add_argument("json_file", nargs="?", help="缺省从 stdin 读")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    raw = Path(args.json_file).read_text(encoding="utf-8") if args.json_file else sys.stdin.read()
    msgs = unwrap(json.loads(raw))
    written = save(msgs, force=args.force)
    print(f"共写入 {len(written)} 封到 {INBOX}")


if __name__ == "__main__":
    main()
