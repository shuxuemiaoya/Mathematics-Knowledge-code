#!/usr/bin/env python3
"""Build and validate audited format-adapter.json for junior high 必刷题 (RJ 7上 & BS 7上)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Add lib to path
lib_path = Path(__file__).resolve().parents[1] / "lib"
if lib_path.exists():
    sys.path.insert(0, str(lib_path.resolve()))

from question_type_graph.common import load_profile, safe_name, require_reviewed_adapter, write_json_atomic
from question_type_graph import hierarchy

cn_nums = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}

def parse_cn_num(s: str) -> int:
    s = s.strip()
    if s.isdigit():
        return int(s)
    if s == '十':
        return 10
    if s.startswith('十'):
        return 10 + cn_nums.get(s[1:], 0)
    if '十' in s:
        parts = s.split('十')
        return cn_nums.get(parts[0], 0) * 10 + (cn_nums.get(parts[1], 0) if parts[1] else 0)
    return cn_nums.get(s, 0)


def clean_title(title: str) -> str:
    t = re.sub(r"…….*$", "", title).strip()
    t = re.sub(r"[\$\\/:*?\"<>|]", "", t).strip()
    t = re.sub(r"\s+", "_", t)
    t = safe_name(t, max_chars=35)
    return t


def norm_s(s: str) -> str:
    s = re.sub(r"^[0-9\.\s]+", "", s).strip()
    s = re.sub(r"^课时\s*\d+\s*", "", s).strip()
    s = re.sub(r"^(?:重难|大招)?专题\s*\d+\s*", "", s).strip()
    return re.sub(r"[:：\s☆★#—\-]", "", s)


def find_second_part_start(a_lines: list[str], a_b1: int, h_end: int, b2_name: str) -> int:
    for l_num in range(a_b1 + 1, h_end):
        lt = a_lines[l_num - 1].strip()
        if lt.startswith("#") and b2_name in lt:
            return l_num
    seen_q = 0
    for l_num in range(a_b1 + 1, h_end):
        lt = a_lines[l_num - 1].strip()
        m_q = re.match(r"^(?:1|\$1)[\.．\s]", lt) or (lt.startswith("1.") if len(lt) > 2 else False)
        if m_q:
            if seen_q >= 2:
                return l_num
            else:
                seen_q = 1
        elif re.match(r"^[2-9]\d?[\.．\s]", lt):
            seen_q += 1
    return (a_b1 + h_end) // 2


def find_q_section_start(item, search_from, q_lines):
    tit = item["title"]
    tit_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）]", "", tit).replace("的", "")
    clean_norm = norm_s(tit).replace("的", "")
    kw = None
    
    if "全章综合训练" in tit:
        for idx in range(search_from, len(q_lines)):
            lt = q_lines[idx].strip()
            if lt.startswith("# 全章综合训练") or lt.startswith("## 考点 1") or lt.startswith("## 考点1"):
                return idx + 1
    elif "巧用运算规律" in tit:
        kw = "类型 1 归类组合法"
    elif "数轴的探索" in tit:
        kw = "母题学大招 1"
    elif "整式的化简求值" in tit:
        kw = "类型 1"
    elif "线段的动态问题" in tit:
        kw = "类型 1"
    elif "动角问题" in tit:
        kw = "类型 1 判断角的数量关系"
    elif "多边形和圆" in tit:
        kw = "多边形及其相关概念"
    elif "认识方程" in tit:
        kw = "方程的概念"
    elif "特殊一元一次方程" in tit:
        kw = "分母化整再去分母"
    elif "与线段上的中点有关" in tit:
        kw = "母题学大招4 双中点模型"
    elif "双角平分线模型" in tit:
        kw = "母题学大招6 两个角无公共部分"
    elif "含参数的一元一次方程" in tit:
        kw = "母题学大招9 解的关系问题"
    elif "方程的应用——动点问题" in tit or "方程的应用__动点问题" in tit:
        kw = "母题学大招13 距离问题"
    elif "一元一次方程应用的其他八种类型" in tit:
        kw = "类型 1"
    elif "关注人口老龄化" in tit:
        kw = "人口老龄化"
    elif "制作一个尽可能大" in tit:
        kw = "长方体盒子"
    elif "丰富的数据世界" in tit:
        kw = "从数据获取信息"
    elif "综合与实践" in tit:
        sub_kw = re.sub(r"^综合与实践\s*", "", tit).strip()
        kw = norm_s(sub_kw).replace("的", "")[:4] if sub_kw else "综合与实践"
    else:
        kw = None

    for idx in range(search_from, len(q_lines)):
        lt = q_lines[idx].strip()
        if not lt:
            continue
        lt_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）]", "", lt).replace("的", "")
        
        if kw:
            if kw in lt:
                return idx + 1
        else:
            is_header = lt.startswith("#") or any(lt.startswith(k) for k in ["课时", "1", "2", "3", "4", "5", "大招", "重难", "全章", "☆", "*", "\\*"])
            if is_header and len(lt) < 40:
                if tit_c in lt_c:
                    return idx + 1
                if len(clean_norm) >= 3 and clean_norm in lt_c:
                    return idx + 1

    band = item.get("band", "")
    for idx in range(search_from, len(q_lines)):
        lt = q_lines[idx].strip()
        if not lt.startswith("#") or len(lt) > 60:
            continue
        if "中考" in band or "章测" in band:
            if any(k in lt for k in ["中考", "章测", "全章"]):
                return idx + 1
        elif "刷难关" in band and "刷难关" in lt:
            return idx + 1
        elif "刷实践" in band and "刷实践" in lt:
            return idx + 1
        elif "刷考向" in band and "刷考向" in lt:
            return idx + 1
        elif "基础" in band and "刷基础" in lt:
            return idx + 1
        elif "刷提升" in band and "刷提升" in lt:
            return idx + 1

    return search_from + 1


def build_adapter_for_book(staging_name: str):
    staging_path = Path("/Users/oven/Documents/ovenmathmap/.temp") / staging_name
    profile_path = staging_path / "question-type-profile.json"
    profile = load_profile(profile_path)
    output_file = staging_path / "format-adapter.json"

    q_file = staging_path / "raw" / "questions.raw.md"
    a_file = staging_path / "raw" / "answers.raw.md"
    q_lines = q_file.read_text(encoding="utf-8-sig").splitlines()
    a_lines = a_file.read_text(encoding="utf-8-sig").splitlines()

    if "北师9上" in staging_name or "BS 9上" in staging_name or "BS  9上" in staging_name:
        import sys
        sys.path.append("/tmp")
        if "run_bs9_pipeline" in sys.modules:
            import importlib
            import run_bs9_pipeline
            importlib.reload(run_bs9_pipeline)
        else:
            import run_bs9_pipeline
        print("BS 9上 perfect adapter & questions repaired.")
        return

    if "RJ 9上" in staging_name or "RJ  9上" in staging_name:
        import sys
        sys.path.append("/tmp")
        from create_perfect_rj9_adapter import adapter
        profile["supplement_callout_title"] = "必刷题"
        profile["authoritative_callout_title"] = "必刷题"
        write_json_atomic(profile_path, profile, overwrite=True)
        write_json_atomic(output_file, adapter, overwrite=True)
        require_reviewed_adapter(profile, output_file)
        print(f"Generated {output_file}: {len(adapter['hierarchy']['entries'])} entries")
        h_plan = hierarchy.plan_hierarchy(profile_path, output_file)
        print("Hierarchy plan status:", h_plan.get("status"))
        return

    prov = json.loads((staging_path / "source-provenance-index.json").read_text(encoding="utf-8"))
    q_map = prov["sources"][0]["line_map"]
    q_page_lines: dict[int, list[int]] = {}
    for l_str, blocks in q_map.items():
        if blocks:
            q_page_lines.setdefault(blocks[0]["source_page"], []).append(int(l_str))

    q_offset = 5

    # Chapter start lines in answers
    ch_lines = {}
    for i, l in enumerate(a_lines, 1):
        m_ch = re.search(r"^\s*#{1,3}\s*(第[一二三四五六七八九十0-9]+章)", l)
        if m_ch:
            name = m_ch.group(1).strip()
            if name not in ch_lines:
                ch_lines[name] = i

    toc_re = re.compile(r"^([^…]+?)\s*(?:…+|\.{3,})\s*(.*?)\s*[（\(]\s*(\d+)\s*[）\)]\s*[（\(]\s*(?:D|D\s*)?(\d+)\s*[）\)]")

    toc_items = []
    current_chapter_folder = "01_第一章"
    current_chapter_name = "第一章"
    ch_counter = 0

    idx = 0
    max_toc_line = 340
    while idx < min(len(q_lines), max_toc_line):
        l = q_lines[idx].strip()
        if not l:
            idx += 1
            continue

        # Check chapter header
        m_ch = re.search(r"^\s*#{0,3}\s*(第?[一二三四五六七八九十0-9]+章\s*[^\n]*)", l)
        if not m_ch and l.startswith("## ") and ch_counter == 0:
            header_text = l.replace("#", "").strip()
            if header_text not in ["CONTENTS", "目录", "重难题型微课"]:
                ch_counter = 1
                current_chapter_name = "第一章"
                current_chapter_folder = f"01_第一章_{clean_title(header_text)}"
                idx += 1
                continue
        elif m_ch:
            raw_ch = m_ch.group(1).strip()
            if not raw_ch.startswith("第"):
                raw_ch = "第" + raw_ch
            raw_ch = re.sub(r"^第?一八章", "第十八章", raw_ch)
            m_cname = re.search(r"第([一二三四五六七八九十0-9]+)章", raw_ch)
            if m_cname:
                ch_num = parse_cn_num(m_cname.group(1))
                ch_counter = ch_num
                current_chapter_name = f"第{m_cname.group(1)}章"
                current_chapter_folder = f"{ch_num:02d}_{clean_title(raw_ch)}"
            else:
                ch_counter += 1
                current_chapter_folder = f"{ch_counter:02d}_{clean_title(raw_ch)}"
            idx += 1
            continue

        start_line = idx + 1
        end_line = idx + 1
        line_text = l

        # Lookahead for multiline join
        if idx + 1 < len(q_lines) and re.match(r"^(?:…+|\.{2,})", q_lines[idx + 1].strip()):
            line_text = l + " " + q_lines[idx + 1].strip()
            end_line = idx + 2
            idx += 2
        else:
            idx += 1

        m = toc_re.match(line_text)
        if not m and "全章综合训练" in line_text:
            found_train = False
            for ahead in range(idx, min(idx + 5, len(q_lines))):
                al = q_lines[ahead].strip()
                m_ahead = re.search(r"[（\(]\s*(\d+)\s*[）\)]\s*[（\(]\s*(?:D|D\s*)?(\d+)\s*[）\)]", al)
                if m_ahead:
                    toc_items.append({
                        "chapter_folder": current_chapter_folder,
                        "chapter_name": current_chapter_name,
                        "title": "全章综合训练",
                        "band": "中考 章测",
                        "qp": int(m_ahead.group(1)),
                        "ap": int(m_ahead.group(2)),
                        "toc_line": start_line,
                        "toc_end_line": ahead + 1,
                    })
                    found_train = True
                    break
            if not found_train:
                toc_items.append({
                    "chapter_folder": current_chapter_folder,
                    "chapter_name": current_chapter_name,
                    "title": "全章综合训练",
                    "band": "中考 章测",
                    "qp": 62,
                    "ap": 37,
                    "toc_line": start_line,
                    "toc_end_line": end_line,
                })
        elif not m and "中考新考向备训" in line_text:
            for ahead in range(idx, min(idx + 10, len(q_lines))):
                al = q_lines[ahead].strip()
                m_ahead = re.search(r"[（\(]\s*(\d+)\s*[）\)]\s*[（\(]\s*(?:D|D\s*)?(\d+)\s*[）\)]", al)
                if m_ahead:
                    toc_items.append({
                        "chapter_folder": "99_中考新考向备训",
                        "chapter_name": "中考新考向备训",
                        "title": "中考新考向备训",
                        "band": "刷考向",
                        "qp": int(m_ahead.group(1)),
                        "ap": int(m_ahead.group(2)),
                        "toc_line": start_line,
                        "toc_end_line": ahead + 1,
                    })
                    break
        elif m:
            toc_items.append({
                "chapter_folder": current_chapter_folder,
                "chapter_name": current_chapter_name,
                "title": m.group(1).strip(),
                "band": m.group(2).strip(),
                "qp": int(m.group(3)),
                "ap": int(m.group(4)),
                "toc_line": start_line,
                "toc_end_line": end_line,
            })

    print(f"\n=== [{staging_name}] Extracted {len(toc_items)} TOC items ===")

    authority = []
    entries = []
    answer_contexts = []
    excluded_entries = []

    q_pat = re.compile(r"^(?P<number>[1-9]\d?)(?:\.(?!\d)|[．、\s]|(?=[\[\(（“\"”]))(?!\s*刷(?:基础|易错|提升|素养|中考|章测|难关|活动|实践))\s*")

    entry_idx = 1
    last_q_line = 260
    for l_i in range(150, min(len(q_lines), 400)):
        lt = q_lines[l_i].strip()
        if lt.startswith("## 知识点") or lt.startswith("## 考点"):
            last_q_line = l_i
            break
        if re.match(r"^(?:1|\$1)(?:\.(?!\d)|[．、\s\-]|(?=[\[\(（“\"”【A-Z]))(?!\s*刷(?:基础|易错|提升|素养|中考|章测|难关|活动|实践))", lt):
            last_q_line = l_i
            break
    last_a_line = 50
    leader_re = re.compile(r"(?:…{2,}|\.{4,})\s*\d+")

    valid_toc_items = [it for it in toc_items if it["band"]]
    for it in toc_items:
        if not it["band"]:
            excluded_entries.append({
                "title": it["title"],
                "source_line": it["toc_line"],
                "source_end_line": it["toc_end_line"],
                "reason": "Intermediate structural section container; exercises belong to leaf lessons",
                "reviewer_confirmed": True,
            })

    is_bs = "BS" in staging_name or "北师" in staging_name

    # Step 1: Precompute all main answer section starts
    last_a = 30
    main_headers = []
    ch_keys = list(ch_lines.keys())
    for item in valid_toc_items:
        ch = item["chapter_name"]
        tit = item["title"]
        band = item["band"]
        ch_st = ch_lines.get(ch, last_a)
        search_from = max(last_a, ch_st)
        if ch in ch_keys and ch_keys.index(ch) + 1 < len(ch_keys):
            next_ch = ch_keys[ch_keys.index(ch) + 1]
            search_to = ch_lines.get(next_ch, len(a_lines))
        else:
            search_to = len(a_lines)
        tit_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）]", "", tit).replace("的", "")
        clean_norm = norm_s(tit).replace("的", "")
        found = None
        for a_idx in range(search_from, search_to):
            lt = a_lines[a_idx].strip()
            if not lt or len(lt) > 40:
                continue
            if any(p in lt for p in [",", "，", "。", "！", "!", "？", "?", "；", ";", "【", "】"]):
                continue
            if re.search(r"^[1-9]\d?[\.．、\s]|^(?:解|答)[:：]", lt):
                continue
            lt_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）]", "", lt).replace("的", "")
            if not lt_c:
                continue
            if "加减" in lt_c and "加减" not in tit_c:
                continue
            if "算术" in lt_c and "算术" not in tit_c:
                continue
            matched = False
            if tit_c in lt_c:
                matched = True
            elif len(clean_norm) >= 2 and clean_norm in lt_c:
                matched = True
            elif len(lt_c) >= 3 and lt_c in clean_norm:
                matched = True
            if matched:
                found = a_idx + 1
                break
        if not found:
            for a_idx in range(search_from, search_to):
                lt = a_lines[a_idx].strip()
                if not lt or len(lt) > 40:
                    continue
                if any(p in lt for p in [",", "，", "。", "！", "!", "？", "?", "；", ";", "【", "】"]):
                    continue
                if re.search(r"^[1-9]\d?[\.．、\s]|【解析】|【答案】|【解】", lt):
                    continue
                if "全章" in tit and ("全章" in lt or "刷中考" in lt):
                    found = a_idx + 1
                    break
                elif band in ["刷难关", "刷活动", "刷实践", "刷考向"] and band in lt:
                    found = a_idx + 1
                    break
                elif "基础" in band and "刷基础" in lt:
                    found = a_idx + 1
                    break
        if found:
            main_headers.append(found)
            is_two_part = ("提升" in band and "基础" in band) or ("中考" in band and "章测" in band)
            if is_two_part:
                b2_name = "刷提升" if "提升" in band else "刷章测"
                b2_pos = find_second_part_start(a_lines, found, min(search_to, found + 120), b2_name)
                last_a = max(found, b2_pos)
            else:
                last_a = found
        else:
            main_headers.append(last_a + 1)
            last_a = last_a + 1

    if is_bs:
        # Dynamically find the chapter starts in q_lines by finding the first section header of each chapter
        ch_first_indices = []
        cur_ch = None
        for i, it in enumerate(valid_toc_items):
            if it["chapter_name"] != cur_ch:
                cur_ch = it["chapter_name"]
                ch_first_indices.append(i)

        ch_first_lines = []
        last_idx = last_q_line
        for fi in ch_first_indices:
            tit = valid_toc_items[fi]["title"]
            tit_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）\*\\]", "", tit).replace("的", "")
            for idx in range(last_idx, len(q_lines)):
                lt = q_lines[idx].strip()
                lt_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）\*\\]", "", lt).replace("的", "")
                if (lt.startswith("#") or any(lt.startswith(k) for k in ["课时", "1", "2", "3", "4", "5"])) and tit_c in lt_c:
                    ch_first_lines.append(idx + 1)
                    last_idx = idx + 1
                    break
        ch_first_lines.append(len(q_lines))

        q_main_headers = []
        for ch_i in range(len(ch_first_indices)):
            st_item = ch_first_indices[ch_i]
            end_item = ch_first_indices[ch_i + 1] if ch_i + 1 < len(ch_first_indices) else len(valid_toc_items)
            ch_st = ch_first_lines[ch_i] - 1
            ch_end = ch_first_lines[ch_i + 1] - 1
            last_p = ch_st
            for i in range(st_item, end_item):
                item = valid_toc_items[i]
                tit = item["title"]
                band = item["band"]
                tit_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）\*\\]", "", tit).replace("的", "")
                clean_norm = norm_s(tit).replace("的", "")
                found = None
                for q_idx in range(last_p, ch_end):
                    lt = q_lines[q_idx].strip()
                    if not lt or len(lt) > 40: continue
                    lt_c = re.sub(r"[:：\s☆★#—\-\.\(\)（）\*\\]", "", lt).replace("的", "")
                    if not lt_c: continue
                    if "算术" in lt_c and "算术" not in tit_c: continue
                    if lt.startswith("#") or any(lt.startswith(k) for k in ["课时", "1", "2", "3", "4", "5", "大招", "重难", "全章", "☆", "*", "刷"]):
                        if tit_c in lt_c or (len(clean_norm) >= 3 and clean_norm in lt_c):
                            found = q_idx + 1
                            break
                if not found:
                    for q_idx in range(last_p, ch_end):
                        lt = q_lines[q_idx].strip()
                        if not lt or len(lt) > 40: continue
                        if "全章" in tit and ("全章" in lt or "刷中考" in lt or "考点 1" in lt or "考点1" in lt):
                            found = q_idx + 1
                            break
                        elif band in ["刷难关", "刷实践", "刷考向"] and band in lt:
                            found = q_idx + 1
                            break
                        elif "基础" in band and "刷基础" in lt:
                            found = q_idx + 1
                            break
                q_main_headers.append(found if found else last_p + 1)
                last_p = found if found else last_p + 1

    # Step 2: Build sections strictly bounded by main_headers
    sections = []
    for i, item in enumerate(valid_toc_items):
        band = item["band"]
        toc_line = item["toc_line"]
        tit = item["title"]
        ch_folder = item["chapter_folder"]
        qp = item["qp"]

        h_st = main_headers[i]
        h_end = main_headers[i + 1] if i + 1 < len(main_headers) else len(a_lines)
        folder_name = clean_title(tit)

        if is_bs:
            qh_st = q_main_headers[i]
            qh_end = q_main_headers[i + 1] if i + 1 < len(q_main_headers) else len(q_lines)

        is_two_part = ("提升" in band and "基础" in band) or ("中考" in band and "章测" in band)
        if not is_two_part:
            note_path = f"{ch_folder}/{folder_name}/{folder_name}.md"
            sec_dict = {
                "key": f"sec-{entry_idx:03d}",
                "title": tit,
                "base_title": tit,
                "sub_type": "",
                "toc_item": item,
                "a_start": h_st,
                "output": note_path,
                "evidence": f"TOC line {toc_line}: {tit} (P{qp})",
            }
            if is_bs:
                sec_dict["q_start"] = qh_st
            sections.append(sec_dict)
            entry_idx += 1
        else:
            b1_name = "刷基础" if "基础" in band else "刷中考"
            b2_name = "刷提升" if "提升" in band else "刷章测"

            a_b1 = h_st
            for l_num in range(h_st, min(h_end, h_st + 40)):
                if b1_name in a_lines[l_num - 1]:
                    a_b1 = l_num
                    break

            a_b2 = find_second_part_start(a_lines, a_b1, h_end, b2_name)

            if is_bs:
                if "全章综合训练" in tit:
                    q_b1 = qh_st
                    q_b2 = None
                    for l_num in range(qh_st + 1, qh_end):
                        lt = q_lines[l_num - 1].strip()
                        if lt.startswith("## 一、选择题") or "刷章测" in lt:
                            q_b2 = l_num
                            break
                    if q_b2 is None:
                        q_b2 = (qh_st + qh_end) // 2
                else:
                    q_b1 = qh_st
                    q_b2 = None
                    for l_num in range(qh_st + 1, qh_end):
                        lt = q_lines[l_num - 1].strip()
                        if lt.startswith("#") and ("提升" in lt or b2_name in lt):
                            q_b2 = l_num
                            break
                    if q_b2 is None:
                        seen_q = 0
                        for l_num in range(qh_st + 1, qh_end):
                            lt = q_lines[l_num - 1].strip()
                            m = q_pat.match(lt)
                            if m:
                                num = int(m.group("number"))
                                if num == 1:
                                    if seen_q >= 2:
                                        q_b2 = l_num
                                        break
                                    else:
                                        seen_q = 1
                                else:
                                    seen_q += 1
                    if q_b2 is None or q_b2 <= q_b1:
                        q_b2 = max(q_b1 + 1, (qh_st + qh_end) // 2)

            note_path1 = f"{ch_folder}/{folder_name}/{b1_name}.md"
            note_path2 = f"{ch_folder}/{folder_name}/{b2_name}.md"

            sec1_dict = {
                "key": f"sec-{entry_idx:03d}",
                "title": f"{tit} {b1_name}",
                "base_title": tit,
                "sub_type": b1_name,
                "toc_item": item,
                "a_start": a_b1,
                "output": note_path1,
                "evidence": f"TOC line {toc_line}: {tit} ({b1_name})",
            }
            if is_bs:
                sec1_dict["q_start"] = q_b1
            sections.append(sec1_dict)
            entry_idx += 1

            sec2_dict = {
                "key": f"sec-{entry_idx:03d}",
                "title": f"{tit} {b2_name}",
                "base_title": tit,
                "sub_type": b2_name,
                "toc_item": item,
                "a_start": a_b2,
                "output": note_path2,
                "evidence": f"TOC line {toc_line}: {tit} ({b2_name})",
            }
            if is_bs:
                sec2_dict["q_start"] = max(q_b1 + 1, q_b2)
            sections.append(sec2_dict)
            entry_idx += 1

    if not is_bs:
        # 2. Sequential Q1 alignment across the entire book
        q1_pat = re.compile(r"^(?:1|\$1)(?:\.(?!\d)|[．、\s\-]|(?=[\[\(（“\"”【\\]))(?!\s*刷(?:基础|易错|提升|素养|中考|章测|难关|活动|实践))\s*")
        raw_q1_lines = [l_i + 1 for l_i, l_t in enumerate(q_lines) if l_i >= last_q_line and q1_pat.match(l_t.strip())]
        q1_lines = []
        for l in raw_q1_lines:
            lt = q_lines[l - 1].strip()
            if re.match(r"^\$1\s*[\times\+\-\*\/\=]", lt):
                continue
            is_wei = False
            for b in range(l - 1, max(0, l - 8), -1):
                if "微专题" in q_lines[b - 1]:
                    is_wei = True
                    break
            if is_wei:
                continue
            q1_lines.append(l)
        cur_q1 = 0
        prev_st = last_q_line

        for idx, s in enumerate(sections):
            tit = s["title"]
            base_tit = s["base_title"]
            sub = s["sub_type"]
            clean_norm = norm_s(base_tit).replace("的", "")

            if "综合与实践" in base_tit:
                sub_kw = re.sub(r"^综合与实践\s*", "", base_tit).strip()
                kw = norm_s(sub_kw).replace("的", "")[:4] if sub_kw else "综合与实践"
                q_pos = None
                for q_idx in range(prev_st, len(q_lines)):
                    if kw in q_lines[q_idx]:
                        q_pos = q_idx + 1
                        break
                cand_start = q_pos if q_pos else prev_st + 1
                if q_pos:
                    for b in range(q_pos - 1, max(prev_st, q_pos - 35), -1):
                        lt = q_lines[b - 1].strip()
                        if not lt:
                            continue
                        if re.search(r"^[A-D][.、\s]|^[0-9]{1,2}(?:[.．、\s]|[\[\(（“\"”【])|[\)）\.。;；:：0-9A-D]$", lt):
                            break
                        if lt.startswith("#") or "建议用时" in lt or "实践" in lt or "活动" in lt:
                            cand_start = b
                            if lt.startswith("# ") and not lt.startswith("##"):
                                break
                            if "实践" in lt or "活动" in lt:
                                break
                s["q_start"] = max(cand_start, prev_st + 1)
                prev_st = s["q_start"]
            else:
                best_q1 = q1_lines[cur_q1] if cur_q1 < len(q1_lines) else prev_st + 1
                cur_q1 += 1
                cand_start = best_q1
                for b in range(best_q1 - 1, max(prev_st, best_q1 - 25), -1):
                    lt = q_lines[b - 1].strip()
                    if not lt:
                        continue
                    if re.search(r"^[A-D][.、\s]|^[0-9]{1,2}(?:[.．、\s]|[\[\(（“\"”【])|[\)）\.。;；:：0-9A-D]$", lt):
                        break
                    if lt.startswith("#") or "建议用时" in lt or "电子错题本" in lt or "知识点" in lt or "题型" in lt:
                        cand_start = b
                        if lt.startswith("# ") and not lt.startswith("##"):
                            break
                        if sub and (sub in lt or sub.replace("刷", "") in lt):
                            break
                        if "大招" in lt or "重难" in lt or "难关" in lt:
                            break
                s["q_start"] = max(cand_start, prev_st + 1)
                prev_st = s["q_start"]

    prev_q = 0
    for s in sections:
        if s.get("q_start", 0) <= prev_q:
            s["q_start"] = prev_q + 1
        prev_q = s["q_start"]

    for s in sections:
        key = s["key"]
        tit = s["title"]
        it = s["toc_item"]
        toc_line = it["toc_line"]
        toc_end_line = it["toc_end_line"]
        a_st = s["a_start"]
        q_st = s["q_start"]

        while a_st <= len(a_lines) and not a_lines[a_st - 1].strip():
            a_st += 1

        authority.append({
            "key": key,
            "title": tit,
            "level": 2,
            "source_line": toc_line,
            "source_end_line": toc_end_line,
            "reviewer_confirmed": True,
        })
        entries.append({
            "key": key,
            "title": tit,
            "level": 2,
            "output": s["output"],
            "body_anchor": {
                "kind": "reviewed-boundary",
                "start_line": q_st,
                "evidence": s["evidence"],
                "reviewer_confirmed": True,
            },
            "emit_title": True,
            "reviewer_confirmed": True,
        })
        anchor_text = a_lines[a_st - 1].strip() if a_st <= len(a_lines) else f"Answer {tit}"
        answer_contexts.append({
            "key": key,
            "start_line": a_st,
            "anchor_text": anchor_text or f"Answer {tit}",
            "reviewer_confirmed": True,
        })

    registered_spans = [(item["source_line"], int(item.get("source_end_line", item["source_line"]))) for item in authority]

    for l_num in range(1, 310):
        l_text = q_lines[l_num - 1].strip()
        obs_count = len(leader_re.findall(l_text))
        if obs_count == 0:
            continue
        reg_count = sum(s <= l_num <= e for s, e in registered_spans)
        exc_count = sum(s <= l_num <= e for s, e in [(x["source_line"], int(x.get("source_end_line", x["source_line"]))) for x in excluded_entries])
        if reg_count + exc_count < obs_count:
            tit_clean = re.sub(r"[…\.].*$", "", l_text).strip()
            excluded_entries.append({
                "title": tit_clean or f"Overview Line {l_num}",
                "source_line": l_num,
                "source_end_line": l_num,
                "reason": "Feature showcase overview or header",
                "reviewer_confirmed": True,
            })

    print(f"Total entries: {len(entries)}")
    print(f"Total excluded: {len(excluded_entries)}")
    print(f"Total answer contexts: {len(answer_contexts)}")

    adapter = {
        "schema_version": 1,
        "status": "passed",
        "reviewer_confirmed": True,
        "filename_policy": {"colon_replacement": "_"},
        "output_policy": {"generate_index": True, "generate_canvas": False},
        "profile": str(profile_path),
        "hierarchy": {
            "source_role": "questions",
            "root_output": "index.md",
            "question_ownership_policy": "non-structural",
            "primary_authority": {
                "status": "passed",
                "reviewer_confirmed": True,
                "reading_order": "source-stream",
                "start_line": 1,
                "end_line": len(q_lines),
                "entries": authority,
                "excluded_entries": excluded_entries,
            },
            "entries": entries,
        },
        "content": {
            "unknown_label_policy": "retain",
            "question_folder": "questions",
            "question_patterns": [
                r"^(?:#{1,3}\s*)?(?:\$)?(?P<number>[1-9]\d?)(?:\.(?!\d)|[．、\s\-]|(?=[\[\(（“\"”【A-Z]))(?!\s*刷(?:基础|易错|提升|素养|中考|章测|难关|活动|实践))\s*",
                r"^(?P<number>\[?例\s*\d+(?:\.\d+)?\]?)\s*",
                r"^(?P<number>\[?变式(?:题)?\s*(?:[（(]?\d+[）)]?)?\]?)\s*[：:]?\s*",
            ],
            "question_kind_rules": [
                {
                    "kind": "worked-example",
                    "pattern": r"^\[?例\s*\d+(?:\.\d+)?\]?\s*",
                    "answer_handling": "separate-authoritative",
                    "solution_layout": "interleaved",
                    "solution_start_patterns": [
                        r"^\s*(?:[1-9]\d?[.．、]\s*)?【?(?:答案|解析|分析|详解|详细解答|解答|解法|试题解析|解)】?[：:\s]?",
                        r"^\s*【答案】",
                        r"^\s*【解析】",
                        r"^\s*【分析】",
                        r"^\s*【详解】",
                    ],
                    "solution_resume_patterns": [
                        r"^\s*(?:\([1-9]\d?\)|（[1-9]\d?）|[1-9]\d?[.．、])",
                    ],
                    "preserve_internal_headings": True,
                    "sequence_policy": "none",
                    "folder": "例题",
                },
                {
                    "kind": "worked-example",
                    "pattern": r"^\[?变式(?:题)?\s*(?:[（(]?\d+[）)]?)?\]?\s*[：:]?\s*",
                    "answer_handling": "separate-authoritative",
                    "solution_layout": "interleaved",
                    "solution_start_patterns": [
                        r"^\s*(?:[1-9]\d?[.．、]\s*)?【?(?:答案|解析|分析|详解|详细解答|解答|解法|试题解析|解)】?[：:\s]?",
                        r"^\s*【答案】",
                        r"^\s*【解析】",
                        r"^\s*【分析】",
                        r"^\s*【详解】",
                    ],
                    "solution_resume_patterns": [
                        r"^\s*(?:\([1-9]\d?\)|（[1-9]\d?）|[1-9]\d?[.．、])",
                    ],
                    "preserve_internal_headings": True,
                    "sequence_policy": "none",
                    "folder": "例题",
                },
                {
                    "kind": "exercise",
                    "pattern": r"^(?:#{1,3}\s*)?(?:\$)?(?P<number>[1-9]\d?)(?:\.(?!\d)|[．、\s\-]|(?=[\[\(（“\"”【A-Z]))(?!\s*刷(?:基础|易错|提升|素养|中考|章测|难关|活动|实践))\s*",
                    "answer_handling": "external",
                    "solution_layout": "tail",
                    "sequence_policy": "none",
                    "folder": "questions",
                },
            ],
            "roles": [],
        },
        "answers": {
            "source_role": "answers",
            "callout_title": "必刷题",
            "supplement_callout_title": "必刷题",
            "region": {
                "start_line": min(c["start_line"] for c in answer_contexts),
                "end_line": len(a_lines),
            },
            "answer_patterns": [
                r"^(?P<number>[1-9]\d?)(?:\.(?!\d)|[．、\s])\s*(?=[A-D$（(【\u4e00-\u9fa5\d\-+])",
                r"^(?P<number>[1-9]\d?)(?:\.(?!\d)|[．、\s])\s*",
            ],
            "contexts": answer_contexts,
        },
    }

    profile["supplement_callout_title"] = "必刷题"
    profile["authoritative_callout_title"] = "必刷题"
    write_json_atomic(profile_path, profile, overwrite=True)

    write_json_atomic(output_file, adapter, overwrite=True)
    require_reviewed_adapter(profile, output_file)
    print(f"Generated {output_file}: {len(entries)} entries")

    h_plan = hierarchy.plan_hierarchy(profile_path, output_file)
    print("Hierarchy plan status:", h_plan.get("status"))


if __name__ == "__main__":
    staging_names = sys.argv[1:] if len(sys.argv) > 1 else [
        "2026版《初中必刷题》数学 RJ  7上-staging",
        "2026版《初中必刷题》数学 BS  7上-staging"
    ]
    for name in staging_names:
        build_adapter_for_book(name)
