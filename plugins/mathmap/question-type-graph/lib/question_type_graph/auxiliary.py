"""Extract pre-planned per-question & section auxiliary pedagogical modules into standalone atomic notes.

Categories (parallel to authoritative answers/):
- 解题思路 (prefix T): 学审题, 两头凑思维模型, 结构化思维解题, 思路点拨, 解题思维, 思路分析
- 总结方法 (prefix M): 解题通法, 方法归纳, 归纳总结, 规律总结, 解析比较, 一题多解 (方法 2+)
- 反思知识点 (prefix R): 名师点评, 点评▶, 易错警示, 【易错点】, 【反思】, 理解...关键点, 特别提醒
- 类似题目 (prefix S): 母题探源, 真题探源, 提分探源, 命题探源, [教材改编 ...], [教材链接 ...]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from .audit import valid_solution_note
from .common import lexical_signature, load_json, load_profile, resolve_profile_path, safe_name, sha256_file, sha256_text, write_json_atomic, write_text_atomic

AUX_SCHEMA_VERSION = "qtg-auxiliary-manifest/v1"

AUX_CATEGORIES: dict[str, dict[str, str]] = {
    "解题思路": {"dir_name": "解题思路", "prefix": "T"},
    "总结方法": {"dir_name": "总结方法", "prefix": "M"},
    "反思知识点": {"dir_name": "反思知识点", "prefix": "R"},
    "类似题目": {"dir_name": "类似题目", "prefix": "S"},
}

Q_BLOCK_RE = re.compile(
    r"(<!-- question-source:start -->\n)(.*?)(\n<!-- question-source:end -->)",
    re.DOTALL,
)

# Line-level heading / inline marker patterns for splitting blocks inside Q or A1
Q_AUX_HEAD_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?(?P<label>(?:学审题[^\n]*|两头凑思维模型[^\n]*|结构化思维解题[^\n]*|思路点拨[^\n]*|解题思维[^\n]*|审题指导[^\n]*|"
    r"真题探源[^\n]*|母题探源[^\n]*|提分探源[^\n]*|命题探源[^\n]*|"
    r"解题通法[^\n]*|方法归纳[^\n]*|归纳总结[^\n]*|规律总结[^\n]*|解析比较[^\n]*|"
    r"名师点评[^\n]*|易错警示[^\n]*|特别提醒[^\n]*))(?:\*\*)?\s*$"
)

A1_CUE_HEAD_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:\*\*)?(?P<label>"
    r"学审题(?:\s*[√✓▶▷:：\s].*)?"
    r"|两头凑思维模型.*"
    r"|结构化思维解题.*"
    r"|解题思维\b.*"
    r"|思路点拨\s*[▶▷:：].*"
    r"|思路分析\s*[▶▷:：].*"
    r"|解题通法\b.*"
    r"|方法归纳\b.*"
    r"|归纳总结\b.*"
    r"|规律总结\b.*"
    r"|解析比较\b.*"
    r"|名师点评(?:\s*[▶▷:：\s].*)?"
    r"|点评\s*[▶▷:：].*"
    r"|易错警示(?:\s*[▶▷:：\s].*)?"
    r"|【(?:易错点|反思|总结|规律总结|方法总结|解题通法|审题|思路点拨)】.*"
    r"|特别提醒\b.*"
    r"|理解.{1,20}关键点\b.*"
    r"|母题探源.*"
    r"|真题探源.*"
    r"|提分探源.*"
    r"|命题探源.*"
    r")(?:\*\*)?\s*$"
)

METHOD_2_SPLIT_RE = re.compile(
    r"(?:^|\s)(?=方法\s*[2-9](?:\s*[（(:：]|\s+(?=[\$a-zA-Z\u4e00-\u9fa5])))"
)
INLINE_ADAPTATION_RE = re.compile(r"\[(?P<tag>教材(?:改编|链接)|真题改编|母题改编)[^\]\n]{1,36}\]")
AUX_EMBED_SECTION_HEADER = "## 教学辅助原子"


def _classify_label(label: str) -> str | None:
    s = label.strip()
    if any(k in s for k in ("学审题", "两头凑", "结构化思维", "思路点拨", "解题思维", "思路分析", "审题指导")):
        return "解题思路"
    if any(k in s for k in ("解题通法", "方法归纳", "归纳总结", "规律总结", "解析比较", "一题多解")):
        return "总结方法"
    if any(k in s for k in ("名师点评", "点评", "易错警示", "易错点", "反思", "特别提醒", "关键点")) or s.startswith("【总结】"):
        return "反思知识点"
    if any(k in s for k in ("母题探源", "真题探源", "提分探源", "命题探源", "教材改编", "教材链接")):
        return "类似题目"
    return None


def _rebase_relative_images(text: str, from_file: Path, to_file: Path) -> str:
    """Recompute relative image links when moving text from `from_file` to `to_file`."""
    import os

    def _repl_md(match: re.Match[str]) -> str:
        prefix, rel = match.group(1), match.group(2)
        if re.match(r"^[a-zA-Z]+://", rel) or rel.startswith("/"):
            return match.group(0)
        abs_img = (from_file.parent / rel).resolve()
        new_rel = os.path.relpath(abs_img, to_file.parent.resolve()).replace("\\", "/")
        return f"{prefix}{new_rel})"

    def _repl_html(match: re.Match[str]) -> str:
        prefix, rel, suffix = match.group(1), match.group(2), match.group(3)
        if re.match(r"^[a-zA-Z]+://", rel) or rel.startswith("/"):
            return match.group(0)
        abs_img = (from_file.parent / rel).resolve()
        new_rel = os.path.relpath(abs_img, to_file.parent.resolve()).replace("\\", "/")
        return f"{prefix}{new_rel}{suffix}"

    out = re.sub(r"(!\[[^\]]*\]\()([^)\n]+)\)", _repl_md, text)
    out = re.sub(r'(<img\b[^>]*?\bsrc=["\'])([^"\']+)(["\'])', _repl_html, out, flags=re.IGNORECASE)
    return out


def _unquote_callout_lines(raw_lines: list[str]) -> str:
    cleaned = [re.sub(r"^(?:>\s*)+", "", ln) for ln in raw_lines]
    return "\n".join(cleaned).strip()


def _extract_from_question_note(q_file: Path) -> tuple[str | None, str | None, list[dict[str, str]]]:
    """Extract auxiliary sub-blocks (e.g., 学审题/两头凑/真题探源) from Q*.md stem while keeping core question intact."""
    text = q_file.read_text(encoding="utf-8-sig")
    m_block = Q_BLOCK_RE.search(text)
    if not m_block:
        return None, None, []
    inner = m_block.group(2)
    paras = [p.strip() for p in re.split(r"\n{2,}", inner) if p.strip()]
    kept_paras: list[str] = []
    extracted: list[dict[str, str]] = []
    cur_cat: str | None = None
    cur_lbl = ""
    cur_parts: list[str] = []

    def _flush() -> None:
        nonlocal cur_cat, cur_lbl, cur_parts
        if cur_cat and cur_parts:
            extracted.append({
                "category": cur_cat,
                "label": cur_lbl,
                "body": "\n\n".join(cur_parts).strip(),
            })
        cur_cat = None
        cur_lbl = ""
        cur_parts = []

    for para in paras:
        first = para.splitlines()[0].strip()
        m_head = Q_AUX_HEAD_RE.match(first)
        if m_head:
            _flush()
            lbl = m_head.group("label").strip()
            cat = _classify_label(lbl)
            if cat:
                cur_cat = cat
                cur_lbl = lbl
                cur_parts = [para]
                continue
        if cur_cat is not None:
            # Keep tables / prose belonging to 学审题 / 真题探源 until end of question block
            cur_parts.append(para)
        else:
            kept_paras.append(para)
    _flush()

    # Record non-destructive provenance cue for inline [教材改编 ...] / [教材链接 ...] if not already captured
    if not any(item["category"] == "类似题目" for item in extracted):
        m_adp = INLINE_ADAPTATION_RE.search(inner)
        if m_adp:
            tag_txt = m_adp.group(0)
            extracted.append({
                "category": "类似题目",
                "label": tag_txt.strip("[]"),
                "body": f"来源标注：{tag_txt}\n\n关联题目摘录：\n{kept_paras[0] if kept_paras else inner[:180]}",
            })

    if not any(Q_AUX_HEAD_RE.match(p.splitlines()[0].strip()) for p in paras):
        return None, None, extracted

    new_inner = "\n\n".join(kept_paras).strip()
    if not new_inner:
        return None, None, extracted
    new_text = text[: m_block.start(2)] + new_inner + text[m_block.end(2) :]
    new_body_sha = sha256_text(new_inner)
    new_text = re.sub(
        r"(?m)^question_body_sha256:\s*\S+\s*$",
        f"question_body_sha256: {new_body_sha}",
        new_text,
    )
    return new_text, new_inner, extracted


def _extract_from_answer_note(a_file: Path) -> tuple[str | None, list[dict[str, str]]]:
    """Split trailing/embedded auxiliary blocks (解题思路/总结方法/反思知识点/类似题目) from Q*A1.md."""
    raw = a_file.read_text(encoding="utf-8-sig")
    lines = raw.splitlines()
    # Find the > > [!note]- **【解析】** section
    note_start = None
    for idx, ln in enumerate(lines):
        if re.match(r"^>\s*>\s*\[!note\]-\s+\*\*【解析】\*\*\s*$", ln.strip()):
            note_start = idx + 1
            break
    if note_start is None:
        return None, []

    prefix_lines = lines[:note_start]
    body_lines = lines[note_start:]

    extracted: list[dict[str, str]] = []
    kept_body: list[str] = []
    cur_cat: str | None = None
    cur_lbl = ""
    cur_lines: list[str] = []
    tail_answer_lines: list[str] = []

    def _flush_aux() -> None:
        nonlocal cur_cat, cur_lbl, cur_lines
        if cur_cat and cur_lines:
            body = _unquote_callout_lines(cur_lines)
            if body:
                extracted.append({"category": cur_cat, "label": cur_lbl, "body": body})
        cur_cat = None
        cur_lbl = ""
        cur_lines = []

    for ln in body_lines:
        unq = re.sub(r"^(?:>\s*)+", "", ln).strip()
        # Preserve final Answer line inside A1 if it appears at the end
        if re.match(r"^答案\s*[▶▷:：]", unq):
            _flush_aux()
            tail_answer_lines.append(ln)
            continue

        # Check standalone line cue
        m_cue = A1_CUE_HEAD_RE.match(unq)
        if m_cue and not unq.startswith("解析"):
            lbl = m_cue.group("label").strip()
            cat = _classify_label(lbl)
            if cat:
                _flush_aux()
                cur_cat = cat
                cur_lbl = re.sub(r"^(?:#{1,4}\s*)", "", lbl).strip()
                # Special handling: keep `## 解题通法` heading context cleanly
                cur_lines = [ln]
                continue

        # Check if inside pre-solution cue (e.g. 思路点拨▶) -> switch cleanly back when 解析▶/解答▶ begins
        if cur_cat is not None:
            if re.match(r"^(?:#{1,4}\s*)?(?:解析|解答|证明)(?:\s*[▶▷:：]|\s+\S|$)", unq):
                _flush_aux()
                kept_body.append(ln)
                continue
            if re.match(r"^#{1,4}\s*理解.{1,20}关键点\b", unq):
                _flush_aux()
                cur_cat = "反思知识点"
                cur_lbl = re.sub(r"^#{1,4}\s*", "", unq).strip()
                cur_lines = [ln]
                continue
            cur_lines.append(ln)
            continue

        # Detect inline 一题多解 (`方法 1 ... 方法 2 ...`) on a 解析 line
        if "方法 1" in unq and ("方法 2" in unq or "方法2" in unq):
            parts = METHOD_2_SPLIT_RE.split(unq, maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                kept_part = parts[0].strip()
                indent_match = re.match(r"^((?:>\s*)+)", ln)
                indent = indent_match.group(1) if indent_match else "> > "
                kept_body.append(f"{indent}{kept_part}")
                extracted.append({
                    "category": "总结方法",
                    "label": "一题多解_方法补充",
                    "body": parts[1].strip(),
                })
                continue

        kept_body.append(ln)

    _flush_aux()
    if not extracted:
        return None, []

    kept_body.extend(tail_answer_lines)
    # Trim trailing blank callout lines
    while kept_body and not re.sub(r"^(?:>\s*)+", "", kept_body[-1]).strip():
        kept_body.pop()

    # Safety check: ensure kept 解析 still has substantive >= 8 lexical chars; otherwise do NOT mutate A1
    kept_lex = re.sub(r"(?m)^>\s*", "", "\n".join(kept_body))
    kept_lex = re.sub(r"\[!(?:faq|success|note|tip|warning|info)\]-?|\*\*【.*?】\*\*|[-*_#]|\s+", "", kept_lex)
    if len(kept_lex) < 8:
        return None, []

    new_text = "\n".join([*prefix_lines, *kept_body]).rstrip() + "\n"
    return new_text, extracted


def _update_application_reports(staging_root: Path, modified_a1: dict[Path, str]) -> int:
    """Keep answer-application-report.json sha256 & lexical_signature synced after A1 auxiliary splits."""
    if not modified_a1:
        return 0
    resolved_map = {p.resolve(): txt for p, txt in modified_a1.items()}
    updated_records = 0
    for rep_name in (
        "content-application-report.json",
        "answer-application-report.json",
        "supplemental-solution-application-report.json",
    ):
        rep_path = staging_root / rep_name
        if not rep_path.is_file():
            continue
        rep = load_json(rep_path)
        changed = False
        for q_item in rep.get("questions", []):
            for rec in q_item.get("answer_note_records", []):
                rec_path = Path(str(rec.get("path") or "")).resolve()
                if rec_path in resolved_map:
                    txt = resolved_map[rec_path]
                    rec["sha256"] = sha256_file(rec_path)
                    rec["lexical_signature"] = lexical_signature(txt)
                    updated_records += 1
                    changed = True
        if changed:
            write_json_atomic(rep_path, rep, overwrite=True)
    return updated_records


def _sync_question_manifests(staging_root: Path, modified_q: dict[str, tuple[Path, str]]) -> dict[str, dict[str, str]]:
    """Return overlay question signatures and sync note_sha256 in application reports without mutating question-type-manifest.json."""
    if not modified_q:
        return {}
    overlay: dict[str, dict[str, str]] = {}
    qm_path = staging_root / "question-type-manifest.json"
    orig_sigs: dict[str, str] = {}
    if qm_path.is_file():
        for item in load_json(qm_path).get("questions", []):
            if item.get("id"):
                orig_sigs[str(item["id"])] = str(item.get("body_lexical_signature") or "")
    for qid, (q_file, new_inner) in modified_q.items():
        overlay[qid] = {
            "original_body_lexical_signature": orig_sigs.get(qid, ""),
            "post_aux_body_lexical_signature": lexical_signature(new_inner.rstrip() + "\n"),
            "path": str(q_file.resolve()),
        }
    for mf_name in ("content-application-report.json", "answer-application-report.json"):
        mf_path = staging_root / mf_name
        if not mf_path.is_file():
            continue
        data = load_json(mf_path)
        changed = False
        for item in data.get("questions", []):
            qid = str(item.get("id") or item.get("question_id") or "")
            if qid in modified_q:
                q_file, _ = modified_q[qid]
                if "note_sha256" in item and q_file.is_file():
                    item["note_sha256"] = sha256_file(q_file)
                changed = True
        if changed:
            write_json_atomic(mf_path, data, overwrite=True)
    return overlay


def _collect_existing_question_aux(q_file: Path, vault_root: Path) -> list[Path]:
    """Return existing valid on-disk auxiliary files embedded in Q*.md."""
    text = q_file.read_text(encoding="utf-8-sig")
    m_prev = re.search(
        rf"\n*{re.escape(AUX_EMBED_SECTION_HEADER)}\n((?:!\[\[[^\]]+\]\]\n*)*)",
        text,
    )
    found: list[Path] = []
    if not m_prev:
        return found
    for m_emb in re.finditer(r"!\[\[([^\]]+)\]\]", m_prev.group(1)):
        p = (vault_root / m_emb.group(1).strip()).resolve()
        if p.is_file():
            found.append(p)
    return found


def _append_aux_embeds_to_question(q_file: Path, embeds: list[str], vault_root: Path) -> None:
    if not embeds:
        return
    text = q_file.read_text(encoding="utf-8-sig")
    existing: list[str] = []
    m_prev = re.search(
        rf"\n*{re.escape(AUX_EMBED_SECTION_HEADER)}\n((?:!\[\[[^\]]+\]\]\n*)*)",
        text,
    )
    if m_prev:
        for m_emb in re.finditer(r"!\[\[([^\]]+)\]\]", m_prev.group(1)):
            rel_t = m_emb.group(1).strip()
            if (vault_root / rel_t).is_file():
                existing.append(f"![[{rel_t}]]")
    text = re.sub(
        rf"\n*{re.escape(AUX_EMBED_SECTION_HEADER)}\n(?:!\[\[[^\]]+\]\]\n*)*",
        "\n",
        text,
    ).rstrip()
    deduped = list(dict.fromkeys([*existing, *embeds]))
    new_text = text + "\n\n" + AUX_EMBED_SECTION_HEADER + "\n" + "\n".join(deduped) + "\n"
    write_text_atomic(q_file, new_text, overwrite=True)


def extract_auxiliary_atoms(
    profile_path: Path,
    *,
    overwrite: bool = True,
) -> dict[str, Any]:
    """Separate per-question & section auxiliary modules into 解题思路/总结方法/反思知识点/类似题目."""
    resolved_profile = resolve_profile_path(profile_path)
    profile = load_json(resolved_profile)
    staging_root = Path(profile["paths"]["staging_root"])
    vault_root = Path(profile["paths"]["vault_root"]).resolve()
    graph_root = Path(profile["paths"]["graph_root"]).resolve()
    book_title = str(profile.get("title") or graph_root.name)

    qm_path = staging_root / "question-type-manifest.json"
    questions = load_json(qm_path).get("questions", []) if qm_path.is_file() else []
    app_records_by_q: dict[str, dict[str, Any]] = {}
    for rep_name in (
        "content-application-report.json",
        "answer-application-report.json",
        "supplemental-solution-application-report.json",
    ):
        app_rep_path = staging_root / rep_name
        if app_rep_path.is_file():
            for item in load_json(app_rep_path).get("questions", []):
                recs = item.get("answer_note_records", [])
                if recs:
                    app_records_by_q[str(item.get("question_id"))] = recs[0]

    atoms: list[dict[str, Any]] = []
    seen_atom_paths: set[str] = set()
    counts = {cat: 0 for cat in AUX_CATEGORIES}
    modified_a1: dict[Path, str] = {}
    modified_q: dict[str, tuple[Path, str]] = {}

    def _register_existing_atom(atom_path: Path, *, owner_type: str, q_stem: str = "", qid: str = "", hub_title: str = "", hub_key: str = "") -> None:
        key = str(atom_path.resolve()).casefold()
        if key in seen_atom_paths:
            return
        seen_atom_paths.add(key)
        txt = atom_path.read_text(encoding="utf-8-sig")
        m_cat = re.search(r'(?m)^aux_category:\s*"?(.*?)"?\s*$', txt)
        m_id = re.search(r'(?m)^aux_id:\s*"?(.*?)"?\s*$', txt)
        m_lbl = re.search(r'(?m)^source_label:\s*"?(.*?)"?\s*$', txt)
        cat = m_cat.group(1).strip() if m_cat else "总结方法"
        if cat not in counts:
            cat = "总结方法"
        counts[cat] += 1
        atoms.append({
            "id": m_id.group(1).strip() if m_id else atom_path.stem,
            "category": cat,
            "prefix": AUX_CATEGORIES[cat]["prefix"],
            "owner_type": owner_type,
            "for_question": q_stem,
            "question_id": qid,
            "for_hub": hub_title,
            "hub_key": hub_key,
            "source_label": m_lbl.group(1).strip() if m_lbl else atom_path.stem,
            "path": str(atom_path.resolve()),
        })

    for q in questions:
        q_file = Path(str(q.get("output") or "")).resolve()
        if not q_file.is_file():
            continue
        qid = str(q.get("id") or "")
        qnum = q_file.stem.lstrip("Q") or q_file.stem
        owner_dir = q_file.parent

        collected: list[tuple[Path, dict[str, str]]] = []
        new_q_text, new_q_inner, q_extracted = _extract_from_question_note(q_file)
        if new_q_text is not None and new_q_inner is not None:
            write_text_atomic(q_file, new_q_text, overwrite=True)
            modified_q[qid] = (q_file, new_q_inner)
        for item in q_extracted:
            collected.append((q_file, item))

        a_rel = str(q.get("answer_output") or "")
        a_file = Path(a_rel).resolve() if a_rel else (owner_dir / "answers" / f"{q_file.stem}A1.md")
        if a_file.is_file():
            new_a_text, a_extracted = _extract_from_answer_note(a_file)
            if new_a_text is not None and a_extracted:
                # Validate A1 contract BEFORE committing A1 truncation
                rec_proto = dict(app_records_by_q.get(qid, {}))
                rec_proto.pop("lexical_signature", None)
                rec_proto.pop("sha256", None)
                tmp_ok = True
                if rec_proto:
                    orig_a = a_file.read_text(encoding="utf-8-sig")
                    write_text_atomic(a_file, new_a_text, overwrite=True)
                    valid, _ = valid_solution_note(a_file, rec_proto)
                    if not valid:
                        write_text_atomic(a_file, orig_a, overwrite=True)
                        tmp_ok = False
                else:
                    write_text_atomic(a_file, new_a_text, overwrite=True)
                if tmp_ok:
                    modified_a1[a_file] = new_a_text
                    for item in a_extracted:
                        collected.append((a_file, item))

        existing_on_disk = _collect_existing_question_aux(q_file, vault_root)
        if not collected and not existing_on_disk:
            continue

        q_embeds: list[str] = []
        seq_by_cat: dict[str, int] = {cat: 0 for cat in AUX_CATEGORIES}
        # Pre-seed seq numbers if keeping existing files so new ones don't clobber unrelated categories
        for ex in existing_on_disk:
            m_ex = re.match(r"^([TMRS])\d+-(\d+)$", ex.stem)
            if m_ex:
                p_char, n_seq = m_ex.group(1), int(m_ex.group(2))
                for cname, cspec in AUX_CATEGORIES.items():
                    if cspec["prefix"] == p_char:
                        seq_by_cat[cname] = max(seq_by_cat[cname], n_seq)
        # Check if same-category file already exists from an earlier pass (idempotent reuse)
        existing_by_cat_lbl: dict[tuple[str, str], Path] = {}
        for ex in existing_on_disk:
            txt_ex = ex.read_text(encoding="utf-8-sig")
            mc = re.search(r'(?m)^aux_category:\s*"?(.*?)"?\s*$', txt_ex)
            ml = re.search(r'(?m)^source_label:\s*"?(.*?)"?\s*$', txt_ex)
            if mc and ml:
                existing_by_cat_lbl[(mc.group(1).strip(), ml.group(1).strip())] = ex

        for src_file, item in collected:
            cat = item["category"]
            spec = AUX_CATEGORIES[cat]
            prior = existing_by_cat_lbl.get((cat, item["label"]))
            if prior is not None:
                out_file = prior
                aux_id = out_file.stem
            else:
                seq_by_cat[cat] += 1
                seq = seq_by_cat[cat]
                aux_id = f"{spec['prefix']}{qnum}-{seq:02d}"
                out_dir = owner_dir / spec["dir_name"]
                out_dir.mkdir(parents=True, exist_ok=True)
                out_file = out_dir / f"{aux_id}.md"
            rebased_body = _rebase_relative_images(item["body"], src_file, out_file)
            note_md = "\n".join([
                "---",
                f"aux_id: {json.dumps(aux_id)}",
                f"aux_category: {json.dumps(cat, ensure_ascii=False)}",
                f"for_question: {json.dumps(q_file.stem)}",
                f"question_id: {json.dumps(qid)}",
                f"source_label: {json.dumps(item['label'], ensure_ascii=False)}",
                f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                "---",
                "",
                rebased_body,
                "",
            ])
            if overwrite or not out_file.exists():
                write_text_atomic(out_file, note_md, overwrite=True)
            seen_atom_paths.add(str(out_file.resolve()).casefold())
            counts[cat] += 1
            atoms.append({
                "id": aux_id,
                "category": cat,
                "prefix": spec["prefix"],
                "owner_type": "question",
                "for_question": q_file.stem,
                "question_id": qid,
                "source_label": item["label"],
                "path": str(out_file.resolve()),
            })
            q_embeds.append(f"![[{out_file.resolve().relative_to(vault_root).as_posix()}]]")

        for ex in existing_on_disk:
            _register_existing_atom(ex, owner_type="question", q_stem=q_file.stem, qid=qid)
            q_embeds.append(f"![[{ex.resolve().relative_to(vault_root).as_posix()}]]")

        _append_aux_embeds_to_question(q_file, q_embeds, vault_root)
        if qid in modified_q:
            # Refresh note_sha256 after appending auxiliary embeds
            modified_q[qid] = (q_file, modified_q[qid][1])

    # Extract standalone auxiliary prose inside functional hub notes (e.g. 05_解题通法/解题通法.md with 0 child questions)
    cm_path = staging_root / "content-manifest.json"
    if cm_path.is_file():
        cm = load_json(cm_path)
        fn_nodes = cm.get("functional_nodes", [])
        owned_q_counts: dict[str, int] = {}
        for q in questions:
            ow = str(q.get("owner") or "")
            if ow:
                owned_q_counts[ow] = owned_q_counts.get(ow, 0) + 1
        hub_seq = 0
        for node in fn_nodes:
            fkey = str(node.get("key") or "")
            f_path = Path(str(node.get("output") or "")).resolve()
            if not f_path.is_file():
                continue
            title = str(node.get("title") or f_path.stem)
            cat = _classify_label(title)
            if not cat or owned_q_counts.get(fkey, 0) > 0:
                continue
            raw_txt = f_path.read_text(encoding="utf-8-sig").strip()
            existing_hub_embeds = [
                (vault_root / m_emb.group(1).strip()).resolve()
                for m_emb in re.finditer(r"!\[\[([^\]]+)\]\]", raw_txt)
                if (vault_root / m_emb.group(1).strip()).is_file()
            ]
            for ex_h in existing_hub_embeds:
                _register_existing_atom(ex_h, owner_type="functional_hub", hub_title=title, hub_key=fkey)
            prose_lines = [
                ln for ln in raw_txt.splitlines()
                if not re.match(r"^\s*!\[\[[^\]]+\]\]\s*$", ln) and ln.strip() != f"## {title}"
            ]
            prose = "\n".join(prose_lines).strip()
            if len(prose) < 12 or "已拆分至" in prose:
                continue
            hub_seq += 1
            spec = AUX_CATEGORIES[cat]
            aux_id = f"{spec['prefix']}H{hub_seq:04d}-01"
            sec_note = Path(str(node.get("source_note") or f_path)).resolve()
            target_base = sec_note.parent if sec_note.is_file() else f_path.parent
            out_dir = target_base / spec["dir_name"]
            out_dir.mkdir(parents=True, exist_ok=True)
            out_file = out_dir / f"{aux_id}.md"
            rebased_body = _rebase_relative_images(prose, f_path, out_file)
            note_md = "\n".join([
                "---",
                f"aux_id: {json.dumps(aux_id)}",
                f"aux_category: {json.dumps(cat, ensure_ascii=False)}",
                f"for_hub: {json.dumps(title, ensure_ascii=False)}",
                f"hub_key: {json.dumps(fkey)}",
                f"source_label: {json.dumps(title, ensure_ascii=False)}",
                f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                "---",
                "",
                rebased_body,
                "",
            ])
            if overwrite or not out_file.exists():
                write_text_atomic(out_file, note_md, overwrite=True)
            seen_atom_paths.add(str(out_file.resolve()).casefold())
            counts[cat] += 1
            atoms.append({
                "id": aux_id,
                "category": cat,
                "prefix": spec["prefix"],
                "owner_type": "functional_hub",
                "for_hub": title,
                "hub_key": fkey,
                "source_label": title,
                "path": str(out_file.resolve()),
            })
            # Embed standalone atom inside the functional hub note so Obsidian navigation reaches it directly
            rel_embed = f"![[{out_file.resolve().relative_to(vault_root).as_posix()}]]"
            write_text_atomic(f_path, f"## {title}\n\n{rel_embed}\n", overwrite=True)

    synced_reports = _update_application_reports(staging_root, modified_a1)
    q_overlay = _sync_question_manifests(staging_root, modified_q)

    # Preserve any prior question_signatures from earlier idempotent passes
    prior_manifest_path = staging_root / "auxiliary-manifest.json"
    if prior_manifest_path.is_file():
        prior_sigs = load_json(prior_manifest_path).get("question_signatures", {})
        if isinstance(prior_sigs, dict):
            for k, v in prior_sigs.items():
                if k not in q_overlay:
                    q_overlay[k] = v

    manifest = {
        "schema_version": AUX_SCHEMA_VERSION,
        "status": "completed",
        "book_title": book_title,
        "total_atoms": len(atoms),
        "counts_by_category": counts,
        "synced_answer_records": synced_reports,
        "synced_question_manifests": len(q_overlay),
        "question_signatures": q_overlay,
        "atoms": atoms,
    }
    write_json_atomic(staging_root / "auxiliary-manifest.json", manifest, overwrite=True)
    return {
        "status": "completed",
        "total_atoms": len(atoms),
        "counts_by_category": counts,
        "synced_answer_records": synced_reports,
        "manifest_path": str((staging_root / "auxiliary-manifest.json").resolve()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract 4 auxiliary pedagogical atom categories for QTG.")
    parser.add_argument("profile", type=Path)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    res = extract_auxiliary_atoms(args.profile, overwrite=args.overwrite)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
