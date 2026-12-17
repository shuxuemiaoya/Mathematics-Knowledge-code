"""Source-independent atom identity, naming and exercise numbering contract."""
from __future__ import annotations

import re

VERSION = "source-independent/v2"
LEGACY = "legacy/v1"
CHUNKS_CONTRACT = "book-chunks-v2"
NAMING_POLICY_PREFIXED_BOUND = "prefixed-bound-v2"
ATOM_KINDS = {"knowledge", "question", "answer", "concept_formula", "problem"}
EXTENDED_ATOM_KINDS = ATOM_KINDS | {"convention", "tip", "focus"}
NAMED_KINDS = {"knowledge", "concept_formula", "problem"}
EXTENDED_NAMED_KINDS = NAMED_KINDS | {"convention", "tip", "focus"}
EXERCISE_LEDGER = ".mathmap-linker/exercise-number-ledger.json"
DEFAULT_SUBJECT = "070"  # User-assigned mathematics subject code.
EXERCISE_ID = re.compile(r"^([QA])([0-9]{3})([0-9]{9})$")
BOUND_ANSWER_ID = re.compile(r"^A([0-9]{3})([0-9]{9})-([0-9]{2})$")
CLASSIFICATION_FIELDS = ("chapter_classifications", "question_type_classifications")
CANVAS_LEVELS = ("一层", "二层", "三层")


def chinese_numeral(n: int) -> str:
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError("层级编号必须为正整数")
    digits = "零一二三四五六七八九"
    if n < 10:
        return digits[n]
    if n < 20:
        return "十" + (digits[n % 10] if n % 10 else "")
    if n < 100:
        return digits[n // 10] + "十" + (digits[n % 10] if n % 10 else "")
    return str(n)


def canvas_level_name(level: int) -> str:
    return chinese_numeral(level) + "层"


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
        raw_id = item.get("id", "") if isinstance(item.get("id"), str) else ""
        match = EXERCISE_ID.fullmatch(raw_id)
        bound_match = BOUND_ANSWER_ID.fullmatch(raw_id) if (match is None and item.get("kind") == "answer") else None
        if bound_match:
            if (int(bound_match[2]) < 1 or int(bound_match[3]) < 1
                    or bound_match[1] != item.get("subject_code")
                    or item.get("status") not in {"active", "retired"}
                    or raw_id in used):
                raise ValueError("绑定解析编号重复、状态或格式无效")
            used.add(raw_id)
            continue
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


def reserve_bound_answer_id(ledger, question_id, identity, subject=DEFAULT_SUBJECT):
    """Allocate a deterministic bound answer ID `A<subject><9-digit-qnum>-<2-digit-seq>`."""
    q_match = EXERCISE_ID.fullmatch(question_id or "")
    if not q_match or q_match[1] != "Q" or q_match[2] != subject:
        raise ValueError(f"绑定解析号需要合法的同科 QID: {question_id}")
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError("解析身份标识无效")
    key = "answer:" + identity
    prior = ledger["assignments"].get(key)
    if prior:
        if prior["status"] != "active" or prior["subject_code"] != subject:
            raise ValueError("已分配解析身份不能改学科或复活")
        return prior["id"]
    ledger["subjects"].setdefault(subject, {"next_question": 1, "next_answer": 1})
    prefix = f"A{subject}{q_match[3]}-"
    used_seqs = set()
    for item in ledger["assignments"].values():
        aid = item.get("id", "")
        if isinstance(aid, str) and aid.startswith(prefix):
            bm = BOUND_ANSWER_ID.fullmatch(aid)
            if bm:
                used_seqs.add(int(bm[3]))
    seq = 1
    while seq in used_seqs:
        seq += 1
    if seq > 99:
        raise ValueError(f"单题解析序号超出 99 上限: {question_id}")
    identifier = f"{prefix}{seq:02d}"
    ledger["assignments"][key] = {
        "id": identifier,
        "kind": "answer",
        "subject_code": subject,
        "question_id": question_id,
        "status": "active",
    }
    return identifier


def clean_question_stem(body_text: str) -> str:
    """Strip generated headings, source footers and leaked section headings from a question stem."""
    body_text = re.split(r"(?m)^## (?:相关知识点|本节相关知识（范围关联）|解析|所属组织|原文校核记录)\s*$", body_text)[0]
    body_text = re.sub(r"(?m)^## 题目补充材料（来源原文）\s*$", "", body_text)
    body_text = re.sub(r"(?m)^!\[\]\([^\n]*A\d{12}\.md\)\s*$", "", body_text)
    body_text = re.sub(r"(?m)^>\s*来源：.*$", "", body_text)
    body_text = re.split(r"(?m)^(?:群满或未通过：|## “理想树图书”专属|## 十二年学途，理想陪伴每一步)", body_text)[0]
    lines = body_text.splitlines()
    out = []
    skip_nav = False
    for line in lines:
        s = line.strip()
        m_num = re.match(r"^#+\s*(\d+[\.．、\[].*)$", s)
        if m_num:
            out.append(m_num.group(1))
            skip_nav = False
            continue
        if re.match(r"^#{1,6}(?:\s+.*|\s*)$", s):
            skip_nav = True
            continue
        if skip_nav:
            if not s or re.match(r"^(?:错题本|视频微课|视频讲解|拍照批改|扫码批改|扫码查答案|(?:√\s*)?答案\s*[Pp]?\s*\d+|必[刷制题型\s]*|▶|[\-\*]\s+.*拓展.*|易错点.*)$", s):
                continue
            skip_nav = False
        if re.match(r"^(?:错题本|视频微课|视频讲解|(?:√\s*)?答案\s*[Pp]?\s*\d+)$", s):
            continue
        out.append(line)
    res = "\n".join(out).strip()
    return re.sub(r"\n{3,}", "\n\n", res)


def clean_answer_body(body_text: str, label: str) -> str:
    """Wrap an answer atom in a single collapsible source callout without headings or trailing metadata."""
    body_text = re.split(r"(?m)^## (?:所属组织|原文校核记录)\s*$", body_text)[0]
    body_text = re.sub(r"(?m)^对应题目：.*$", "", body_text)
    body_text = re.sub(r"(?m)^>\s*来源：.*$", "", body_text)
    body_text = body_text.strip()
    lines = body_text.splitlines()
    if not lines:
        return f"> [!faq]- {label}"
    first_line = lines[0].strip()
    m_callout = re.match(r"^>\s*\[!([a-zA-Z0-9_-]+)\]([+-]?)(?:[ \t]+.*)?$", first_line)
    if m_callout:
        callout_type = m_callout.group(1)
        fold = m_callout.group(2) or "-"
        rest_lines = lines[1:]
    else:
        callout_type = "faq"
        fold = "-"
        rest_lines = lines

    cleaned_lines = [f"> [!{callout_type}]{fold} {label}"]
    current_prefix = "> "
    for line in rest_lines:
        m_q = re.match(r"^(\s*(?:>\s*)+)(.*)$", line)
        if m_q:
            raw_prefix = m_q.group(1).lstrip()
            content = m_q.group(2).strip()
            if content:
                depth = raw_prefix.count(">")
                current_prefix = "> " * depth
        else:
            content = line.strip()
        if re.match(r"^#{1,6}(?:\s+.*|\s*)$", content):
            m_inline = re.match(r"^#+\s*(解析|归纳总结|规律方法|特别注意|思路导引|名师点拨)(?:\s+(.*))?$", content)
            if m_inline and m_inline.group(2):
                kw, rest = m_inline.group(1), m_inline.group(2)
                if kw == "解析":
                    cleaned_lines.append(f"{current_prefix}**【解析】** {rest}")
                else:
                    cleaned_lines.append(f"{current_prefix}**{kw}** {rest}")
            elif m_inline and m_inline.group(1) in ("归纳总结", "规律方法", "特别注意", "思路导引", "名师点拨"):
                cleaned_lines.append(f"{current_prefix}**{m_inline.group(1)}**")
            continue
        if content in ("刷基础", "刷提升", "刷易错", "刷素养", "刷能力", "刷难关", "刷速度", "刷真题", "刷综合", "错题本", "视频微课"):
            continue
        if not content:
            cleaned_lines.append(raw_prefix.rstrip() if m_q else current_prefix.rstrip())
        elif m_q:
            cleaned_lines.append(line.lstrip())
        else:
            cleaned_lines.append(f"{current_prefix}{line.strip()}")
    while len(cleaned_lines) > 1 and re.fullmatch(r"(?:>\s*)+", cleaned_lines[-1].strip()):
        cleaned_lines.pop()
    final_lines = []
    empty_q_count = 0
    for l in cleaned_lines:
        if re.fullmatch(r"(?:>\s*)+", l.strip()):
            empty_q_count += 1
            if empty_q_count <= 1:
                final_lines.append(l.rstrip())
        else:
            empty_q_count = 0
            final_lines.append(l.rstrip())
    return "\n".join(final_lines)

