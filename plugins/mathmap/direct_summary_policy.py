"""Opt-in policy for a vault using direct, reviewed summaries instead of focus cards."""
import json
from pathlib import Path


def enabled(path):
    root = Path(path).resolve()
    for parent in (root, *root.parents):
        marker = parent / ".kg-vault.json"
        if marker.is_file():
            return json.loads(marker.read_text(encoding="utf-8")).get("direct_summaries_only") is True
    return False


def embeds(index, kid):
    """Return None for legacy nodes. An empty list means link only."""
    if not enabled(index.mathmap_root):
        return None
    rel = index.id_to_rel.get(kid)
    if not rel:
        return []
    # Already existing elementary-school focus cards are read-only.
    old = index.focus_ownership.get(kid) or {}
    if old.get("path") and (index.vault / old["path"]).is_file():
        return None
    from canvas_core import get_yaml_map
    def props(key):
        return get_yaml_map((index.mathmap_root / key).read_text(encoding="utf-8"))
    result = []
    for link in props(rel).get("来源总结", []):
        target = link[2:-2].split("|")[0].removeprefix(index.output_dir + "/")
        if target not in index.md_rels or not target.startswith("总结性知识点/"):
            continue
        card = props(target)
        if card.get("link_status") == "pending":
            continue
        if "[[" + index.output_dir + "/" + rel + "]]" in card.get("summarizes", []):
            result.append({"rel": target, "kind": "summary_knowledge", "id": card["id"]})
    return result


def _book_positions(items, root):
    """Retain chapter context and summary order from the flat book indexes."""
    from urllib.parse import unquote
    positions = {}
    for book, item in sorted(items.items()):
        if item.get("kind") != "book_index" or item["category"] != "组织层":
            continue
        chapter = ""
        for line in (root / book).read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                chapter = line[3:].strip()
            elif line.startswith("![](../") and line.endswith(".md)"):
                path = unquote(line[7:-1])
                if items.get(path, {}).get("category") == "总结性知识点":
                    positions.setdefault(path, (book, chapter))
    return positions


def summary_catalogs(outputs, items, output, link, root):
    """Separate direct matches from gaps and retain access to supplementary lessons."""
    import re
    items = {r["rel_path"]: r for r in items}
    positions = _book_positions(items, root)
    rows = dict.fromkeys(positions)
    rows.update((p, None) for p, r in items.items() if r["category"] == "总结性知识点")
    waiting = "待补讲解性知识点的总结卡.md"
    active = "总结性知识点与缺口清单.md"

    def ref(path, title=None):
        label = title or items[path]["title"]
        return link(label.replace("[", "\\[").replace("]", "\\]"), "../" + path)

    main, hold, relations = [], [], []
    units_only = 0
    for i, path in enumerate(rows, 1):
        row = items[path]
        targets = [v[2:-2].split("|")[0].removeprefix(output + "/") for v in row.get("targets", [])]
        targets = [t for t in targets if items.get(t, {}).get("category") == "讲解性知识点"]
        prefix = f"| {i} | {ref(path)} | "
        if not targets:
            book, chapter = positions.get(path, ("", ""))
            context = chapter or "、".join(row["sources"]) or "—"
            hold.append(prefix + context.replace("|", "\\|") + " |")
            continue
        relations.extend(targets)
        links = "；".join(map(ref, targets))
        series = [items[t].get("series_links", []) for t in targets]
        units = dict.fromkeys(u for group in series for u in group if u.endswith("（学习单元）.md"))
        if units:
            if all(group and all(u in units for u in group) for group in series):
                units_only += 1
            labels = []
            for u in units:
                name = Path(u).stem.removesuffix("（学习单元）")
                if name == "小结":
                    name = Path(u).parent.name + " · 小结"
                labels.append(ref(u, name))
            links += "<br>学习单元 · " + "、".join(labels)
        main.append(prefix + links + " |")

    note = (f"共 {len(rows)} 张总结卡，其中 {len(main)} 张直接对应 {len(set(relations))} 个讲解性知识点，"
            f"共 {len(relations)} 条直接关系。另有 [{len(hold)} 张待补讲解]({waiting})。")
    if units_only:
        note += f"\n\n其中 {units_only} 张的直接讲解全部位于教材拓展或小结，可从表中「学习单元」进入。"
    outputs["清单/" + active] = "\n".join([
        "# 总结性知识点与讲解对照", "", note, "",
        "| 序号 | 总结卡 | 直接对应的讲解 |", "| ---: | --- | --- |", *main, ""])
    back = f"[返回直接对应表]({active})"
    books = {book for book, _ in positions.values()}
    single = len(books) == 1 and len(positions) == len(rows)
    intro = "共"
    if single:
        book = next(iter(books))
        back += " · " + ref(book, "按原书顺序阅读")
        sources = items[book].get("sources", [])
        if len(sources) == 1:
            intro = re.sub(r"^(\d{4})版《(.+)》$", r"《\1 版\2》", sources[0]) + "中有"
    header = "| 原书序号 | 总结卡 | 所属章节 |" if single else "| 序号 | 总结卡 | 所属章节或来源 |"
    outputs["清单/" + waiting] = "\n".join([
        "# 待补讲解性知识点的总结卡", "",
        f"{intro} {len(hold)} 张总结卡暂未找到直接讲解。保留原书位置，待补齐讲解后逐条复核。",
        "", back, "", header, "| ---: | --- | --- |", *hold, ""])
    overview = "知识库总清单.md"
    if overview in outputs:
        outputs[overview] = outputs[overview].replace(
            f"{len(rows)} / 缺口 {len(hold)}", f"{len(main)} 直接对应 / [{len(hold)} 待补](清单/{waiting})")
