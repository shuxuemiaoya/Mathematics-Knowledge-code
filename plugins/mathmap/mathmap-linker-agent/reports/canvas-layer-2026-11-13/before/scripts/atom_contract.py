"""Source-independent atom identity, naming and exercise numbering contract."""
from __future__ import annotations

import re

VERSION = "source-independent/v2"
LEGACY = "legacy/v1"
ATOM_KINDS = {"knowledge", "question", "answer", "concept_formula", "problem"}
NAMED_KINDS = {"knowledge", "concept_formula", "problem"}
EXERCISE_LEDGER = ".mathmap-linker/exercise-number-ledger.json"
DEFAULT_SUBJECT = "070"  # User-assigned mathematics subject code.
EXERCISE_ID = re.compile(r"^([QA])([0-9]{3})([0-9]{9})$")
CLASSIFICATION_FIELDS = ("chapter_classifications", "question_type_classifications")


def source_property(key):
    return key == "sources" or key == "source" or key.startswith("source_") or key.endswith("_source")


def validate_content_title(kind, title):
    if kind not in NAMED_KINDS:
        return
    if not isinstance(title, str) or not title.strip():
        raise ValueError("原子必须有经内容审核的名称")
    # This only rejects source coordinates. Semantic naming remains a review
    # decision: never remove numbers inside mathematical expressions.
    prefix = r"(?:(?:思考|探究|引例|情境)[\s·:：-]*)?"
    if re.match(r"^\s*" + prefix + r"(?:\d+\.\d+|第[一二三四五六七八九十百\d]+[章节])", title):
        raise ValueError(f"原子名称不能包含来源章节编号，须按内容重新命名: {title}")
    if any(c in title for c in ("\n", "\r")):
        raise ValueError("原子名称必须是单行内容名")
    if re.search(r'[\\/:*?"<>|\x00-\x1f]', title) or len(title.encode()) > 140:
        raise ValueError("内容名含不适合文件名的符号或过长，须作保留数学含义的命名审核，不能自动删改公式")


def empty_exercise_ledger():
    return {"version": 1, "subjects": {}, "assignments": {}}


def validate_exercise_ledger(ledger):
    if (not isinstance(ledger, dict) or ledger.get("version") != 1
            or not isinstance(ledger.get("subjects"), dict)
            or not isinstance(ledger.get("assignments"), dict)):
        raise ValueError("无效的题目/解析编号台账")
    used, maxima = set(), {}
    for key, item in ledger["assignments"].items():
        if not isinstance(key, str) or not isinstance(item, dict):
            raise ValueError("无效的题目/解析身份记录")
        match = EXERCISE_ID.fullmatch(item.get("id", "")) if isinstance(item.get("id"), str) else None
        if (not match or int(match[3]) < 1 or item.get("kind") not in {"question", "answer"}
                or match[1] != {"question": "Q", "answer": "A"}[item["kind"]]
                or match[2] != item.get("subject_code") or item.get("status") not in {"active", "retired"}
                or item["id"] in used):
            raise ValueError("题目/解析编号重复、状态或格式无效")
        used.add(item["id"])
        pair = (match[2], item["kind"])
        maxima[pair] = max(maxima.get(pair, 0), int(match[3]))
    for subject, counters in ledger["subjects"].items():
        if not isinstance(subject, str) or not re.fullmatch(r"[0-9]{3}", subject) or not isinstance(counters, dict):
            raise ValueError("学科码必须为三位数字")
        for kind in ("question", "answer"):
            value = counters.get("next_" + kind)
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10**9:
                raise ValueError("题目/解析流水号计数器无效")
            if value <= maxima.get((subject, kind), 0):
                raise ValueError("题目/解析流水号不得回退或复用")
    if any(subject not in ledger["subjects"] for subject, kind in maxima):
        raise ValueError("编号台账缺少学科计数器")


def reserve_exercise_id(ledger, kind, identity, subject=DEFAULT_SUBJECT):
    if (kind not in {"question", "answer"} or not isinstance(subject, str) or not re.fullmatch(r"[0-9]{3}", subject)
            or not isinstance(identity, str) or not identity.strip()):
        raise ValueError("题目/解析类型或三位学科码无效")
    key = kind + ":" + identity
    prior = ledger["assignments"].get(key)
    if prior:
        if prior["status"] != "active" or prior["subject_code"] != subject:
            raise ValueError("已分配题目/解析身份不能改学科或复活")
        return prior["id"]
    counters = ledger["subjects"].setdefault(subject, {"next_question": 1, "next_answer": 1})
    number = counters["next_" + kind]
    if number > 999_999_999:
        raise ValueError("该学科的九位流水号已耗尽")
    identifier = ("Q" if kind == "question" else "A") + subject + f"{number:09d}"
    ledger["assignments"][key] = {"id": identifier, "kind": kind, "subject_code": subject, "status": "active"}
    counters["next_" + kind] = number + 1
    return identifier
