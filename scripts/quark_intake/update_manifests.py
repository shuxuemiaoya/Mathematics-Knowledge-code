#!/usr/bin/env python3
"""第 21 轮（未分类文档入库）后更新清单：总览 md/csv、入库清单 md/csv、规则说明 v1.1。"""
import json, os, sys, csv, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_intake_proposal import walk  # 复用缓存扫描统计

ROOT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-intake"
OUT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-organize/文件清单"

PROPS = [
    ("第21轮-A", ROOT + "/organize-o4Bage/proposal-intake1.json"),
    ("第21轮-B", ROOT + "/organize-8VkQFJ/proposal-intake2.json"),
]

rows = []
for batch, pf in PROPS:
    pr = json.load(open(pf, encoding="utf-8"))
    pid_to_path = {nf["plan_id"]: nf["path"] for nf in pr["new_folders"]}
    for op in pr["operations"]:
        dest = pid_to_path[op["to"]]
        for it in op["items"]:
            st = walk(it["fid"])
            rows.append({
                "batch": batch, "dest": dest, "name": it["origin_name"], "fid": it["fid"],
                "files": len(st["files"]), "size": st["size"],
            })
print("intake rows:", len(rows), "total files:", sum(r["files"] for r in rows), "size GB:", round(sum(r["size"] for r in rows) / 1e9, 2))
from collections import Counter
by_stage_subj = Counter((r["dest"].split("/")[0], r["dest"].split("/")[1]) for r in rows)
for k, v in sorted(by_stage_subj.items()):
    print(" ", k, v)
json.dump(rows, open(ROOT + "/intake-manifest-rows.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

# ---------- 1. 总览 CSV 追加 ----------
csv_path = os.path.join(OUT, "夸克网盘文件清单.csv")
with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
    reader = list(csv.reader(f))
header = reader[0]
data = [r for r in reader[1:] if r]
for r in rows:
    data.append([r["batch"], "夸克网盘/" + r["dest"], r["name"], "文件夹", "夸克网盘/未分类/" + r["name"], str(r["size"]), "已入库"])
with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(header)
    w.writerows(data)
print("csv rows:", len(data))

# ---------- 2. 总览 MD 更新 ----------
md_path = os.path.join(OUT, "夸克网盘文件清单.md")
md = open(md_path, encoding="utf-8").read()
now = time.strftime("%Y-%m-%d %H:%M")
md = md.replace("累计第 1–20 轮", "累计第 1–21 轮")
md = md.replace("**清单更新时间**：2026-12-18 00:57", f"**清单更新时间**：{now}")
md = md.replace("`小学/数学`、`初中/数学`、`高中/数学` 已**全库扫描完成**（累计 36,147 个目录、89,916 个文件；剩余待续扫 **0** 个目录）",
                "`小学/数学`、`初中/数学`、`高中/数学` 已**全库扫描完成**（累计 36,147 个目录、89,916 个文件；剩余待续扫 **0** 个目录）；`未分类/` 已完成 93 项全树扫描与两批文档入库（73 项入库、43 项留未分类）")
md = md.replace("- **跨科归位累计**：20 轮共归位 **7,268 项**（执行 0 失败）；另有 1,618 项因目标位置已有同名文件未编排、留在原位",
                "- **跨科归位累计**：20 轮共归位 **7,268 项**（执行 0 失败）；另有 1,618 项因目标位置已有同名文件未编排、留在原位\n- **未分类入库（第 21 轮）**：两批共入库 **73 项**（60 + 13，执行 0 失败），全部为纯文档类；`未分类/` 剩余 **43 项**（含非文档 23、无法分类 15、空/未扫到文档 5），明细见《夸克网盘未分类入库清单.md》")
md = md.replace("`夸克网盘文件清单.csv`（本总览的表格版）。", "`夸克网盘未分类入库清单.md`（第 21 轮入库明细）、`夸克网盘文件清单.csv`（本总览的表格版）。")
# 表二：插入第 21 轮统计
new_stat = "\n".join(f"| {st} | {sub} | {v} |" for (st, sub), v in sorted(by_stage_subj.items()))
md = md.replace("\n| **合计** | **7,268** |", "\n" + new_stat + "\n| **合计** | **7,341** |")
md = md.replace("| 第 20 轮 | 39 | 3 | 8 |\n| **合计** | **7,268** | — | **1,618** |",
                f"| 第 20 轮 | 39 | 3 | 8 |\n| 第 21 轮（未分类入库） | 73 | 55 | 0 |\n| **合计** | **7,341** | — | **1,618** |")
md = md.replace("4. 官方 CLI 不支持删除/去重，清理类清单仅作对照，需在夸克网盘 App 或网页端手动完成。",
                "4. 官方 CLI 不支持删除/去重，清理类清单仅作对照，需在夸克网盘 App 或网页端手动完成。\n5. 第 21 轮（未分类入库）执行规则 I1–I5：先全树扫描预检→确认→整夹移动入库；仅纯文档类（推广图片忽略）；学段/学科唯一且命中规则的入库，否则留 `未分类/`；入库后同步更新本清单。")
open(md_path, "w", encoding="utf-8").write(md)

# ---------- 3. 未分类入库清单 md/csv ----------
def fmt_sz(sz):
    if sz >= 1e9:
        return f"{sz/1e9:.2f} GB"
    if sz >= 1e6:
        return f"{sz/1e6:.2f} MB"
    if sz >= 1e3:
        return f"{sz/1e3:.1f} KB"
    return f"{sz} B"

inc_csv = os.path.join(OUT, "夸克网盘未分类入库清单.csv")
with open(inc_csv, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["批次", "目标路径", "名称", "文件数", "大小(字节)", "原位置", "状态"])
    for r in rows:
        w.writerow([r["batch"], "夸克网盘/" + r["dest"], r["name"], r["files"], r["size"], "夸克网盘/未分类/" + r["name"], "已入库"])

# 剩余未分类明细：来自最新 proposal-review.json（56 项中除去第 2 批已入库 13 项）
rev = json.load(open(ROOT + "/proposal-review/proposal-review.json", encoding="utf-8"))
moved2 = {r["fid"] for r in rows if r["batch"] == "第21轮-B"}
remain = [i for i in rev["items"] if i["fid"] not in moved2]
cats = {"non_doc": "含非文档（留未分类）", "unclassified": "无法分类（留未分类）", "empty": "空目录/未扫到文档（留未分类）"}
lines = [
    "# 夸克网盘未分类入库清单（第 21 轮）",
    "",
    f"- **更新时间**：{now}",
    f"- **入库总数**：**{len(rows)} 项**（第21轮-A 60 项 + 第21轮-B 13 项，执行 0 失败），合计 **{sum(r['files'] for r in rows):,} 个文件**，约 **{fmt_sz(sum(r['size'] for r in rows))}**",
    "- **入库规则**：先递归扫描预检（`browse --all` 逐目录）→ `file-organize check` 校验 → 执行 `apply` 整夹移动；仅纯文档类（`pdf/doc/docx/ppt/pptx/xls/xlsx/txt/...`，夹内推广图片如“打印5分一页还包邮.jpg”忽略）；学段、学科唯一命中且能映射到五层目录的入库，否则留 `未分类/`。",
    "- **可撤回**：夸克侧 30 天内可撤回（任务目录 `.work/quark-intake/organize-o4Bage`、`organize-8VkQFJ`）。",
    "",
    "## 一、入库明细",
    "",
    "| 批次 | 目标路径 | 名称 | 文件数 | 大小 |",
    "| :--- | :--- | :--- | ---: | ---: |",
]
for r in sorted(rows, key=lambda x: (x["dest"], x["name"])):
    lines.append(f"| {r['batch']} | `{r['dest']}` | {r['name'].replace('|', chr(92)+'|')} | {r['files']} | {fmt_sz(r['size'])} |")
lines += [
    "",
    "## 二、按目标目录汇总",
    "",
    "| 目标路径 | 入库项数 |",
    "| :--- | ---: |",
]
for dest, c in Counter(r["dest"] for r in rows).most_common():
    lines.append(f"| `{dest}` | {c} |")
lines += [
    "",
    "## 三、仍留在 `未分类/` 的条目（未入库，需人工处理）",
    "",
    f"共 **{len(remain)} 项**：含非文档 {sum(1 for i in remain if i['status']=='non_doc')} 项、无法分类 {sum(1 for i in remain if i['status']=='unclassified')} 项、空目录/未扫到文档 {sum(1 for i in remain if i['status']=='empty')} 项。",
    "",
    "| 名称 | 文件数 | 大小 | 原因 |",
    "| :--- | ---: | ---: | :--- |",
]
for i in sorted(remain, key=lambda x: -x["size"]):
    reason = (i["reason"] if i["status"] != "non_doc" else "含非文档：" + i["reason"].replace("含非文档 ", ""))[:80]
    lines.append(f"| {i['name'].replace('|', chr(92)+'|')} | {i['files']} | {fmt_sz(i['size'])} | {reason.replace('|', '/')} |")
open(os.path.join(OUT, "夸克网盘未分类入库清单.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("wrote 未分类入库清单, remain:", len(remain))
