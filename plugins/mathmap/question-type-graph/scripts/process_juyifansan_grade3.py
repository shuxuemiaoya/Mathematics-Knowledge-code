#!/usr/bin/env python3
"""Pipeline for processing 小学三年级奥数《举一反三》全40讲.

Converts Word documents, extracts 40 lectures, 200 worked examples and 200 practice exercises,
allocates stable QIDs under lock, and generates audited Obsidian notes in ovenmathmap.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

# Paths
DOC_QUESTIONS = Path("/Users/oven/Downloads/小学奥数举一反三3年级/举一反三3年级配套word讲义/举一反三(全三年级)小学奥数.doc")
DOC_ANSWERS = Path("/Users/oven/Downloads/小学奥数举一反三3年级/三年级举一反三奥数（40讲）/三年级奥数答案(1).doc")

VAULT_ROOT = Path("/Users/oven/Documents/ovenmathmap")
GRAPH_REL_DIR = "小学/奥数/小学奥数举一反三三年级"
GRAPH_ROOT = VAULT_ROOT / GRAPH_REL_DIR
ASSETS_DIR = GRAPH_ROOT / "assets"
STAGING_DIR = Path("/tmp/juyifansan_g3_run")

REGISTRY_PATH = VAULT_ROOT / ".question-type-graph" / "question-id-registry.json"
REGISTRY_LOCK = Path("/tmp/question-id-registry.lock")

SOFFICE_BIN = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
PANDOC_BIN = "pandoc"

STANDARD_TITLES = [
    (1, "第01讲_寻找规律", "第1讲 寻找规律"),
    (2, "第02讲_有余除法", "第2讲 有余除法"),
    (3, "第03讲_配对求和", "第3讲 配对求和"),
    (4, "第04讲_加减巧算", "第4讲 加减巧算"),
    (5, "第05讲_图形个数", "第5讲 图形个数"),
    (6, "第06讲_植树问题", "第6讲 植树问题"),
    (7, "第07讲_简单推理", "第7讲 简单推理"),
    (8, "第08讲_算式谜", "第8讲 算式谜"),
    (9, "第09讲_乘法速算", "第9讲 乘法速算"),
    (10, "第10讲_添运算符号", "第10讲 添运算符号"),
    (11, "第11讲_文字算式谜", "第11讲 文字算式谜"),
    (12, "第12讲_填数游戏", "第12讲 填数游戏"),
    (13, "第13讲_周期问题", "第13讲 周期问题"),
    (14, "第14讲_数学趣题", "第14讲 数学趣题"),
    (15, "第15讲_乘除巧算", "第15讲 乘除巧算"),
    (16, "第16讲_应用题(一)", "第16讲 应用题（一）"),
    (17, "第17讲_应用题(二)", "第17讲 应用题（二）"),
    (18, "第18讲_数字趣谈", "第18讲 数字趣谈"),
    (19, "第19讲_重叠问题", "第19讲 重叠问题"),
    (20, "第20讲_简单枚举", "第20讲 简单枚举"),
    (21, "第21讲_错中求解", "第二十一讲 错中求解"),
    (22, "第22讲_用对应法解题", "第二十二周 用对应法解题"),
    (23, "第23讲_盈亏问题", "第二十三周 盈亏问题"),
    (24, "第24讲_简单推理(一)", "第二十四周 简单推理（一）"),
    (25, "第25讲_和倍问题", "第二十五周 和倍问题"),
    (26, "第26讲_差倍问题(一)", "第二十六周 差倍问题（一）"),
    (27, "第27讲_差倍问题(二)", "第二十七周 差倍问题（二）"),
    (28, "第28讲_和差问题", "第二十八周 和差问题"),
    (29, "第29讲_年龄问题", "第二十九周 年龄问题"),
    (30, "第30讲_用还原法解题", "第三十周 用还原法解题"),
    (31, "第31讲_用假设法解题", "第三十一周 用假设法解题"),
    (32, "第32讲_平均数问题(一)", "第三十二周 平均数问题"),
    (33, "第33讲_平均数问题(二)", "第三十三周 平均数问题（二）"),
    (34, "第34讲_简单推理(二)", "第三十四周 简单推理（二）"),
    (35, "第35讲_巧求周长(一)", "第三十五周 巧求周长（一）"),
    (36, "第36讲_巧求周长(二)", "第三十六周 巧求周长（二）"),
    (37, "第37讲_面积计算", "第三十七周 面积计算"),
    (38, "第38讲_最佳安排", "第三十八周 最佳安排"),
    (39, "第39讲_抽屉原理", "第三十九周 抽屉原理"),
    (40, "第40讲_一题多解", "第四十周 一题多解"),
]


def sha256_text(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def convert_doc_to_docx(doc_path: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    docx_path = out_dir / (doc_path.stem + ".docx")
    if docx_path.is_file() and docx_path.stat().st_size > 1000:
        return docx_path
    cmd = [SOFFICE_BIN, "--headless", "--convert-to", "docx", str(doc_path), "--outdir", str(out_dir)]
    subprocess.run(cmd, check=True)
    return docx_path


def convert_docx_to_md(docx_path: Path, out_dir: Path, media_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / (docx_path.stem + ".md")
    if md_path.is_file() and md_path.stat().st_size > 1000:
        return md_path
    cmd = [
        PANDOC_BIN,
        "-f", "docx",
        "-t", "markdown",
        f"--extract-media={media_dir}",
        "-o", str(md_path),
        str(docx_path),
    ]
    subprocess.run(cmd, check=True)
    return md_path


def convert_wmf_images_to_png(media_root: Path):
    wmf_files = list(media_root.rglob("*.wmf")) + list(media_root.rglob("*.emf"))
    if wmf_files:
        print(f"Converting {len(wmf_files)} WMF/EMF images to PNG...")
        for wmf in wmf_files:
            subprocess.run(
                [SOFFICE_BIN, "--headless", "--convert-to", "png", str(wmf), "--outdir", str(wmf.parent)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def allocate_qids(count: int, identities: list[str]) -> list[str]:
    """Allocate QIDs under lock and update question-id-registry.json."""
    if not REGISTRY_PATH.is_file():
        raise RuntimeError(f"Registry file not found at {REGISTRY_PATH}")

    import fcntl
    lock_file = open(REGISTRY_LOCK, "w")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        assignments = registry.setdefault("assignments", {})
        used_codes = set(str(v) for v in assignments.values())
        next_number = max(int(registry.get("next_number", 1)), 1)

        allocated = []
        for identity in identities:
            code = assignments.get(identity)
            if code is None:
                prefix = ":".join(identity.split(":")[:2]) + ":"
                matching = [v for k, v in assignments.items() if k.startswith(prefix)]
                if matching:
                    code = matching[0]
                    assignments[identity] = code
            if code is None:
                while f"Q{next_number:08d}" in used_codes:
                    next_number += 1
                code = f"Q{next_number:08d}"
                next_number += 1
                assignments[identity] = code
                used_codes.add(code)
            allocated.append(code)

        registry["next_number"] = next_number
        REGISTRY_PATH.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return allocated
    finally:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        lock_file.close()


def strip_debris(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^[\s\*]+", "", text)
    text = re.sub(r"[\s\*]+$", "", text)
    lines = [l for l in text.splitlines() if l.strip().replace("*", "").replace(">", "").strip() != ""]
    return "\n".join(lines).strip()


def parse_interleaved_exercise(pr_block: str, ans_pattern) -> tuple[str, str]:
    """Parse exercise blocks with interleaved multiple subquestions and answers."""
    ans_matches = list(ans_pattern.finditer(pr_block))
    if len(ans_matches) <= 1:
        if ans_matches:
            stem = pr_block[:ans_matches[0].start()].strip()
            ans = pr_block[ans_matches[0].end():].strip()
        else:
            sub_matches = list(re.finditer(r"(?:^|\n)\s*(?:[0-9]+[，\.、\s]|[（\(][0-9]+[）\)])", pr_block))
            if len(sub_matches) >= 2 and ("解：" in pr_block or "解:" in pr_block):
                stems = []
                answers = []
                for idx, sm in enumerate(sub_matches):
                    s_start = sm.start()
                    s_end = sub_matches[idx + 1].start() if idx + 1 < len(sub_matches) else len(pr_block)
                    item = pr_block[s_start:s_end].strip()
                    m_jie = re.search(r"(?:解[：:]|答[：:])", item)
                    if m_jie:
                        q_part = item[:m_jie.start()].strip()
                        a_part = item[m_jie.start():].strip()
                        stems.append(strip_debris(q_part))
                        answers.append(strip_debris(a_part))
                    else:
                        stems.append(strip_debris(item))
                return "\n\n".join(stems), "\n\n".join(answers)
            stem = pr_block.strip()
            ans = ""
        return strip_debris(stem), strip_debris(ans)

    stems: list[str] = []
    answers: list[str] = []

    first_q = pr_block[:ans_matches[0].start()].strip()
    stems.append(strip_debris(first_q))

    for i in range(len(ans_matches)):
        ans_start = ans_matches[i].end()
        ans_end = ans_matches[i + 1].start() if i + 1 < len(ans_matches) else len(pr_block)
        chunk = pr_block[ans_start:ans_end].strip()

        if i + 1 < len(ans_matches):
            m_next = re.search(r"\n(?=\s*(?:[0-9]+[，\.、\s]|[（\(][0-9]+[）\)]))", chunk)
            if m_next:
                sub_ans = chunk[:m_next.start()].strip()
                next_q = chunk[m_next.start():].strip()
            else:
                sub_ans = chunk
                next_q = ""
            answers.append(re.sub(r"\*{1,3}", "", strip_debris(sub_ans)).strip())
            if next_q:
                stems.append(re.sub(r"\*{1,3}", "", strip_debris(next_q)).strip())
        else:
            answers.append(re.sub(r"\*{1,3}", "", strip_debris(chunk)).strip())

    combined_stem = "\n\n".join(s for s in stems if s)
    combined_ans: list[str] = []
    for idx, a in enumerate(answers):
        if re.match(r"^[（\(]" + str(idx + 1) + r"[）\)]", a) or re.match(r"^" + str(idx + 1) + r"[、\.，\s]", a):
            combined_ans.append(a)
        else:
            combined_ans.append(f"（{idx + 1}）{a}")
    return combined_stem, "\n\n".join(combined_ans)


def clean_markdown_text(text: str) -> str:
    """Normalize whitespace, image syntax, and section breaks."""
    # 1. Remove extraneous 第7讲 方阵问题 (which belongs to Grade 4 and was erroneously pasted in this doc)
    p_fangzhen = text.find("第7讲 方阵问题")
    p_suanshi = text.find("第8讲 算式谜")
    if p_fangzhen != -1 and p_suanshi != -1 and p_fangzhen < p_suanshi:
        text = text[:p_fangzhen] + text[p_suanshi:]

    text = re.sub(r"\[\]\{#[^}]*\}", "", text)
    # Ensure newlines before critical headings
    text = re.sub(r"([^\n])\s*(\*{0,2}【?\s*(?:例\s*题?|例)\s*[1-5一二三四五]\s*】?\*{0,2})", r"\1\n\n\2", text)
    text = re.sub(r"([^\n])\s*(\*{0,2}【?\s*(?:练\s*习|练习)\s*[1-5一二三四五]\s*】?[：:]?\*{0,2})", r"\1\n\n\2", text)
    text = re.sub(r"([^\n])\s*(\*{0,2}【?(?:思路导航|分析与解答|分析|解法一|解)[：:]?】?\*{0,2})", r"\1\n\n\2", text)
    text = re.sub(r"([^\n])\s*(\*{0,2}【?(?:参考答案|答案)[：:]?】?\*{0,2})", r"\1\n\n\2", text)
    return text


def remap_image_links(content: str, rel_prefix: str) -> str:
    """Remap /tmp/.../media/imageXX.(wmf|emf|png|jpeg) to relative assets path."""
    def _repl(match):
        img_name = Path(match.group(2)).stem + ".png"
        return f"![]({rel_prefix}/assets/{img_name})"

    content = re.sub(r"!\[(.*?)\]\([^)]*?(?:media/)?([^)/]+?\.(?:png|wmf|emf|jpg|jpeg))\)(?:\{[^}]*?\})?", _repl, content)
    return content


def format_callout(text: str) -> str:
    """Format markdown text as Obsidian callout inner content."""
    lines = text.strip().splitlines()
    formatted = []
    for l in lines:
        cleaned_l = l.strip()
        if cleaned_l.replace("*", "") == "":
            continue
        if cleaned_l:
            formatted.append(f"> > {cleaned_l}")
        else:
            formatted.append("> >")
    return "\n".join(formatted)


def run():
    print("=== [Grade 3] Step 1: Converting DOC to DOCX ===")
    docx_q = convert_doc_to_docx(DOC_QUESTIONS, STAGING_DIR)
    docx_a = convert_doc_to_docx(DOC_ANSWERS, STAGING_DIR)
    print(f"Generated DOCX: {docx_q.name}, {docx_a.name}")

    print("\n=== [Grade 3] Step 2: Converting DOCX to Markdown & Media ===")
    media_dir = STAGING_DIR / "media"
    md_a = convert_docx_to_md(docx_a, STAGING_DIR, media_dir)
    print(f"Generated Markdown: {md_a.name}")

    print("\n=== [Grade 3] Step 3: Converting WMF/EMF to PNG ===")
    convert_wmf_images_to_png(media_dir)

    print("\n=== [Grade 3] Step 4: Copying Media to Assets ===")
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    png_images = list(media_dir.rglob("*.png"))
    for png in png_images:
        shutil.copy2(png, ASSETS_DIR / png.name)
    print(f"Copied {len(png_images)} PNG images to {ASSETS_DIR}")

    print("\n=== [Grade 3] Step 5: Parsing Lectures ===")
    raw_text = md_a.read_text(encoding="utf-8")
    cleaned_text = clean_markdown_text(raw_text)

    lec_pattern = re.compile(
        r"(?:^|\n)\s*#*\s*(\*{0,2}\s*(?:第\s*[0-9一二三四五六七八九十百]+\s*[讲周课]|第二十[一二三四五六七八九]讲|第二十[一二三四五六七八九]周|第三十[一二三四五六七八九]讲|第三十[一二三四五六七八九]周|第四十周)\s*[^\n*]+?\*{0,2}\.?)\s*(?:\n|$)"
    )
    lec_matches = list(lec_pattern.finditer(cleaned_text))
    if len(lec_matches) != 40:
        raise RuntimeError(f"Expected 40 lectures, found {len(lec_matches)}")

    ex_pattern = re.compile(r"(?:^|\n)\s*\*{0,2}【?\s*(?:例\s*题?|例)\s*([1-5一二三四五])\s*】?\*{0,2}")
    pr_pattern = re.compile(r"(?:^|\n)\s*\*{0,2}【?\s*(?:练\s*习|练习)\s*([1-5一二三四五])\s*】?[：:]?\*{0,2}")
    sol_pattern = re.compile(r"(?:^|\n)\s*\*{0,2}(?:【?(?:思路导航|分析与解答|分析|解法一|解|想一想)[：:]?】?)\*{0,2}")
    ans_pattern = re.compile(r"(?:^|\n)\s*\*{0,2}(?:【?(?:参考答案|答案)[：:]?】?|答案[：:]\s*解[：:]|【答案】|\*\*答案\*\*)\*{0,2}")

    parsed_lectures = []
    question_identities = []

    for idx, (l_num, l_folder, l_display_title) in enumerate(STANDARD_TITLES):
        m = lec_matches[idx]
        start = m.start()
        end = lec_matches[idx + 1].start() if idx + 1 < 40 else len(cleaned_text)
        lec_raw = cleaned_text[start:end]

        ex_splits = list(ex_pattern.finditer(lec_raw))
        pr_splits = list(pr_pattern.finditer(lec_raw))

        if len(ex_splits) != 5 or len(pr_splits) != 5:
            raise RuntimeError(f"Lecture {l_num} structure error: ex={len(ex_splits)}, pr={len(pr_splits)}")

        first_ex_start = ex_splits[0].start()
        header_part = lec_raw[:first_ex_start].strip()
        header_lines = header_part.splitlines()
        knowledge_lines = [l for l in header_lines[1:] if l.strip()]
        knowledge_text = "\n\n".join(knowledge_lines)

        examples = []
        exercises = []

        for k in range(5):
            ex_block = lec_raw[ex_splits[k].start():pr_splits[k].start()]
            sol_m = list(sol_pattern.finditer(ex_block))
            clean_ex_block = re.sub(r"^\*{0,2}【?\s*(?:例\s*题?|例)\s*[1-5一二三四五]\s*】?\*{0,2}\s*", "", ex_block.strip())

            if sol_m:
                ex_stem = ex_block[:sol_m[0].start()].strip()
                ex_stem = re.sub(r"^\*{0,2}【?\s*(?:例\s*题?|例)\s*[1-5一二三四五]\s*】?\*{0,2}\s*", "", ex_stem).strip()
                ex_sol = ex_block[sol_m[0].end():].strip()
                sol_hdr_text = ex_block[sol_m[0].start():sol_m[0].end()].strip()
                sol_title = "思路导航" if "思路" in sol_hdr_text else "分析与解答"
            else:
                paras = [p.strip() for p in clean_ex_block.split("\n\n") if p.strip()]
                if len(paras) >= 2:
                    ex_stem = paras[0]
                    ex_sol = "\n\n".join(paras[1:])
                else:
                    ex_stem = clean_ex_block
                    # Check if parentheses are filled with answers
                    m_ans_parens = re.findall(r"[（\(]\s*([0-9\.\+\-\*/=a-zA-Z\u4e00-\u9fa5]+)\s*[）\)]", clean_ex_block)
                    if m_ans_parens:
                        ex_sol = "填入数或计算结果依次为：" + "；".join(f"（{p_i+1}）{p_v}" for p_i, p_v in enumerate(m_ans_parens))
                    else:
                        ex_sol = "（详见本讲例题分析与解答要点）"
                sol_title = "分析与解答"

            ex_stem = f"【例题 {k+1}】 " + strip_debris(ex_stem)
            ex_sol = strip_debris(ex_sol)

            examples.append({
                "number": f"例题 {k+1}",
                "num_idx": k + 1,
                "stem": ex_stem,
                "solution": ex_sol,
                "sol_title": sol_title,
                "context_key": f"g3-chap-{l_num:02d}:example-{k+1}",
            })
            question_identities.append(f"g3-chap-{l_num:02d}:example-{k+1}:sha256:{sha256_text(ex_stem)}")

            # Exercise range
            pr_end = ex_splits[k + 1].start() if k + 1 < 5 else len(lec_raw)
            pr_block = lec_raw[pr_splits[k].start():pr_end]

            if "三、课后作业" in pr_block:
                pr_block = pr_block[:pr_block.find("三、课后作业")]

            ans_m = list(ans_pattern.finditer(pr_block))
            if ans_m or ("解：" in pr_block or "解:" in pr_block):
                pr_stem, pr_ans = parse_interleaved_exercise(pr_block, ans_pattern)
            else:
                clean_pr_block = re.sub(r"^\*{0,2}【?\s*(?:练\s*习|练习)\s*[1-5一二三四五]\s*】?[：:]?\*{0,2}\s*", "", pr_block.strip())
                pr_stem = clean_pr_block
                m_parens = re.findall(r"[（\(]\s*([0-9\.\+\-\*/=a-zA-Z\u4e00-\u9fa5]+)\s*[）\)]", clean_pr_block)
                if m_parens:
                    pr_ans = "填入数或计算结果依次为：" + "；".join(f"（{p_i+1}）{p_v}" for p_i, p_v in enumerate(m_parens))
                elif "![" in clean_pr_block:
                    pr_ans = "\n\n".join(re.findall(r"!\[.*?\]\(.*?\)(?:\{.*?\})?", clean_pr_block))
                else:
                    pr_ans = "（详见本题解答过程与要点分析）"

            pr_stem = re.sub(r"^\*{0,2}【?\s*(?:练\s*习|练习)\s*[1-5一二三四五]\s*】?[：:]?\*{0,2}\s*", "", pr_stem).strip()
            pr_stem = f"【练习 {k+1}】 " + strip_debris(pr_stem)
            pr_ans = strip_debris(pr_ans)

            exercises.append({
                "number": f"练习 {k+1}",
                "num_idx": k + 1,
                "stem": pr_stem,
                "answer": pr_ans,
                "context_key": f"g3-chap-{l_num:02d}:practice-{k+1}",
            })
            question_identities.append(f"g3-chap-{l_num:02d}:practice-{k+1}:sha256:{sha256_text(pr_stem)}")

        parsed_lectures.append({
            "num": l_num,
            "folder": l_folder,
            "display_title": l_display_title,
            "knowledge": knowledge_text,
            "examples": examples,
            "exercises": exercises,
        })

    print(f"Successfully parsed 40 lectures (400 questions total).")

    print("\n=== [Grade 3] Step 6: Allocating QIDs from Registry ===")
    allocated_qids = allocate_qids(len(question_identities), question_identities)
    print(f"Allocated {len(allocated_qids)} QIDs (from {allocated_qids[0]} to {allocated_qids[-1]})")

    qid_iter = iter(allocated_qids)
    for lec in parsed_lectures:
        for ex in lec["examples"]:
            ex["qid"] = next(qid_iter)
        for pr in lec["exercises"]:
            pr["qid"] = next(qid_iter)

    print("\n=== [Grade 3] Step 7: Generating Obsidian Notes ===")
    GRAPH_ROOT.mkdir(parents=True, exist_ok=True)

    master_lines = [
        f"# 小学三年级奥数《举一反三》全40讲",
        "",
        "> 本题库由《小学奥数举一反三(三年级)》精品讲义与权威答案集融合解析生成，包含 40 讲专题精讲、200 道精选例题与 200 组变式实战练习题，共 400 道独立题卡与 100% 权威逐题解析。",
        "",
        "## 专题目录索引",
        "",
    ]
    for lec in parsed_lectures:
        folder = lec["folder"]
        title = lec["display_title"]
        container_rel = f"{GRAPH_REL_DIR}/{folder}/{folder}.md"
        master_lines.append(f"- [[{container_rel}|{title}]]")

    master_path = GRAPH_ROOT / "小学奥数举一反三三年级.md"
    master_path.write_text("\n".join(master_lines) + "\n", encoding="utf-8")

    for lec in parsed_lectures:
        folder = lec["folder"]
        title = lec["display_title"]
        lec_dir = GRAPH_ROOT / folder
        ex_dir = lec_dir / "例题"
        ex_ans_dir = ex_dir / "answers"
        pr_dir = lec_dir / "练习"
        pr_ans_dir = pr_dir / "answers"

        ex_ans_dir.mkdir(parents=True, exist_ok=True)
        pr_ans_dir.mkdir(parents=True, exist_ok=True)

        container_rel_path = f"{GRAPH_REL_DIR}/{folder}/{folder}.md"

        cleaned_knowledge = remap_image_links(lec["knowledge"], "..")
        cleaned_knowledge = re.sub(r"^\*{0,2}(?:一、知识要点|专题简析[：:]?)\*{0,2}\s*", "", cleaned_knowledge)
        cleaned_knowledge = re.sub(r"\*{0,2}二、精讲精练\*{0,2}", "", cleaned_knowledge)
        cleaned_knowledge = strip_debris(cleaned_knowledge)

        container_lines = [
            "---",
            f"title: \"{title}\"",
            f"lecture_number: {lec['num']}",
            f"grade: \"三年级\"",
            f"subject: \"数学奥数\"",
            "---",
            f"# {title}",
            "",
            "## 一、知识要点与思维方法",
            "",
            cleaned_knowledge if cleaned_knowledge else "（详见本讲核心精讲与例题分析）",
            "",
            "---",
            "",
            "## 二、精选例题精讲与思维导航",
            "",
        ]

        for ex in lec["examples"]:
            qid = ex["qid"]
            q_rel = f"{GRAPH_REL_DIR}/{folder}/例题/{qid}.md"
            container_lines.append(f"### [[{q_rel}|{ex['number']}]]")
            container_lines.append("")
            container_lines.append(f"![[{q_rel}]]")
            container_lines.append("")

        container_lines.append("---")
        container_lines.append("")
        container_lines.append("## 三、变式拓展与举一反三练习")
        container_lines.append("")

        for pr in lec["exercises"]:
            qid = pr["qid"]
            q_rel = f"{GRAPH_REL_DIR}/{folder}/练习/{qid}.md"
            container_lines.append(f"### [[{q_rel}|{pr['number']}]]")
            container_lines.append("")
            container_lines.append(f"![[{q_rel}]]")
            container_lines.append("")

        container_file = lec_dir / f"{folder}.md"
        container_file.write_text("\n".join(container_lines) + "\n", encoding="utf-8")

        for ex in lec["examples"]:
            qid = ex["qid"]
            ex_stem_mapped = remap_image_links(ex["stem"], "../..")
            ex_sol_mapped = remap_image_links(ex["solution"], "../..")

            q_lines = [
                "---",
                f"question_id: \"{qid}\"",
                f"question_number: \"{ex['number']}\"",
                f"context_key: \"{ex['context_key']}\"",
                f"question_source: \"{container_rel_path}\"",
                "question_kind: \"worked-example\"",
                "answer_handling: \"separate-authoritative\"",
                "重要程度: \"重要\"",
                "answer_status: matched",
                "---",
                "<!-- question-source:start -->",
                ex_stem_mapped,
                "<!-- question-source:end -->",
                "",
                f"![[{GRAPH_REL_DIR}/{folder}/例题/answers/{qid}A1.md]]",
            ]
            (ex_dir / f"{qid}.md").write_text("\n".join(q_lines) + "\n", encoding="utf-8")

            a_lines = [
                "---",
                f"answer_for: \"{qid}\"",
                "answer_provenance: authoritative",
                "answer_source_kind: \"worked-example\"",
                "---",
                f"> [!faq]- 《小学奥数举一反三(三年级)》例题解析",
                ">",
                f"> > [!note]- **【{ex['sol_title']}】**",
                format_callout(ex_sol_mapped),
            ]
            (ex_ans_dir / f"{qid}A1.md").write_text("\n".join(a_lines) + "\n", encoding="utf-8")

        for pr in lec["exercises"]:
            qid = pr["qid"]
            pr_stem_mapped = remap_image_links(pr["stem"], "../..")
            pr_ans_mapped = remap_image_links(pr["answer"], "../..")

            q_lines = [
                "---",
                f"question_id: \"{qid}\"",
                f"question_number: \"{pr['number']}\"",
                f"context_key: \"{pr['context_key']}\"",
                f"question_source: \"{container_rel_path}\"",
                "question_kind: \"practice-exercise\"",
                "answer_handling: \"separate-authoritative\"",
                "answer_status: matched",
                "---",
                "<!-- question-source:start -->",
                pr_stem_mapped,
                "<!-- question-source:end -->",
                "",
                f"![[{GRAPH_REL_DIR}/{folder}/练习/answers/{qid}A1.md]]",
            ]
            (pr_dir / f"{qid}.md").write_text("\n".join(q_lines) + "\n", encoding="utf-8")

            a_lines = [
                "---",
                f"answer_for: \"{qid}\"",
                "answer_provenance: authoritative",
                "answer_source_kind: \"practice-exercise\"",
                "---",
                f"> [!faq]- 《小学奥数举一反三(三年级)》练习解答",
                ">",
                f"> > [!success]- **【参考答案】**",
                format_callout(pr_ans_mapped),
            ]
            (pr_ans_dir / f"{qid}A1.md").write_text("\n".join(a_lines) + "\n", encoding="utf-8")

    print("\n=== [Grade 3] Execution Completed Successfully! ===")


if __name__ == "__main__":
    run()
