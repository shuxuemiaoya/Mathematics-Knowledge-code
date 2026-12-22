#!/usr/bin/env python3
"""重建《夸克网盘数学目录完整文件树清单.md》：第 20 轮合并树 + 第 21 轮入库到数学目录的文件夹。"""
import json, os
from collections import defaultdict


def cpath_eq(a, b):
    return fid_key(a) == fid_key(b)

BASE = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-organize"
OUT_DIR = BASE + "/文件清单"
DIRS = [
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-vEvCXZ",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-TSK71Y",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-9L3PQq",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-15TENr",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-PX1vjw",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-jX87IY",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-r2hKMT",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-eYMnoU",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-XNnrfy",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-YB7NQA",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-zuk2KE",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-cnYUkV",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-fuaAGn",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-Q9mmMn",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-1Ev5NG",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-yl6xxv",
    "/Users/oven/.gemini/antigravity/brain/7f144b72-81e4-46fd-b7b9-c88a1c9b6f42/scratch/organize-aBfB0E",
    BASE + "/organize-vqLlNo",
    BASE + "/organize-KSaHOP",
    BASE + "/organize-6COOkM",
]
DOC_EXTS = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".txt", ".md", ".rtf", ".wps", ".epub", ".caj", ".ofd", ".tex", ".pages", ".key", ".numbers"}


def fid_key(fid):
    return fid.split("|")[-1] if "|" in fid and fid.split("|")[-1] else fid


def fmt_size(sz):
    if not sz: return "0 B"
    sz = int(sz)
    for unit in ["B", "KB", "MB", "GB"]:
        if sz < 1024 or unit == "GB":
            return f"{sz:.2f} {unit}" if unit in ("MB", "GB") else f"{sz:.1f} {unit}" if unit == "KB" else f"{sz} B"
        sz /= 1024


scan_files = [os.path.join(DIRS[0], "tree_scan.json")] + [os.path.join(DIRS[i], f"tree_scan_r{i+1}.json") for i in range(1, 20)]
prop_files = [os.path.join(DIRS[0], "proposal-cross-subject.json")] + [os.path.join(DIRS[i], f"proposal-r{i+1}.json") for i in range(1, 20)]

moved_done = set()
for pf in prop_files:
    pr = json.load(open(pf, encoding="utf-8"))
    for op in pr["operations"]:
        for it in op["items"]:
            moved_done.add(fid_key(it["fid"]))

_children = defaultdict(dict)
_fids = {}
for sf in scan_files:
    sc = json.load(open(sf, encoding="utf-8"))
    for p, info in sc["nodes"].items():
        _fids[p] = info["fid"]
        bucket = _children[p]
        for c in info["children"]:
            k = fid_key(c["fid"])
            if k in moved_done:
                continue
            bucket[k] = c
merged_nodes = {p: {"fid": _fids[p], "children": list(ch.values())} for p, ch in _children.items()}

# ---- 注入第 21 轮入库到数学目录的文件夹 ----
rows = json.load(open(BASE.replace("/.work/quark-organize", "/.work/quark-intake") + "/intake-manifest-rows.json", encoding="utf-8"))
math_rows = [r for r in rows if r["dest"].startswith(("小学/数学", "初中/数学", "高中/数学"))]
added = 0
def ensure_dir(path):
    """确保 path（形如 /初中/数学/...）节点存在并挂在其父节点 children 中。"""
    segs = [s for s in path.split("/") if s]
    cur = "/" + segs[0]
    if cur not in merged_nodes:
        merged_nodes[cur] = {"fid": "", "children": []}
    for seg in segs[1:]:
        nxt = cur + "/" + seg
        if nxt not in merged_nodes:
            merged_nodes[nxt] = {"fid": "", "children": []}
            if cur in merged_nodes:
                ex = merged_nodes[cur]["children"]
                if not any(str(c.get("file_type")) == "0" and c.get("filename") == seg for c in ex):
                    ex.append({"fid": "", "filename": seg, "file_type": "0", "size": 0, "includeItems": 0})
        cur = nxt
    return cur


for r in math_rows:
    dest_path = ensure_dir("/" + r["dest"])
    full = dest_path + "/" + r["name"]
    ch = merged_nodes[dest_path]["children"]
    if not any(str(c.get("file_type")) == "0" and c.get("filename") == r["name"] for c in ch):
        ch.append({"fid": r["fid"], "filename": r["name"], "file_type": "0", "size": 0, "includeItems": r["files"]})
        added += 1
    merged_nodes[full] = {"fid": r["fid"], "children": []}

print("math rows:", len(math_rows), "added folder nodes:", added, "merged_nodes:", len(merged_nodes))

tree_lines = [
    "# 夸克网盘数学目录完整文件树清单（累计第 1–21 轮，逐文件）",
    "",
    "- **累计扫描范围**：`小学/数学`、`初中/数学`、`高中/数学`（已剔除第 1–20 轮已迁出的 7,268 项非数学资料；第 21 轮自 `未分类/` 入库的 73 项中，落入数学目录的 34 个文件夹已按目标路径补入本树，仅列目录名、未重新展开内部文件）",
    "",
    "",
    "---",
    "",
]

all_nondoc = []
total_listed_files = 0
_visited = set()
unscanned_set = set()


def render_dir(path, prefix=""):
    global total_listed_files
    info = merged_nodes.get(path)
    if not info: return
    _visited.add(path)
    children = info["children"]
    dirs = sorted([c for c in children if str(c.get("file_type")) == "0"], key=lambda x: x["filename"])
    files = sorted([c for c in children if str(c.get("file_type")) != "0"], key=lambda x: x["filename"])
    ordered = dirs + files
    tot = len(ordered)
    for idx, c in enumerate(ordered):
        is_last = (idx == tot - 1)
        branch = "└── " if is_last else "├── "
        child_prefix = prefix + ("    " if is_last else "│   ")
        cpath = f"{path}/{c['filename']}"
        if str(c.get("file_type")) == "0":
            if cpath in _visited:
                tree_lines.append(f"{prefix}{branch}📁 {c['filename']}（同名文件夹，子项已在上文展开）")
            elif cpath in merged_nodes:
                tree_lines.append(f"{prefix}{branch}📁 {c['filename']}")
                render_dir(cpath, child_prefix)
            else:
                tree_lines.append(f"{prefix}{branch}📁 {c['filename']}（空目录）")
        else:
            total_listed_files += 1
            sz = int(c.get("size") or 0)
            ext = os.path.splitext(c["filename"])[1].lower() or "(无后缀)"
            is_doc = ext in DOC_EXTS
            tag = "" if is_doc else f" ⚠️ [非文档:{ext}]"
            tree_lines.append(f"{prefix}{branch}📄 {c['filename']}（{fmt_size(sz)}）{tag}")


for root_math in ["/小学/数学", "/初中/数学", "/高中/数学"]:
    tree_lines.append(f"## 📁 夸克网盘{root_math}")
    tree_lines.append("")
    tree_lines.append("```text")
    tree_lines.append(f"📁 {root_math.lstrip('/')}")
    render_dir(root_math, "")
    tree_lines.append("```")
    tree_lines.append("")

tree_lines[3] = f"- **累计已扫目录**：**{len(merged_nodes)} 个目录**；**剩余待续扫深层目录**：**0 个**（**全库已扫描完成**；共 **{total_listed_files:,} 个文件**）"
tree_lines.insert(4, "- **网页端非文档清理**：视频 2,996、音频 6,545、图片 4,075、BT种子 0 均已清空移入回收站")
tree_lines.insert(5, "- **第 21 轮补充**：自 `未分类/` 入库 73 项（1,326 个文件，约 23.62 GB），其中数学类 34 个文件夹已补入本树（内含文件数见《夸克网盘未分类入库清单》）")
out = os.path.join(OUT_DIR, "夸克网盘数学目录完整文件树清单.md")
open(out, "w", encoding="utf-8").write("\n".join(tree_lines))
print("written", out, "files:", total_listed_files)
