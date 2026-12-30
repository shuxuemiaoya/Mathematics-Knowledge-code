#!/usr/bin/env python3
"""Transactional filename & static YAML metadata normalizer for Mathmap (Module 4).

Strictly orthogonal to Module 3 (`mathmap-link-optimizer`):
- Manages filenames (`Q`/`A` binding + 6 atom/canvas `类型-名称` prefixes) with atomic
  single-pass O(1) reference rewriting across Markdown, Wikilinks, Canvas, and `.mathmap-linker/`.
- Manages static YAML frontmatter keys, required backfills, legacy v1 key removal, and key order.
- NEVER computes, adds, alters, or removes Module 3's managed backlink keys
  (`被引用`, `被题型引用`, `被画布引用`, `反向链接`) during static property normalization.
- Default mode is read-only `--dry-run` (zero disk writes, zero ledger number consumption).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import curator_core as cc
import schema_audit as sa

PROTECTED_HISTORY_KEYS: frozenset[str] = frozenset(
    {"verified_corrections", "原文校核记录", "knowledge_refinement"}
)


# ---------------------------------------------------------------------------
# Static YAML frontmatter normalization (strictly isolated from Module 3)
# ---------------------------------------------------------------------------

def normalize_static_frontmatter(
    text: str,
    standard_order: list[str],
    remove_keys: set[str] | None = None,
    add_or_update: dict[str, Any] | None = None,
    reorder: bool = True,
) -> str:
    """Update static YAML keys and canonical ordering while keeping Module 3 backlinks untouched.

    Guarantees:
    - Keys in `cc.MANAGED_BACKLINK_KEYS` are NEVER removed or rewritten; they stay verbatim at bottom.
    - Keys in `PROTECTED_HISTORY_KEYS` are NEVER removed.
    - Unrecognized custom user keys are preserved verbatim between standard keys and backlinks.
    - Markdown body bytes are preserved verbatim.
    """
    fm, body = cc.split_frontmatter(text)
    if fm is None:
        return text

    remove = (set(remove_keys or ()) - cc.MANAGED_BACKLINK_KEYS) - PROTECTED_HISTORY_KEYS
    updates = {
        k: v
        for k, v in (add_or_update or {}).items()
        if k not in cc.MANAGED_BACKLINK_KEYS
    }

    blocks = cc.parse_yaml_blocks(fm)
    leading_blocks: list[tuple[str, str]] = []
    static_blocks: list[tuple[str, str]] = []
    backlink_blocks: list[tuple[str, str]] = []

    seen_keys: set[str] = set()
    for key, raw in blocks:
        if not key:
            leading_blocks.append((key, raw))
            continue
        if key in cc.MANAGED_BACKLINK_KEYS:
            # Byte-for-byte preservation of Module 3 managed backlink blocks
            backlink_blocks.append((key, raw))
            continue
        if key in remove:
            continue
        if key in updates:
            val = updates[key]
            seen_keys.add(key)
            if val is None:
                continue
            existing_style = "inline"
            if isinstance(val, list) and "\n" in raw and re.search(r"^\s*-\s+", raw, re.M):
                existing_style = "block"
            static_blocks.append((key, cc.format_yaml_entry(key, val, style=existing_style)))
        else:
            static_blocks.append((key, raw))

    for key, val in updates.items():
        if key in seen_keys or key in remove or val is None:
            continue
        static_blocks.append((key, cc.format_yaml_entry(key, val, style="inline")))

    if reorder:
        order_pos = {k: i for i, k in enumerate(standard_order)}
        known: list[tuple[int, str, str]] = []
        custom: list[tuple[str, str]] = []
        for key, raw in static_blocks:
            if key in order_pos:
                known.append((order_pos[key], key, raw))
            else:
                custom.append((key, raw))
        known.sort(key=lambda x: x[0])
        ordered_static = [(k, r) for _, k, r in known] + custom
    else:
        ordered_static = static_blocks

    all_blocks = leading_blocks + ordered_static + backlink_blocks
    if not all_blocks:
        return body
    fm_out = "\n".join(raw for _, raw in all_blocks)
    return f"---\n{fm_out}\n---\n{body}"


# ---------------------------------------------------------------------------
# Fast single-pass O(1) reference rewriting engine
# ---------------------------------------------------------------------------

def _rewrite_wikilink_match(
    m: re.Match[str],
    idx: cc.VaultIndex,
    rename_map: dict[str, str],
    new_stem_counts: dict[str, int],
) -> str:
    embed = m.group(1)
    inner = m.group(2)
    target_part, sep_alias, alias = inner.partition("|")
    target_raw, sep_anchor, anchor = target_part.partition("#")
    raw_t = target_raw.strip()
    if not raw_t:
        return m.group(0)

    ref = cc.LinkRef(
        raw=m.group(0),
        target=raw_t,
        anchor=anchor.strip(),
        alias=alias.strip(),
        is_embed=bool(embed),
        is_wiki=True,
        source_zone="rewrite",
    )
    res = idx.resolve_link(idx.mathmap_root / "__dummy__.md", ref)
    if res.status not in ("md", "canvas") or not res.rel_to_mathmap:
        return m.group(0)
    if res.rel_to_mathmap not in rename_map:
        return m.group(0)

    new_rel = rename_map[res.rel_to_mathmap]
    decoded_raw = unquote(raw_t)
    had_output_prefix = decoded_raw.startswith(f"{idx.output_dir}/")
    had_ext = decoded_raw.endswith((".md", ".canvas"))
    is_shortest_stem = "/" not in decoded_raw

    if is_shortest_stem:
        new_p = Path(new_rel)
        if new_stem_counts.get(new_p.stem, 0) == 1:
            new_target = new_p.name if had_ext else new_p.stem
        else:
            # Disambiguate with full vault-relative path
            new_target = f"{idx.output_dir}/{new_rel}"
            if not had_ext and new_target.endswith(".md"):
                new_target = new_target[:-3]
    else:
        new_target = f"{idx.output_dir}/{new_rel}" if had_output_prefix else new_rel
        if not had_ext and new_target.endswith(".md"):
            new_target = new_target[:-3]

    out_inner = new_target
    if sep_anchor:
        out_inner += f"#{anchor}"
    if sep_alias:
        out_inner += f"|{alias}"
    return f"{embed}[[{out_inner}]]"


def _rewrite_md_link_match(
    orig: str,
    src_abs: Path,
    effective_src_abs: Path,
    idx: cc.VaultIndex,
    rename_map: dict[str, str],
) -> str:
    om = cc.MD_LINK_RE.match(orig)
    if not om:
        return orig
    embed, label, raw_dest = om.group(1), om.group(2), om.group(3)
    dest_stripped = raw_dest.strip()

    # Preserve angle brackets or optional title
    use_angles = False
    title_suffix = ""
    if dest_stripped.startswith("<") and ">" in dest_stripped:
        use_angles = True
        gt_idx = dest_stripped.index(">")
        core = dest_stripped[1:gt_idx].strip()
        title_suffix = dest_stripped[gt_idx + 1:]
    else:
        parts = re.split(r'(\s+["\'].*)$', dest_stripped, maxsplit=1)
        core = parts[0].strip()
        title_suffix = parts[1] if len(parts) > 1 else ""

    raw_target, sep_anchor, raw_anchor = core.partition("#")
    if not raw_target or raw_target.startswith(("http://", "https://", "mailto:", "obsidian://", "file://")):
        return orig

    ref = cc.LinkRef(
        raw=orig,
        target=raw_target,
        anchor=raw_anchor,
        alias=label,
        is_embed=bool(embed),
        is_wiki=False,
        source_zone="rewrite",
    )
    res = idx.resolve_link(src_abs, ref)
    if res.status not in ("md", "canvas") or not res.rel_to_mathmap:
        return orig
    if res.rel_to_mathmap not in rename_map:
        return orig

    new_rel = rename_map[res.rel_to_mathmap]
    to_abs = idx.mathmap_root / new_rel
    rel_posix = os.path.relpath(to_abs, effective_src_abs.parent).replace(os.sep, "/")

    # Preserve original encoding style (percent-encoded vs raw UTF-8)
    had_percent = "%" in raw_target
    if had_percent:
        encoded_path = quote(rel_posix, safe="/.-_")
    elif " " in rel_posix and not use_angles:
        encoded_path = rel_posix.replace(" ", "%20")
    else:
        encoded_path = rel_posix

    new_core = f"{encoded_path}#{raw_anchor}" if sep_anchor else encoded_path
    new_dest = f"<{new_core}>{title_suffix}" if use_angles else f"{new_core}{title_suffix}"
    return f"{embed}[{label}]({new_dest})"


def rewrite_body_links(
    body: str,
    src_abs: Path,
    effective_src_abs: Path,
    idx: cc.VaultIndex,
    rename_map: dict[str, str],
    new_stem_counts: dict[str, int],
) -> tuple[str, int]:
    """Single-pass math/code-aware rewriting of Markdown & Wikilink references in body text."""
    if not rename_map or ("[[" not in body and "](" not in body):
        return body, 0

    masked = cc.mask_non_link_spans(body)
    replacements: list[tuple[int, int, str]] = []

    if "[[" in masked:
        for m in cc.WIKI_LINK_RE.finditer(masked):
            orig = body[m.start():m.end()]
            om = cc.WIKI_LINK_RE.match(orig)
            if not om:
                continue
            new_str = _rewrite_wikilink_match(om, idx, rename_map, new_stem_counts)
            if new_str != orig:
                replacements.append((m.start(), m.end(), new_str))

    if "](" in masked:
        for m in cc.MD_LINK_RE.finditer(masked):
            orig = body[m.start():m.end()]
            new_str = _rewrite_md_link_match(orig, src_abs, effective_src_abs, idx, rename_map)
            if new_str != orig:
                replacements.append((m.start(), m.end(), new_str))

    if not replacements:
        return body, 0

    replacements.sort(key=lambda r: r[0])
    out_parts: list[str] = []
    cursor = 0
    count = 0
    for s, e, rep in replacements:
        if s < cursor:
            continue
        out_parts.append(body[cursor:s])
        out_parts.append(rep)
        cursor = e
        count += 1
    out_parts.append(body[cursor:])
    return "".join(out_parts), count


def rewrite_markdown_document(
    text: str,
    src_abs: Path,
    effective_src_abs: Path,
    idx: cc.VaultIndex,
    rename_map: dict[str, str],
    new_stem_counts: dict[str, int],
) -> tuple[str, int]:
    """Rewrite renamed file references in both YAML frontmatter and Markdown body."""
    if not rename_map:
        return text, 0

    fm, body = cc.split_frontmatter(text)
    total_count = 0

    new_fm = fm
    if fm is not None and "[[" in fm:
        def _rep_wiki(m: re.Match[str]) -> str:
            nonlocal total_count
            rep = _rewrite_wikilink_match(m, idx, rename_map, new_stem_counts)
            if rep != m.group(0):
                total_count += 1
            return rep

        new_fm = cc.WIKI_LINK_RE.sub(_rep_wiki, fm)

    new_body, body_count = rewrite_body_links(
        body, src_abs, effective_src_abs, idx, rename_map, new_stem_counts
    )
    total_count += body_count

    if total_count == 0:
        return text, 0
    if new_fm is None:
        return new_body, total_count
    return f"---\n{new_fm}\n---\n{new_body}", total_count


def _rewrite_canvas_path_value(
    raw_val: str,
    idx: cc.VaultIndex,
    rename_map: dict[str, str],
) -> str:
    t_path, sep_anchor, anchor = raw_val.strip().partition("#")
    decoded = unquote(t_path)
    had_prefix = decoded.startswith(f"{idx.output_dir}/")
    rel = decoded[len(idx.output_dir) + 1:] if had_prefix else decoded.lstrip("/")
    if rel not in rename_map:
        return raw_val
    new_rel = rename_map[rel]
    out = f"{idx.output_dir}/{new_rel}" if had_prefix else new_rel
    if sep_anchor:
        out += f"#{anchor}"
    return out


def rewrite_canvas_document(
    raw_text: str,
    src_abs: Path,
    effective_src_abs: Path,
    idx: cc.VaultIndex,
    rename_map: dict[str, str],
    new_stem_counts: dict[str, int],
) -> tuple[str, int]:
    """Rewrite `file`, `mathmap_file`, and `text` node links inside a Canvas JSON file."""
    if not rename_map:
        return raw_text, 0
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError:
        return raw_text, 0

    count = 0
    for node in data.get("nodes", []):
        if node.get("type") == "file" and isinstance(node.get("file"), str):
            new_f = _rewrite_canvas_path_value(node["file"], idx, rename_map)
            if new_f != node["file"]:
                node["file"] = new_f
                count += 1
        if isinstance(node.get("mathmap_file"), str):
            new_mf = _rewrite_canvas_path_value(node["mathmap_file"], idx, rename_map)
            if new_mf != node["mathmap_file"]:
                node["mathmap_file"] = new_mf
                count += 1
        if node.get("type") == "text" and isinstance(node.get("text"), str):
            new_t, c = rewrite_body_links(
                node["text"], src_abs, effective_src_abs, idx, rename_map, new_stem_counts
            )
            if c > 0:
                node["text"] = new_t
                count += c

    if count == 0:
        return raw_text, 0
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n", count


# ---------------------------------------------------------------------------
# .mathmap-linker/ registry & ledger synchronization for renames + backfills
# ---------------------------------------------------------------------------

def _sync_all_metadata(
    tx: cc.TransactionManager,
    idx: cc.VaultIndex,
    rename_map: dict[str, str],
    answer_renames: list[sa.RenamePlanItem],
    new_knums: dict[str, int],
    new_stem_counts: dict[str, int],
) -> dict[str, int]:
    """Sync all `.mathmap-linker/` ledgers, ownership JSONs, reviews, contributions, and registries."""
    stats = {
        "exercise_ledger_updated": 0,
        "knowledge_ledger_updated": 0,
        "concept_ownership_updated": 0,
        "article_reviews_updated": 0,
        "contributions_updated": 0,
        "canvas_registry_updated": 0,
        "source_canvas_registry_updated": 0,
        "import_registry_updated": 0,
    }
    linker = idx.linker_dir
    out_prefix = f"{idx.output_dir}/"
    vrel_rename_map = {f"{out_prefix}{old}": f"{out_prefix}{new}" for old, new in rename_map.items()}

    registry_path = linker / "import-registry.json"
    pre_registered = json.loads(registry_path.read_text(encoding="utf-8")).get("files", {}) if registry_path.is_file() else {}
    idx.load_atom_ids()

    def sync_reviewed_knowledge_binding(data: dict[str, Any]) -> bool:
        changed = False
        for key in ("knowledge_path", "kp_file"):
            if data.get(key) in vrel_rename_map:
                data[key] = vrel_rename_map[data[key]]
                changed = True
        recorded_body_hash = data.get("article_sha256")
        kid = str(data.get("knowledge_id") or "")
        old_rel = idx.id_to_rel.get(kid)
        if not recorded_body_hash or not old_rel:
            return changed
        old_abs = idx.mathmap_root / old_rel
        old_bytes = tx.record.modified.get(old_abs.resolve())
        if old_bytes is None:
            return changed
        old_vrel = f"{idx.output_dir}/{old_rel}"
        if pre_registered.get(old_vrel) != cc.sha256_bytes(old_bytes):
            raise ValueError("Cannot refresh reviewed body binding over registry drift: " + old_vrel)
        new_rel = rename_map.get(old_rel, old_rel)
        new_abs = idx.mathmap_root / new_rel
        old_text = old_bytes.decode("utf-8")
        _, old_body = cc.split_frontmatter(old_text)
        _, new_body = cc.split_frontmatter(new_abs.read_text(encoding="utf-8"))
        if recorded_body_hash != cc.sha256_text(old_body.strip()):
            raise ValueError("Cannot refresh stale article body review: " + old_vrel)
        expected, _ = rewrite_markdown_document(old_text, old_abs, new_abs, idx, rename_map, new_stem_counts)
        _, expected_body = cc.split_frontmatter(expected)
        if expected_body.strip() != new_body.strip():
            raise ValueError("Reviewed body change exceeds mechanical link rewrite: " + old_vrel)
        new_hash = cc.sha256_text(new_body.strip())
        if new_hash != recorded_body_hash:
            data["article_sha256"] = new_hash
            changed = True
        return changed

    # 1. exercise-number-ledger.json
    ex_ledger_path = linker / "exercise-number-ledger.json"
    if answer_renames and ex_ledger_path.is_file():
        data = json.loads(ex_ledger_path.read_text(encoding="utf-8"))
        by_old_id = {r.old_id: r for r in answer_renames if r.old_id and r.new_id}
        redirects = data.setdefault("id_redirects", {})
        changed = False
        for _, entry in data.get("assignments", {}).items():
            if not isinstance(entry, dict) or entry.get("kind") != "answer":
                continue
            cur_id = str(entry.get("id") or "")
            if cur_id in by_old_id:
                item = by_old_id[cur_id]
                entry.setdefault("legacy_id", cur_id)
                entry["id"] = item.new_id
                if item.question_id:
                    entry["question_id"] = item.question_id
                if item.answer_index is not None:
                    entry["answer_index"] = item.answer_index
                redirects[cur_id] = item.new_id
                stats["exercise_ledger_updated"] += 1
                changed = True
        if changed:
            tx.write_text(ex_ledger_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")

    # 2. knowledge-number-ledger.json (append-only)
    kn_ledger_path = linker / "knowledge-number-ledger.json"
    if new_knums and kn_ledger_path.is_file():
        data = json.loads(kn_ledger_path.read_text(encoding="utf-8"))
        assignments = data.setdefault("assignments", {})
        next_num = int(data.get("next_number", 1))
        changed = False
        for kid, knum in sorted(new_knums.items()):
            if kid not in assignments:
                assignments[kid] = {"number": knum, "status": "active"}
                next_num = max(next_num, knum + 1)
                stats["knowledge_ledger_updated"] += 1
                changed = True
        if changed:
            data["next_number"] = next_num
            tx.write_text(kn_ledger_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")

    # 3. concept-ownership/*.json
    co_dir = linker / "concept-ownership"
    if vrel_rename_map and co_dir.is_dir():
        for jf in sorted(co_dir.glob("*.json")):
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
            changed = sync_reviewed_knowledge_binding(data)
            focus = data.get("focus")
            if isinstance(focus, dict) and focus.get("path") in vrel_rename_map:
                focus["path"] = vrel_rename_map[focus["path"]]
                changed = True
            for c in data.get("concepts", []):
                if isinstance(c, dict) and isinstance(c.get("path"), str):
                    if c["path"] in vrel_rename_map:
                        c["path"] = vrel_rename_map[c["path"]]
                        changed = True
            if changed:
                tx.write_text(jf, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                stats["concept_ownership_updated"] += 1

    # 4. article-reviews/*.json
    ar_dir = linker / "article-reviews"
    if vrel_rename_map and ar_dir.is_dir():
        for jf in sorted(ar_dir.glob("*.json")):
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
            changed = sync_reviewed_knowledge_binding(data)
            focus = data.get("focus")
            if isinstance(focus, dict) and isinstance(focus.get("path"), str):
                if focus["path"] in vrel_rename_map:
                    focus["path"] = vrel_rename_map[focus["path"]]
                    changed = True
            for c in data.get("concepts", []):
                if isinstance(c, dict) and isinstance(c.get("path"), str):
                    if c["path"] in vrel_rename_map:
                        c["path"] = vrel_rename_map[c["path"]]
                        changed = True
            if changed:
                tx.write_text(jf, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                stats["article_reviews_updated"] += 1

    # 5. knowledge-contributions.json
    contrib_path = linker / "knowledge-contributions.json"
    if contrib_path.is_file():
        cdata = json.loads(contrib_path.read_text(encoding="utf-8"))
        pages = cdata.get("pages", {})
        changed = False
        # Snapshot renamed entries first so chains/swaps never clobber each other
        migrated_pages: list[tuple[str, str, Any]] = []
        for old_vrel in list(pages.keys()):
            if old_vrel in vrel_rename_map:
                migrated_pages.append((old_vrel, vrel_rename_map[old_vrel], pages.pop(old_vrel)))
        for old_vrel, new_vrel, entry in migrated_pages:
            pages[new_vrel] = entry
            changed = True
        # Update hashes & contribution markdown links for both migrated and in-place updated pages
        rev_vrel_map = {v: k for k, v in vrel_rename_map.items()}
        for cur_vrel, entry in list(pages.items()):
            old_vrel = rev_vrel_map.get(cur_vrel, cur_vrel)
            pre_hash = tx.record.pre_hashes_vault_rel.get(old_vrel)
            new_hash = tx.record.post_hashes_vault_rel.get(cur_vrel)
            if new_hash is not None and entry.get("rendered_sha256") == pre_hash:
                full_text = (idx.vault / cur_vrel).read_text(encoding="utf-8")
                base_text = cc.CONTRIB_BLOCK_RE.sub("", full_text).rstrip() + "\n"
                entry["base"] = base_text
                entry["base_sha256"] = cc.sha256_text(base_text)
                entry["rendered_sha256"] = new_hash
                if rename_map and isinstance(entry.get("contributions"), dict):
                    page_abs = idx.vault / old_vrel
                    eff_abs = idx.vault / cur_vrel
                    for cobj in entry["contributions"].values():
                        if isinstance(cobj, dict) and isinstance(cobj.get("markdown"), str):
                            rew_md, cnt = rewrite_body_links(
                                cobj["markdown"], page_abs, eff_abs, idx, rename_map, new_stem_counts
                            )
                            if cnt > 0:
                                cobj["markdown"] = rew_md
                stats["contributions_updated"] += 1
                changed = True
        if changed:
            tx.write_text(contrib_path, json.dumps(cdata, ensure_ascii=False, indent=2) + "\n")

    # 6. source-canvas-registry.json
    scr_path = linker / "source-canvas-registry.json"
    if vrel_rename_map and scr_path.is_file():
        sdata = json.loads(scr_path.read_text(encoding="utf-8"))
        changed = False
        for src_obj in sdata.get("sources", {}).values():
            if not isinstance(src_obj, dict):
                continue
            cmap = src_obj.get("canvas_map")
            if isinstance(cmap, dict):
                for k, v in list(cmap.items()):
                    if isinstance(v, str) and v in vrel_rename_map:
                        cmap[k] = vrel_rename_map[v]
                        stats["source_canvas_registry_updated"] += 1
                        changed = True
        if changed:
            tx.write_text(scr_path, json.dumps(sdata, ensure_ascii=False, indent=2) + "\n")

    # 7. canvas-registry.json
    creg_path = linker / "canvas-registry.json"
    if creg_path.is_file():
        crdata = json.loads(creg_path.read_text(encoding="utf-8"))
        cfiles = crdata.get("files", {})
        changed = False
        migrated_c: list[tuple[str, str, str]] = []
        for old_vrel, new_vrel in vrel_rename_map.items():
            if old_vrel.endswith(".canvas") and old_vrel in cfiles:
                migrated_c.append((old_vrel, new_vrel, cfiles.pop(old_vrel)))
        migrated_c_targets: set[str] = set()
        for old_vrel, new_vrel, old_reg_hash in migrated_c:
            pre_hash = tx.record.pre_hashes_vault_rel.get(old_vrel)
            new_hash = tx.record.post_hashes_vault_rel.get(new_vrel)
            cfiles[new_vrel] = new_hash if (new_hash and old_reg_hash == pre_hash) else old_reg_hash
            migrated_c_targets.add(new_vrel)
            stats["canvas_registry_updated"] += 1
            changed = True
        for vrel, new_hash in list(tx.record.post_hashes_vault_rel.items()):
            if not vrel.endswith(".canvas") or vrel not in cfiles or vrel in migrated_c_targets:
                continue
            pre_hash = tx.record.pre_hashes_vault_rel.get(vrel)
            if cfiles.get(vrel) == pre_hash and cfiles.get(vrel) != new_hash:
                cfiles[vrel] = new_hash
                stats["canvas_registry_updated"] += 1
                changed = True
        if changed:
            tx.write_text(creg_path, json.dumps(crdata, ensure_ascii=False, indent=2) + "\n")

    # 8. import-registry.json
    ireg_path = linker / "import-registry.json"
    if ireg_path.is_file():
        irdata = json.loads(ireg_path.read_text(encoding="utf-8"))
        ifiles = irdata.get("files", {})
        ireg_vrel = tx._vault_rel(ireg_path)
        changed = False
        migrated_i: list[tuple[str, str, str]] = []
        for old_vrel, new_vrel in vrel_rename_map.items():
            if old_vrel in ifiles:
                migrated_i.append((old_vrel, new_vrel, ifiles.pop(old_vrel)))
        migrated_i_targets: set[str] = set()
        for old_vrel, new_vrel, old_reg_hash in migrated_i:
            pre_hash = tx.record.pre_hashes_vault_rel.get(old_vrel)
            new_hash = tx.record.post_hashes_vault_rel.get(new_vrel)
            ifiles[new_vrel] = new_hash if (new_hash and old_reg_hash == pre_hash) else old_reg_hash
            migrated_i_targets.add(new_vrel)
            stats["import_registry_updated"] += 1
            changed = True
        for vrel, new_hash in list(tx.record.post_hashes_vault_rel.items()):
            if vrel == ireg_vrel or vrel not in ifiles or vrel in migrated_i_targets:
                continue
            pre_hash = tx.record.pre_hashes_vault_rel.get(vrel)
            if ifiles.get(vrel) == pre_hash and ifiles.get(vrel) != new_hash:
                ifiles[vrel] = new_hash
                stats["import_registry_updated"] += 1
                changed = True
        if changed:
            tx.write_text(ireg_path, json.dumps(irdata, ensure_ascii=False, indent=2) + "\n")

    return stats


# ---------------------------------------------------------------------------
# Main transactional orchestration
# ---------------------------------------------------------------------------

def run_normalizer(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    scopes: list[str] | None = None,
    do_answers: bool = True,
    do_atoms: bool = True,
    do_properties: bool = True,
    prefix_overrides: dict[str, str] | None = None,
    skip_collisions: bool = False,
    apply: bool = False,
    backup_dir: Path | None = None,
    sync_registry: bool = False,
) -> dict[str, Any]:
    """Plan and optionally transactionally apply filename & static YAML normalization."""
    idx = cc.VaultIndex(vault, output_dir=output_dir)
    idx.load_atom_ids()  # Preserve pre-mutation identity paths for hash-bound metadata refresh.

    ans_renames: list[sa.RenamePlanItem] = []
    atom_renames: list[sa.RenamePlanItem] = []
    prop_plans: list[sa.PropertyPlanItem] = []
    anomalies: dict[str, list[dict[str, Any]]] = {"answers": [], "atoms": [], "properties": []}

    if do_answers:
        ans_renames, anomalies["answers"], _ = sa.plan_answer_renames(idx, scopes=scopes)
    if do_atoms:
        atom_renames, anomalies["atoms"], _ = sa.plan_atom_renames(
            idx, scopes=scopes, prefix_overrides=prefix_overrides
        )
    if do_properties:
        prop_plans, anomalies["properties"], _ = sa.plan_property_updates(idx, scopes=scopes)

    planned_renames = ans_renames + atom_renames
    collisions = sa.detect_rename_collisions(idx, planned_renames)

    skipped_due_to_collision: list[dict[str, Any]] = []
    if collisions:
        if not skip_collisions:
            return {
                "status": "blocked_by_collisions",
                "mode": "apply" if apply else "dry-run",
                "collisions": collisions,
                "anomalies": anomalies,
                "summary": {
                    "renames_planned": len(planned_renames),
                    "property_files_planned": len(prop_plans),
                    "collision_count": len(collisions),
                },
            }
        colliding_srcs: set[str] = set()
        for col in collisions:
            colliding_srcs.update(col.get("sources", []))
        kept: list[sa.RenamePlanItem] = []
        for item in planned_renames:
            if item.old_rel in colliding_srcs:
                skipped_due_to_collision.append(asdict(item))
            else:
                kept.append(item)
        planned_renames = kept
        ans_renames = [r for r in ans_renames if r.old_rel not in colliding_srcs]
        atom_renames = [r for r in atom_renames if r.old_rel not in colliding_srcs]

    rename_map: dict[str, str] = {r.old_rel: r.new_rel for r in planned_renames}
    new_rel_set: set[str] = set(rename_map.values())

    # Precompute post-rename stem frequencies for Obsidian shortest-path wikilink disambiguation
    new_stem_counts: dict[str, int] = {}
    for rel in idx.md_rels | idx.canvas_rels:
        eff = rename_map.get(rel, rel)
        st = Path(eff).stem
        new_stem_counts[st] = new_stem_counts.get(st, 0) + 1

    # Map answer renames to parent question answer_ids updates & answer YAML id updates
    ans_item_by_old_rel = {r.old_rel: r for r in ans_renames}
    ans_id_map: dict[str, str] = {
        r.old_id: r.new_id for r in ans_renames if r.old_id and r.new_id
    }
    affected_qids: set[str] = {r.question_id for r in ans_renames if r.question_id}

    prop_by_rel: dict[str, sa.PropertyPlanItem] = {p.rel: p for p in prop_plans}

    # Stage all transformed file contents in memory before any disk write
    staged_md_writes: dict[str, str] = {}   # target_rel -> final text
    staged_canvas_writes: dict[str, str] = {}
    ref_files_touched = 0
    total_ref_rewrites = 0
    prop_files_applied = 0
    q_answer_ids_synced = 0
    a_id_synced = 0
    new_knums: dict[str, int] = {}

    for src_rel in sorted(idx.md_rels):
        src_abs = idx.mathmap_root / src_rel
        eff_rel = rename_map.get(src_rel, src_rel)
        eff_abs = idx.mathmap_root / eff_rel

        orig_text = src_abs.read_text(encoding="utf-8", errors="ignore")
        cur_text = orig_text
        changed = False

        # Step A: Static YAML property normalization (strictly orthogonal to Module 3)
        pplan = prop_by_rel.get(src_rel)
        if pplan is not None:
            schema = sa.STATIC_SCHEMAS[pplan.schema_key]
            updated = normalize_static_frontmatter(
                cur_text,
                standard_order=schema["standard_order"],
                remove_keys=set(pplan.remove_keys),
                add_or_update=pplan.add_or_update,
                reorder=pplan.reorder_needed or bool(pplan.add_or_update) or bool(pplan.remove_keys),
            )
            if updated != cur_text:
                cur_text = updated
                changed = True
                prop_files_applied += 1
                if pplan.schema_key == "知识点" and "knowledge_number" in pplan.add_or_update:
                    ym = cc.get_yaml_map(cur_text)
                    kid = str(ym.get("id") or "")
                    if kid:
                        new_knums[kid] = int(pplan.add_or_update["knowledge_number"])

        # Step B: Sync answer file YAML `id` when answer is renamed
        aitem = ans_item_by_old_rel.get(src_rel)
        if aitem is not None and aitem.new_id:
            updated = normalize_static_frontmatter(
                cur_text,
                standard_order=sa.STATIC_SCHEMAS["习题/解析"]["standard_order"],
                add_or_update={"id": aitem.new_id},
                reorder=False,
            )
            if updated != cur_text:
                cur_text = updated
                changed = True
                a_id_synced += 1

        # Step C: Sync parent Question YAML `answer_ids` when any of its answers are renamed
        if affected_qids and cc.category_of(src_rel) == "习题":
            qstem = src_abs.stem
            if qstem in affected_qids:
                ym = cc.get_yaml_map(cur_text)
                cur_aids = ym.get("answer_ids")
                if isinstance(cur_aids, list) and cur_aids:
                    new_aids = [ans_id_map.get(str(x), str(x)) for x in cur_aids]
                    if new_aids != [str(x) for x in cur_aids]:
                        updated = normalize_static_frontmatter(
                            cur_text,
                            standard_order=sa.STATIC_SCHEMAS["习题"]["standard_order"],
                            add_or_update={"answer_ids": new_aids},
                            reorder=False,
                        )
                        if updated != cur_text:
                            cur_text = updated
                            changed = True
                            q_answer_ids_synced += 1

        # Step D: Rewrite links/embeds pointing to any renamed files
        if rename_map:
            rewritten, rcount = rewrite_markdown_document(
                cur_text, src_abs, eff_abs, idx, rename_map, new_stem_counts
            )
            if rcount > 0:
                cur_text = rewritten
                changed = True
                ref_files_touched += 1
                total_ref_rewrites += rcount

        if changed or eff_rel != src_rel:
            staged_md_writes[eff_rel] = cur_text

    # Rewrite Canvas files referencing renamed files (or renamed canvases themselves)
    canvas_files_touched = 0
    canvas_ref_rewrites = 0
    for src_rel in sorted(idx.canvas_rels):
        src_abs = idx.mathmap_root / src_rel
        eff_rel = rename_map.get(src_rel, src_rel)
        eff_abs = idx.mathmap_root / eff_rel

        orig_text = src_abs.read_text(encoding="utf-8", errors="ignore")
        cur_text = orig_text
        if rename_map:
            cur_text, ccount = rewrite_canvas_document(
                orig_text, src_abs, eff_abs, idx, rename_map, new_stem_counts
            )
            if ccount > 0:
                canvas_files_touched += 1
                canvas_ref_rewrites += ccount

        if cur_text != orig_text or eff_rel != src_rel:
            staged_canvas_writes[eff_rel] = cur_text

    result: dict[str, Any] = {
        "status": "dry_run_ok" if not apply else "applied",
        "mode": "apply" if apply else "dry-run",
        "vault": str(idx.vault),
        "output_dir": output_dir,
        "scopes": scopes or [],
        "summary": {
            "renames_executed": len(planned_renames),
            "answer_renames": len(ans_renames),
            "atom_and_canvas_renames": len(atom_renames),
            "skipped_collisions": len(skipped_due_to_collision),
            "property_files_updated": prop_files_applied,
            "question_answer_ids_synced": q_answer_ids_synced,
            "answer_yaml_ids_synced": a_id_synced,
            "markdown_ref_files_updated": ref_files_touched,
            "markdown_ref_rewrites": total_ref_rewrites,
            "canvas_files_updated": canvas_files_touched,
            "canvas_ref_rewrites": canvas_ref_rewrites,
            "total_md_writes": len(staged_md_writes),
            "total_canvas_writes": len(staged_canvas_writes),
            "new_knowledge_numbers_allocated": len(new_knums),
        },
        "anomalies": anomalies,
        "skipped_due_to_collision": skipped_due_to_collision,
        "rename_map": rename_map,
    }

    if not apply:
        return result

    if backup_dir is None:
        raise ValueError("--backup <dir> is required when --apply is set.")

    tx = cc.TransactionManager(idx.vault, backup_dir=backup_dir, output_dir=output_dir)
    try:
        # 1. Back up ALL old paths of renamed files first (handles chains/swaps cleanly)
        for old_rel in sorted(rename_map.keys()):
            tx.backup_file(idx.mathmap_root / old_rel)

        # 2. Write all staged Markdown & Canvas targets
        for eff_rel, content in sorted(staged_md_writes.items()):
            tx.write_text(idx.mathmap_root / eff_rel, content)
        for eff_rel, content in sorted(staged_canvas_writes.items()):
            tx.write_text(idx.mathmap_root / eff_rel, content)

        # 3. Delete old paths that are NOT also destination paths of another rename
        deleted_old_vrels: set[str] = set()
        for old_rel in sorted(rename_map.keys()):
            if old_rel not in new_rel_set:
                old_abs = idx.mathmap_root / old_rel
                tx.delete_file(old_abs)
                deleted_old_vrels.add(f"{output_dir}/{old_rel}")

        # 4. Sync `.mathmap-linker/` ledgers, ownerships, reviews, contributions, registries
        if sync_registry:
            result["registry_sync"] = _sync_all_metadata(
                tx,
                idx,
                rename_map=rename_map,
                answer_renames=ans_renames,
                new_knums=new_knums,
                new_stem_counts=new_stem_counts,
            )

            if output_dir == "KnowledgeGraph":
                result["registry_sync"]["cardification_lessons"] = tx.sync_cardification_provenance()

        # 5. Git safety gate: ensure ZERO unexpected deletions outside planned renames
        unexpected_deletes = tx.verify_git_safety(allowed_deletes=deleted_old_vrels)
        if unexpected_deletes:
            tx.rollback()
            result["status"] = "rolled_back_unexpected_git_deletions"
            result["unexpected_deletions"] = unexpected_deletes
            return result

        # 6. Persist permanent rename-map.json beside backup_dir
        if rename_map:
            rmap_path = backup_dir.resolve().parent / "rename-map.json"
            cc.atomic_write_json(
                rmap_path,
                {
                    "vault": str(idx.vault),
                    "output_dir": output_dir,
                    "count": len(rename_map),
                    "rename_map": rename_map,
                    "answer_id_map": ans_id_map,
                },
            )
            result["rename_map_file"] = str(rmap_path)

    except Exception as exc:
        tx.rollback()
        result["status"] = "rolled_back_error"
        result["error"] = str(exc)
        raise

    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Transactional filename & static YAML metadata normalizer for Mathmap (Module 4)."
    )
    ap.add_argument("vault", help="Vault root containing Mathmap/")
    ap.add_argument("--output-dir", default="Mathmap")
    ap.add_argument("--scope", action="append", help="Restrict normalization to scope path(s) under Mathmap/")
    ap.add_argument("--only-answers", action="store_true", help="Only rename `习题/解析/A*.md` and sync `Q` links/IDs")
    ap.add_argument("--only-atoms", action="store_true", help="Only normalize 6 atom/canvas `类型-名称` prefixes")
    ap.add_argument("--only-properties", action="store_true", help="Only normalize static YAML properties")
    ap.add_argument("--all", action="store_true", help="Run answers + atoms + static properties (default)")
    ap.add_argument("--prefix-overrides", help="JSON file mapping Mathmap rel path -> prefix or target filename")
    ap.add_argument(
        "--skip-collisions",
        action="store_true",
        help="Skip colliding rename sources instead of blocking the whole batch",
    )
    ap.add_argument("--dry-run", action="store_true", help="Read-only preview (default)")
    ap.add_argument("--apply", action="store_true", help="Transactionally apply changes with backup")
    ap.add_argument("--backup", help="Backup directory (required when --apply is set)")
    ap.add_argument("--sync-registry", action="store_true", help="Sync .mathmap-linker ledgers & registries")
    ap.add_argument("--report", help="Write full JSON result/plan report to path")
    args = ap.parse_args(argv)

    if args.apply and args.dry_run:
        ap.error("--apply and --dry-run are mutually exclusive")
    if args.apply and not args.backup:
        ap.error("--backup <dir> is required when --apply is set")

    if args.all or not (args.only_answers or args.only_atoms or args.only_properties):
        do_answers = do_atoms = do_properties = True
    else:
        do_answers = args.only_answers
        do_atoms = args.only_atoms
        do_properties = args.only_properties

    overrides: dict[str, str] = {}
    if args.prefix_overrides:
        overrides = json.loads(Path(args.prefix_overrides).read_text(encoding="utf-8"))

    res = run_normalizer(
        Path(args.vault),
        output_dir=args.output_dir,
        scopes=args.scope,
        do_answers=do_answers,
        do_atoms=do_atoms,
        do_properties=do_properties,
        prefix_overrides=overrides,
        skip_collisions=args.skip_collisions,
        apply=args.apply,
        backup_dir=Path(args.backup) if args.backup else None,
        sync_registry=args.sync_registry,
    )

    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Compact CLI stdout (omit huge full rename_map dict)
    compact = {k: v for k, v in res.items() if k != "rename_map"}
    compact["rename_map_count"] = len(res.get("rename_map", {}))
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    return 0 if res.get("status") in ("dry_run_ok", "applied") else 2


if __name__ == "__main__":
    raise SystemExit(main())
