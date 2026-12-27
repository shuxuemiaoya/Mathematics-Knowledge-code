#!/usr/bin/env python3
"""未分类入库预检：扫描缓存 → 文档过滤 → 分类（插件分类引擎 + 本库五层规则）→ 生成入库提案（不执行）。

用法: python3 build_intake_proposal.py [--json]
输出: .work/quark-intake/proposal-review.json + 未分类入库提案.md / .csv
"""
import json, os, re, sys, time
from collections import defaultdict, Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugins/materials-acquisition/pan-materials-organizer"
sys.path.insert(0, str(PLUGIN / "skills/quark-pan-organizer/scripts"))
import classifier_engine as ce  # noqa: E402

ROOT = "/Users/oven/Documents/Mathematics-Knowledge-code/.work/quark-intake"
DIRS = ROOT + "/dirs"
OUT = os.path.join(ROOT, "proposal-review")

DOC_EXTS = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".txt", ".md", ".rtf",
            ".wps", ".epub", ".caj", ".ofd", ".tex", ".pages", ".key", ".numbers"}
IMG_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
PROMO_RE = re.compile(r"打印|包邮|加群|走丢|下单|免费资料|关注|领取|更新不断")

STAGE_PATTERNS = [
    ("高中", r"高中|高考|高一|高二|高三|选必|选择性必修|必修"),
    ("初中", r"初中|中考|七年级|八年级|九年级|初一|初二|初三|[七八九]~[七八九]|[七八九]年级|[7-9]年级|[七八九][上下]|[7-9][上下]"),
    ("小学", r"小学|小升初|[一二三四五六]年级|[1-6]年级|[1-6][上下]|[1-6]-[1-6]年级|[3-6]年级"),
]
SUBJ_PATTERNS = [
    ("语文", r"语文"),
    ("英语", r"英语|外语"),
    ("物理", r"物理"),
    ("化学", r"化学|化竞"),
    ("生物", r"生物"),
    ("道德与法治", r"道德与法治|道法"),
    ("思想政治", r"思想政治|政治"),
    ("历史", r"历史"),
    ("地理", r"地理"),
    ("数学", r"数学|函数|几何|不等式|圆锥曲线|导数|数列|概率|向量|集合|解析几何|立体几何|方程"),
]
MATH_SIG = re.compile(r"函数|几何|不等式|圆锥曲线|导数|数列|概率|向量|集合|解析几何|立体几何|方程")
FALSE_POS_RE = re.compile(r"数学|函数|几何|方程|导数|三角|概率|数列|圆锥曲线|向量|不等式|立体几何|解析几何|物理背景|建模")

# 品牌：优先更具体的系列品牌，别名参考 classifier_engine.BRANDS
BRAND_PRIORITY = [
    ("一遍过", ["一遍过"]),
    ("必刷题", ["必刷题", "理想树", "必刷卷"]),
    ("53", ["53", "5·3", "5年高考3年模拟", "五年高考三年模拟", "五三", "曲一线"]),
    ("万唯", ["万唯"]),
    ("一本", ["一本"]),
    ("王朝霞", ["王朝霞"]),
    ("教材帮", ["教材帮"]),
    ("金考卷", ["金考卷", "特快专递", "试题调研"]),
    ("四清导航", ["四清导航"]),
    ("万向思维", ["万向思维"]),
    ("天星教育", ["天星教育", "天星"]),
    ("优化设计", ["优化设计"]),
    ("步步高", ["步步高"]),
    ("金版教程", ["金版教程"]),
    ("天利38套", ["天利38套"]),
    ("薛金星", ["薛金星"]),
    ("王后雄", ["王后雄"]),
    ("腾远", ["腾远"]),
    ("蝶变", ["蝶变"]),
    ("经纶学霸", ["经纶学霸"]),
    ("勤学早", ["勤学早"]),
    ("启东中学作业本", ["启东中学作业本"]),
    ("教材全解", ["教材全解"]),
    ("举一反三", ["举一反三"]),
    ("PASS绿卡", ["PASS绿卡", "绿卡"]),
    ("一飞冲天", ["一飞冲天"]),
    ("荣德基", ["荣德基"]),
    ("挑战压轴题", ["挑战压轴题"]),
    ("百题大过关", ["百题大过关"]),
    ("小题狂做", ["小题狂做"]),
    ("全品", ["全品"]),
    ("高考帮", ["高考帮"]),
    ("解题觉醒", ["解题觉醒"]),
    ("一数", ["一数"]),
    ("中小学智慧平台题", ["中小学智慧平台题"]),
    ("春雨教育", ["春雨教育"]),
]


def key(fid):
    return fid.replace("|", "_").replace("/", "_").replace(":", "_").replace("~", "_")[:64]


def load_dir(fid):
    p = f"{DIRS}/{key(fid)}.json"
    if not os.path.exists(p):
        return None
    d = json.load(open(p))
    return None if d == "__FAIL__" else d


def walk(tid):
    """返回该顶层文件夹的统计：文件列表/非文档/子目录数/total size（用已缓存 BFS 结果）。"""
    files, non_doc, seen = [], [], set()
    stack = [tid]
    dirs = 0
    while stack:
        f = stack.pop()
        if f in seen:
            continue
        seen.add(f)
        rows = load_dir(f)
        if rows is None:
            continue
        dirs += 1
        for r in rows:
            if str(r.get("file_type")) == "0":
                stack.append(r["fid"])
            else:
                name = r["filename"]
                ext = os.path.splitext(name)[1].lower()
                files.append((name, ext, r.get("size") or 0))
                if ext not in DOC_EXTS and not (ext in IMG_EXTS and PROMO_RE.search(name)):
                    # 推广类图片（如“打印5分一页还包邮.jpg”）属夹内广告图，忽略不计
                    non_doc.append((name, ext, r.get("size") or 0))
    return {"files": files, "non_doc": non_doc, "dirs": dirs,
            "size": sum(x[2] for x in files)}


def detect_stage(name):
    hits = [s for s, pat in STAGE_PATTERNS if re.search(pat, name)]
    return hits[0] if len(hits) == 1 else ("|".join(hits) if hits else None)


def detect_subject(stage, name):
    hits = []
    for subj, pat in SUBJ_PATTERNS:
        if re.search(pat, name):
            if subj == "思想政治" and stage == "初中":
                subj = "道德与法治"
            elif subj == "道德与法治" and stage == "高中":
                subj = "思想政治"
            if subj not in hits:
                hits.append(subj)
    if len(hits) == 1:
        return hits[0]
    if not hits and MATH_SIG.search(name) and not FALSE_POS_RE.search(name.replace("数学", "")):
        # 仅数学特征词（函数/几何/不等式…）而无其他学科词
        return "数学"
    return None


def detect_brand(name):
    for brand, aliases in BRAND_PRIORITY:
        for a in aliases:
            if a == "53":
                if re.search(r"(?<![0-9])53(?![0-9])|5·3|5年高考3年模拟|五年高考三年模拟|五三|曲一线", name):
                    return brand
            elif a == "一数":
                if re.search(r"一数(?!学)", name):
                    return brand
            elif a == "一本":
                if re.search(r"一本(?!通)", name):
                    return brand
            elif a == "举一反三":
                if re.search(r"举一反三(?!系列)", name):
                    return brand
            elif a.lower() in name.lower():
                return brand
    return None


def classify(name):
    """返回 (category, target_path, reason)。category: ingest / non_doc / unclassified / empty"""
    stage = detect_stage(name)
    if not stage:
        return "unclassified", None, "无法判定学段"
    if "|" in stage:
        return "unclassified", None, f"学段冲突：{stage}"
    subj = detect_subject(stage, name)
    if not subj:
        # 说明是多学科或完全无学科线索
        hits = []
        for s, pat in SUBJ_PATTERNS:
            if re.search(pat, name) and s not in hits:
                hits.append(s)
        return "unclassified", None, ("多学科：" + "/".join(hits)) if len(hits) > 1 else "未命中学科关键词"

    if subj == "科学":
        return "ingest", f"其他/科学/{stage}", ""

    brand = detect_brand(name)

    # 模块
    if re.search(r"电子课本|课本注释|【可替代课本】", name) or ("课本" in name and "笔记" not in name and "讲解" not in name):
        module = "课本"
    elif re.search(r"同步", name):
        module = "课堂同步"
    elif re.search(r"大一轮|一轮|二轮|三轮|总复习|冲刺|高考调研|中考|高考", name):
        module = "总复习"
    else:
        module = "课堂同步"

    if module == "课本":
        return "ingest", f"{stage}/{subj}/课本", ""

    # 子类
    if brand:
        if ce.needs_jiaofu_title(name):
            return "unclassified", None, "仅有品牌或合集名，需按子项核实具体教辅书名"
        sub = "教辅"
    elif re.search(r"讲义|课件|教案|教学设计|课堂笔记|知识点|笔记|讲练", name):
        sub = "讲义"
    elif re.search(r"压轴|专项|专练|专题|模型|微专题|不等式|突破|秒杀|大招|几何模型", name) and not re.search(r"卷|试卷|真题|联考|月考", name):
        sub = "专题"
    elif re.search(r"试卷|真题|联考|月考|开学考|期中|期末|模拟卷|摸底|诊断|活页卷|上分卷|分类训练|分类汇编|汇编|押题卷|测试卷|单元卷|自测卷|学情", name):
        sub = "试卷"
    elif re.search(r"考点|解题", name):
        sub = "专题"
    else:
        sub = "其他"
    return "ingest", f"{stage}/{subj}/{module}/{sub}", f"brand={brand or '-'}"


def validate_intake_proposal(proposal):
    """未分类整夹入库使用从根开始的目标路径，缓存方案也须重新核对最终书夹名。"""
    destinations = {}
    for folder in proposal["new_folders"]:
        path = folder["path"]
        if str(folder["parent_fid"]) != "0":
            raise ValueError(f"无法从入库方案确认目标完整路径，请重新生成预检：{path}")
        parts = path.strip("/").split("/")
        if "教辅" in parts[:-1]:
            raise ValueError(f"整夹入库的目标父路径应止于教辅，请重新生成预检：{path}")
        destinations[folder["plan_id"]] = path
    for move in proposal["operations"]:
        path = destinations.get(move["to"])
        if path is None:
            raise ValueError("无法核实入库目标路径，请重新生成预检")
        if path.rstrip("/").split("/")[-1] == "教辅":
            for item in move["items"]:
                name = item.get("new_name") or item["origin_name"]
                if ce.needs_jiaofu_title(name):
                    raise ValueError(f"缺少具体教辅书名，请按子项重新预检：{path}/{name}")


def main():
    top = json.load(open(ROOT + "/top.json"))
    items = []
    for t in top:
        st = walk(t["fid"])
        cat, dst, reason = classify(t["filename"])
        nfiles = len(st["files"])
        if nfiles == 0:
            cat_v, reason_v = "empty", "未扫到文档文件（空文件夹或超出扫描深度）"
        elif st["non_doc"]:
            cat_v, reason_v = "non_doc", f"含非文档 {len(st['non_doc'])} 个：" + ", ".join(
                f"{n}[{e or '无扩展名'}]" for n, e, _ in st["non_doc"][:3]) + ("…" if len(st["non_doc"]) > 3 else "")
        elif cat != "ingest":
            cat_v, reason_v = cat, reason
        else:
            cat_v, reason_v = "ingest", reason
        items.append({
            "name": t["filename"], "fid": t["fid"],
            "files": nfiles, "non_doc": len(st["non_doc"]), "dirs": st["dirs"], "size": st["size"],
            "status": cat_v, "dest": dst if cat_v == "ingest" else None, "reason": reason_v,
            "exts": dict(Counter(e or "(无扩展名)" for _, e, _ in st["files"]).most_common(5)),
        })

    # 汇总
    summary = Counter(i["status"] for i in items)
    by_dest = defaultdict(list)
    for i in items:
        if i["status"] == "ingest":
            by_dest[i["dest"]].append(i)
    print("items", len(items), dict(summary))
    for s in ("ingest", "non_doc", "unclassified", "empty"):
        sub = [i for i in items if i["status"] == s]
        print(f"\n=== {s} ({len(sub)}) ===")
        for i in sorted(sub, key=lambda x: -x["size"]):
            print(f"  {i['files']:4}f {i['size']/1e6:8.1f}MB -> {i['dest'] or '-':32} | {i['name'][:50]} | {i['reason'][:60]}")

    os.makedirs(OUT, exist_ok=True)
    json.dump({"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "summary": dict(summary),
               "items": items}, open(OUT + "/proposal-review.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return items, summary


if __name__ == "__main__":
    main()
