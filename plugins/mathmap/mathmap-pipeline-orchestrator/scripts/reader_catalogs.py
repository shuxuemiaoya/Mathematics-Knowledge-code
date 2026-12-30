"""Reader indexes for direct-summary vaults. Only use units in the series catalog."""
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote
import re


PAGES = ("知识点清单", "总结性知识清单", "讲解性知识清单", "小提示清单", "问题袋清单")


def navigation(current):
    return " · ".join(f"[{name}]({name}.md)" for name in PAGES if name != current)


def _table(headers, rows):
    return ["| " + " | ".join(headers) + " |", "|" + " --- |" * len(headers),
            *["| " + " | ".join(row) + " |" for row in rows], ""]


def _path(raw, output):
    return raw.removeprefix("[[").removesuffix("]]").split("|")[0].removeprefix(output + "/")


def _cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def _book_order(name):
    grade = re.search(r"([一二三四五六七八九])年级([上下])", name)
    if grade:
        return (2, "一二三四五六七八九".index(grade[1]), grade[2], name)
    volume = re.search(r"第([一二三四五六七八九])册", name)
    if volume:
        return (1, int("选择性" in name), "一二三四五六七八九".index(volume[1]), name)
    return (0, 0, 0, name)


def _contents(groups):
    links = [f"[{name}](#{quote(name)})" for name in sorted(groups, key=_book_order)]
    return [" · ".join(links[i:i+4]) + "\n" for i in range(0, len(links), 4)]


def render(outputs, items, output, link, positions, series, cited_by):
    by_path = {r["rel_path"]: r for r in items}
    units, by_kid = {}, defaultdict(list)
    for table, records in enumerate(series, 2):
        for i, rec in enumerate(records, 1):
            rel = rec["rel"]
            name = rec["title"]
            if name == "小结":
                name = Path(rel).parent.name + " · 小结"
            units[rel] = (rec["system"], f"表{table}·{i} " + name)
            for kid in rec["kids"]:
                by_kid[kid].append(rel)

    def ref(path, label=None):
        text = label or by_path[path]["title"]
        return link(text.replace("[", "\\[").replace("]", "\\]"), path)

    def lesson(path, system=True):
        book, name = units[path]
        return ref(path, (book + " · " if system else "") + name)

    def kref(path):
        r = by_path[path]
        num = r.get("knowledge_number")
        return ref(path, (f"K#{num} " if num is not None else "") + r["title"])

    def locations(path, system=True):
        paths = by_kid[by_path[path]["id"]]
        return "、".join(lesson(p, system) for p in paths) or "未列入知识点清单"

    def save(title, body):
        outputs[title + ".md"] = "\n".join(["# " + title, "", navigation(title), "", *body]).rstrip() + "\n"

    summary_paths = list(positions)
    summary_paths.extend(p for p, r in by_path.items()
                         if r["category"] == "总结性知识点" and p not in positions)
    active, waiting, reverse = [], [], defaultdict(list)
    books = {p[0] for p in positions.values()}
    for i, path in enumerate(summary_paths, 1):
        r = by_path[path]
        targets = list(dict.fromkeys(_path(t, output) for t in r["targets"]))
        book, chapter = positions.get(path, ("", ""))
        if len(books) > 1 and book:
            chapter = by_path[book]["title"] + " · " + chapter
        info = (str(i), ref(path), _cell(chapter or "、".join(r["sources"]) or "—"))
        if not targets:
            waiting.append(info)
            continue
        routes = []
        for target in targets:
            if by_path.get(target, {}).get("category") != "讲解性知识点":
                raise ValueError(f"总结卡的讲解目标无效 {path} → {target}")
            reverse[target].append(path)
            routes.append(kref(target) + " → " + locations(target))
        active.append((*info, "<br>".join(routes)))

    count = sum(map(len, reverse.values()))
    how = "表2·1 表示《知识点清单》表 2 第 1 行。表 2 收录正课，表 3 收录建模、拓展和小结。点击单元名可直接阅读。"
    heading = "原书序号" if len(books) == 1 and len(positions) == len(summary_paths) else "序号"
    columns = [heading, "总结性知识点", "所属章节"]
    save("总结性知识清单", [
        f"共 **{len(summary_paths)}** 张。已直接关联 **{len(active)}** 张，"
        f"[待补讲解](#待补讲解) **{len(waiting)}** 张。", "",
        "[已关联讲解](#已关联讲解) · [单独查看待补清单](清单/待补讲解性知识点的总结卡.md)", "",
        "## 待补讲解", "",
        f"以下 {len(waiting)} 张尚未直接关联讲解性知识点，暂不挂入知识串联和画布。"
        "补齐讲解并逐条核对后再链接。章节仅用于定位原书。", "",
        *_table(columns, waiting),
        "## 已关联讲解", "",
        f"以下 {len(active)} 张直接对应 {len(reverse)} 个讲解性知识点，共 {count} 条关系。"
        "每行按讲解分别列出通往教材单元的路径。", "", how, "",
        *_table([*columns, "直接关联的讲解 → 知识串联"], active),
    ])

    explanations = sorted((r for r in items if r["category"] == "讲解性知识点"),
                          key=lambda r: (r.get("knowledge_number") is None,
                                         r.get("knowledge_number") or 0, r["title"]))
    groups = defaultdict(list)
    linked = 0
    for r in explanations:
        path = r["rel_path"]
        lessons = by_kid[r["id"]]
        linked += bool(lessons)
        systems = list(dict.fromkeys(units[p][0] for p in lessons))
        group = "、".join(systems) or "未列入知识点清单"
        summaries = "、".join(ref(p) for p in reverse.get(path, []))
        groups[group].append((kref(path), locations(path, len(systems) > 1), summaries or "暂无"))
    body = [f"共 **{len(explanations)}** 个讲解性知识点，其中 **{linked}** 个已列入知识串联，"
            f"**{len(explanations)-linked}** 个未列入。已有 **{len(reverse)}** 个直接关联总结卡。", "",
            "按《知识点清单》表 4 的 K 号反查教材单元。只列正式单元，不重复计入讲解片段。", "", how, ""]
    body.extend(_contents(groups))
    for name in sorted(groups, key=_book_order):
        rows = groups[name]
        body += ["## " + name, "", f"共 {len(rows)} 个讲解性知识点。", "",
                 *_table(["讲解性知识点", "对应知识串联", "直接关联的总结卡"], rows)]
    save("讲解性知识清单", body)

    for category in ("小提示", "问题袋"):
        sources = defaultdict(list)
        for r in items:
            if r["category"] != category:
                continue
            path = r["rel_path"]
            hosts = []
            for raw in r["hosts"]:
                p = _path(raw, output)
                kind = by_path.get(p, {}).get("category")
                if kind == "讲解性知识点":
                    hosts.append(kref(p))
                elif kind == "总结性知识点":
                    hosts.append("总结 · " + ref(p))
            refs = dict.fromkeys(_path(raw, output) for raw in cited_by.get(path, []))
            lessons = [lesson(p) for p in refs if p in units]
            source = "、".join(r["sources"]) or "来源未标明"
            sources[source].append((ref(path), "、".join(dict.fromkeys(hosts)) or "未标注",
                                    "、".join(lessons) or "—"))
        n = sum(map(len, sources.values()))
        body = [f"共 **{n}** 张，按来源分组。关联知识取自卡片属性，引用单元只列直接引用本卡的正式知识串联。"
                "未标注关联知识时，保留原有单元入口。", ""]
        missing = sum(row[1:] == ("未标注", "—") for rows in sources.values() for row in rows)
        if missing:
            body += [f"其中 {missing} 张既未标注关联知识，也没有正式单元的直接引用记录。", ""]
        body.extend(_contents(sources))
        for source in sorted(sources, key=_book_order):
            rows = sources[source]
            body += ["## " + source, "", f"共 {len(rows)} 张。", "",
                     *_table([category, "关联知识", "引用本卡的知识串联"], rows)]
        save(category + "清单", body)

    hub = "知识库总清单.md"
    section = ["## 常用清单", "", navigation(""), "",
               f"[待补讲解的总结卡](总结性知识清单.md#待补讲解) · {len(waiting)} 张", ""]
    outputs[hub] = outputs[hub].replace("## 分清单导航", "\n".join(section) + "\n## 分清单导航", 1)
