"""Book-local display numbers, independent of source and semantic identity."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

LEGACY_POLICY = "per-folder-sequence-category-code"
NAMED_POLICY = "title-stable-number"
POLICIES = {LEGACY_POLICY, NAMED_POLICY}


def knowledge_filename(title: str, number: int) -> str:
    title = unicodedata.normalize("NFKC", title).strip()
    title = re.sub(r'[\x00-\x1f<>:"/\\|?*#]+', "-", title)
    title = re.sub(r"\s+", " ", title).strip(". -") or "知识点"
    # Leave room for the number and extension on byte-limited filesystems.
    while len(title.encode("utf-8")) > 180:
        title = title[:-1]
    return f"{title.rstrip('. -')}--{number:06d}.md"


def validate_ledger(ledger: Any) -> None:
    if not isinstance(ledger, dict) or ledger.get("version") != 1 or not isinstance(ledger.get("by_key"), dict):
        raise ValueError("Invalid knowledge_numbering ledger")
    values = list(ledger["by_key"].values())
    if any(not isinstance(k, str) or not k for k in ledger["by_key"]):
        raise ValueError("Invalid knowledge numbering key")
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in values) or len(set(values)) != len(values):
        raise ValueError("Knowledge numbers must be unique positive integers")
    following = ledger.get("next_number")
    if isinstance(following, bool) or not isinstance(following, int) or following <= max(values, default=0):
        raise ValueError("Knowledge numbering counter must exceed every reserved number")


def merge_ledgers(*ledgers: dict[str, Any] | None) -> dict[str, Any]:
    result: dict[str, Any] = {"version": 1, "next_number": 1, "by_key": {}}
    for ledger in ledgers:
        if ledger is None:
            continue
        validate_ledger(ledger)
        for key, number in ledger["by_key"].items():
            if key in result["by_key"] and result["by_key"][key] != number:
                raise ValueError("Conflicting knowledge numbering ledgers")
            result["by_key"][key] = number
        result["next_number"] = max(result["next_number"], ledger["next_number"])
    validate_ledger(result)
    return result


def reserve_number(ledger: dict[str, Any], key: str) -> int:
    if key not in ledger["by_key"]:
        ledger["by_key"][key] = ledger["next_number"]
        ledger["next_number"] += 1
    return ledger["by_key"][key]
