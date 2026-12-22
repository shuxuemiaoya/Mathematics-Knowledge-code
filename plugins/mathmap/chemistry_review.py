"""Validate and render chemistry discipline-specific atoms before materialization."""
from __future__ import annotations

from subject_profiles import subject_profile

FORMULA_NATURES = {
    "定义式",
    "化学定律",
    "化学方程式",
    "离子方程式",
    "热化学方程式",
    "电极反应式",
    "换算关系",
    "化学常量",
}
EQUATION_TYPES = {
    "普通化学方程式",
    "离子方程式",
    "热化学方程式",
    "电极反应式",
    "可逆反应方程式",
}
DATA_ORIGINS = {
    "textbook": "教材数据",
    "measured": "实测数据",
    "simulated": "模拟数据",
    "blank": "教材提供空白记录表",
}


def require_text(record: dict, keys: tuple[str, ...], label: str) -> None:
    for key in keys:
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(f"{label} 缺少 {key}")


def review_chemistry(review: dict, bodies: dict[str, str], concepts: dict, book: dict) -> dict:
    cards = review.get("cards", [])
    formulas = review.get("formulas", {})
    if not isinstance(cards, list) or not isinstance(formulas, dict):
        raise ValueError("化学审核资料需要 cards 列表和 formulas 对象")
    formula_ids = {local_id for local_id, record in concepts.items() if record["subtype"] == "formula"}
    if set(formulas) != formula_ids:
        raise ValueError(f"每张化学公式卡需要独立审核，缺少 {sorted(formula_ids - formulas.keys())}")
    for local_id, formula in formulas.items():
        require_text(formula, ("nature", "conditions", "quantities"), local_id)
        if formula["nature"] not in FORMULA_NATURES:
            raise ValueError(f"{local_id} 的公式性质无效")

    seen = set(concepts) | set(bodies)
    kinds = subject_profile("chemistry")["derived_atoms"]
    pages = book.get("source_scope", {}).get("printed_pages")
    for card in cards:
        require_text(card, ("local_id", "kind", "title", "knowledge_local_id", "excerpt", "body"), "化学卡片")
        local_id = card["local_id"]
        kind = card["kind"]
        if kind not in kinds or local_id in seen or not local_id.startswith("L" + kinds[kind]["id_prefix"] + "_"):
            raise ValueError(f"化学卡片类型或局部编号无效: {local_id}")
        seen.add(local_id)
        if card["excerpt"] not in bodies.get(card["knowledge_local_id"], ""):
            raise ValueError(f"{local_id} 的原文证据未出现在所属知识点")
        page = card.get("page")
        if type(page) is not int or page < 1 or (pages and not pages[0] <= page <= pages[1]):
            raise ValueError(f"{local_id} 缺少有效教材页码")
        if kind == "reaction":
            require_text(
                card,
                ("equation", "equation_type", "reactants", "products", "conditions", "phenomenon", "scope"),
                local_id,
            )
            if card["equation_type"] not in EQUATION_TYPES:
                raise ValueError(f"{local_id} 的方程式类型无效")
            if "balanced" in card and type(card["balanced"]) is not bool:
                raise ValueError(f"{local_id} 的配平标记必须为布尔值")
            if card.get("balanced") is False:
                require_text(card, ("unbalanced_note",), local_id)
        else:
            require_text(
                card,
                ("purpose", "reagents_and_apparatus", "procedure", "phenomenon", "conclusion", "safety_and_conditions"),
                local_id,
            )
            if card.get("data_origin") not in DATA_ORIGINS:
                raise ValueError(f"{local_id} 缺少合法数据来源")
            if card["data_origin"] != "blank":
                require_text(card, ("data_reference",), local_id)
    return {"cards": cards, "formulas": formulas}


def chemistry_card_body(card: dict) -> str:
    if card["kind"] == "reaction":
        keys = (
            ("反应式", "equation"),
            ("方程式类型", "equation_type"),
            ("反应物", "reactants"),
            ("生成物", "products"),
            ("反应条件", "conditions"),
            ("现象与特征", "phenomenon"),
            ("适用范围", "scope"),
        )
    else:
        keys = (
            ("实验目的", "purpose"),
            ("试剂与装置", "reagents_and_apparatus"),
            ("实验步骤", "procedure"),
            ("实验现象", "phenomenon"),
            ("实验结论", "conclusion"),
            ("安全与条件", "safety_and_conditions"),
        )
    parts = [card["body"].strip(), *(f"**{label}**　{card[key]}" for label, key in keys)]
    if card["kind"] == "reaction" and card.get("balanced") is False:
        parts.append(f"**配平说明**　{card['unbalanced_note']}")
    if card["kind"] == "experiment":
        parts.append(f"**数据来源**　{DATA_ORIGINS[card['data_origin']]}。{card.get('data_reference', '')}")
    parts.append(f"**原文依据**　第 {card['page']} 页：{card['excerpt']}")
    return "\n\n".join(parts)
