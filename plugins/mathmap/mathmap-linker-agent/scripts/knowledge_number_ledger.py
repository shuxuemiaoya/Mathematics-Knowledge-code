"""Shared global display-number contract; stable KIDs remain authoritative."""
from __future__ import annotations

LEDGER = ".mathmap-linker/knowledge-number-ledger.json"


def validate_ledger(ledger):
    if not isinstance(ledger, dict) or ledger.get("version") != 1 or not isinstance(ledger.get("assignments"), dict):
        raise ValueError("无效的知识点编号台账")
    numbers = []
    for kid, item in ledger["assignments"].items():
        if not isinstance(kid, str) or not kid.startswith("K") or not isinstance(item, dict) or item.get("status") not in {"active", "retired"}:
            raise ValueError("知识点编号身份或状态无效")
        number = item.get("number")
        if number is None and item["status"] == "retired":
            continue
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError("知识点数字编号必须为正整数")
        numbers.append(number)
    following = ledger.get("next_number")
    if (isinstance(following, bool) or not isinstance(following, int)
            or following <= max(numbers, default=0) or len(numbers) != len(set(numbers))):
        raise ValueError("知识点编号重复或计数器失效")


def reserve_number(ledger, kid):
    item = ledger["assignments"].get(kid)
    if item is not None:
        if item["status"] == "retired":
            raise ValueError("已停用知识身份不能在普通导入中复活")
        return item["number"]
    number = ledger["next_number"]
    ledger["assignments"][kid] = {"number": number, "status": "active"}
    ledger["next_number"] = number + 1
    return number
