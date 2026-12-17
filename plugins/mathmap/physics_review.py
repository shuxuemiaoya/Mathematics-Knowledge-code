"""Validate discipline-specific claims before the common textbook materializer runs."""
from __future__ import annotations

from subject_profiles import subject_profile


def require_text(record: dict, keys: tuple[str, ...], label: str) -> None:
    for key in keys:
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(f"{label} 缺少 {key}")


def review_physics(review: dict, bodies: dict[str, str], concepts: dict, book: dict) -> dict:
    cards = review.get("cards", [])
    formulas = review.get("formulas", {})
    if not isinstance(cards, list) or not isinstance(formulas, dict):
        raise ValueError("物理审核资料需要 cards 列表和 formulas 对象")
    formula_ids = {local_id for local_id, record in concepts.items() if record["subtype"] == "formula"}
    if set(formulas) != formula_ids:
        raise ValueError(f"每张物理公式卡需要独立审核，缺少 {sorted(formula_ids - formulas.keys())}")
    for local_id, formula in formulas.items():
        require_text(formula, ("nature", "conditions", "quantities"), local_id)
        if formula["nature"] not in {"定义式", "物理定律", "模型推导式", "近似式", "单位换算", "物理常量"}:
            raise ValueError(f"{local_id} 的公式性质无效")

    seen = set(concepts) | set(bodies)
    kinds = subject_profile("physics")["derived_atoms"]
    pages = book.get("source_scope", {}).get("printed_pages")
    for card in cards:
        require_text(card, ("local_id", "kind", "title", "knowledge_local_id", "excerpt", "body"), "物理卡片")
        local_id = card["local_id"]
        kind = card["kind"]
        if kind not in kinds or local_id in seen or not local_id.startswith("L" + kinds[kind]["id_prefix"] + "_"):
            raise ValueError(f"物理卡片类型或局部编号无效: {local_id}")
        seen.add(local_id)
        if card["excerpt"] not in bodies.get(card["knowledge_local_id"], ""):
            raise ValueError(f"{local_id} 的原文证据未出现在所属知识点")
        page = card.get("page")
        if type(page) is not int or page < 1 or (pages and not pages[0] <= page <= pages[1]):
            raise ValueError(f"{local_id} 缺少有效教材页码")
        if kind == "model":
            require_text(card, ("system", "reference_frame", "assumptions", "limits"), local_id)
        else:
            require_text(card, ("purpose", "apparatus", "measurement", "processing", "uncertainty", "conclusion"), local_id)
            if card.get("data_origin") not in {"textbook", "measured", "simulated", "blank"}:
                raise ValueError(f"{local_id} 缺少合法数据来源")
            if card["data_origin"] != "blank":
                require_text(card, ("data_reference",), local_id)
            for graph in card.get("graphs", []):
                require_text(graph, ("x", "x_unit", "y", "y_unit", "meaning"), local_id)
    return {"cards": cards, "formulas": formulas}


def physics_card_body(card: dict) -> str:
    if card["kind"] == "model":
        keys = (("研究对象", "system"), ("参考系", "reference_frame"), ("模型假设", "assumptions"), ("适用边界", "limits"))
    else:
        keys = (("实验目的", "purpose"), ("器材", "apparatus"), ("测量", "measurement"),
                ("数据处理", "processing"), ("误差", "uncertainty"), ("结论", "conclusion"))
    parts = [card["body"].strip(), *(f"**{label}**　{card[key]}" for label, key in keys)]
    if card["kind"] == "experiment":
        origins = {"textbook": "教材数据", "measured": "实测数据", "simulated": "模拟数据", "blank": "教材提供空白记录表"}
        parts.append(f"**数据来源**　{origins[card['data_origin']]}。{card.get('data_reference', '')}")
        for graph in card.get("graphs", []):
            parts.append(f"**图表**　横轴 {graph['x']}（{graph['x_unit']}），纵轴 {graph['y']}（{graph['y_unit']}）。{graph['meaning']}")
    return "\n\n".join(parts)
