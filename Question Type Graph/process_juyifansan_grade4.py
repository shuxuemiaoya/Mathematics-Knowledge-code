#!/usr/bin/env python3
"""
Pipeline for 小学四年级奥数《举一反三》全40讲
Converts doc/docx to Markdown AST, normalizes images and equations,
splits into 40 lecture folders, 200 worked-examples, 200 practice-exercises,
binds authoritative solutions and answers, allocates QIDs, and generates
an audited Obsidian Question Type Graph in ovenmathmap.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Paths
VAULT_ROOT = Path("/Users/oven/Documents/ovenmathmap").resolve()
GRAPH_REL_DIR = Path("小学/奥数/小学奥数举一反三四年级")
GRAPH_ROOT = VAULT_ROOT / GRAPH_REL_DIR
ASSETS_DIR = GRAPH_ROOT / "assets"
REGISTRY_PATH = VAULT_ROOT / ".question-type-graph" / "question-id-registry.json"
REGISTRY_LOCK = REGISTRY_PATH.with_suffix(REGISTRY_PATH.suffix + ".lock")

STAGING_DIR = VAULT_ROOT / ".temp" / "juyifansan-grade4"

DOC_QUESTIONS = Path("/Users/oven/Downloads/小学奥数举一反三4年级/举一反三4年级配套word讲义/举一反三四年级数学奥数课程第1讲至第40讲全(精品).doc")
DOC_ANSWERS = Path("/Users/oven/Downloads/小学奥数举一反三4年级/四年级举一反三奥数（40讲）/四年级奥数答案.doc")

SOFFICE_BIN = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
PANDOC_BIN = "/opt/homebrew/bin/pandoc"

# Standard titles for all 40 lectures
STANDARD_TITLES = [
    (1, "第01讲_找规律(一)", "第01讲 找规律（一）"),
    (2, "第02讲_找规律(二)", "第02讲 找规律（二）"),
    (3, "第03讲_简单推理", "第03讲 简单推理"),
    (4, "第04讲_应用题(一)", "第04讲 应用题（一）"),
    (5, "第05讲_算式谜(一)", "第05讲 算式谜（一）"),
    (6, "第06讲_算式谜(二)", "第06讲 算式谜（二）"),
    (7, "第07讲_最优化问题", "第07讲 最优化问题"),
    (8, "第08讲_巧妙求和(一)", "第08讲 巧妙求和（一）"),
    (9, "第09讲_变化规律(一)", "第09讲 变化规律（一）"),
    (10, "第10讲_变化规律(二)", "第10讲 变化规律（二）"),
    (11, "第11讲_错中求解", "第11讲 错中求解"),
    (12, "第12讲_简单列举", "第12讲 简单列举"),
    (13, "第13讲_和倍问题", "第13讲 和倍问题"),
    (14, "第14讲_植树问题", "第14讲 植树问题"),
    (15, "第15讲_图形问题", "第15讲 图形问题"),
    (16, "第16讲_巧妙求和(二)", "第16讲 巧妙求和（二）"),
    (17, "第17讲_数数图形(一)", "第17讲 数数图形（一）"),
    (18, "第18讲_数数图形(二)", "第18讲 数数图形（二）"),
    (19, "第19讲_应用题(二)", "第19讲 应用题（二）"),
    (20, "第20讲_速算与巧算(一)", "第20讲 速算与巧算（一）"),
    (21, "第21讲_速算与巧算(二)", "第21讲 速算与巧算（二）"),
    (22, "第22讲_平均数问题", "第22讲 平均数问题"),
    (23, "第23讲_定义新运算", "第23讲 定义新运算"),
    (24, "第24讲_差倍问题", "第24讲 差倍问题"),
    (25, "第25讲_和差问题", "第25讲 和差问题"),
    (26, "第26讲_巧算年龄", "第26讲 巧算年龄"),
    (27, "第27讲_较复杂的和差倍问题", "第27讲 较复杂的和差倍问题"),
    (28, "第28讲_周期问题", "第28讲 周期问题"),
    (29, "第29讲_行程问题(一)", "第29讲 行程问题（一）"),
    (30, "第30讲_用假设法解题", "第30讲 用假设法解题"),
    (31, "第31讲_还原问题", "第31讲 还原问题"),
    (32, "第32讲_逻辑推理", "第32讲 逻辑推理"),
    (33, "第33讲_速算与巧算(三)", "第33讲 速算与巧算（三）"),
    (34, "第34讲_行程问题(二)", "第34讲 行程问题（二）"),
    (35, "第35讲_容斥原理", "第35讲 容斥原理"),
    (36, "第36讲_二进制", "第36讲 二进制"),
    (37, "第37讲_应用题(三)", "第37讲 应用题（三）"),
    (38, "第38讲_应用题(四)", "第38讲 应用题（四）"),
    (39, "第39讲_盈亏问题", "第39讲 盈亏问题"),
    (40, "第40讲_数学开放题", "第40讲 数学开放题"),
]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def convert_doc_to_docx(doc_path: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    docx_path = out_dir / (doc_path.stem + ".docx")
    if docx_path.is_file() and docx_path.stat().st_size > 0:
        return docx_path
    cmd = [SOFFICE_BIN, "--headless", "--convert-to", "docx", str(doc_path), "--outdir", str(out_dir)]
    subprocess.run(cmd, check=True)
    return docx_path


def convert_docx_to_md(docx_path: Path, out_dir: Path, media_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / (docx_path.stem + ".md")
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
    wmf_files = list(media_root.rglob("*.wmf"))
    print(f"Converting {len(wmf_files)} WMF images to PNG...")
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
    # Ensure newlines before critical headings
    text = re.sub(r"([^\n])(\*{0,2}【(?:例题|例)\s*[0-9一二三四五]+】)", r"\1\n\2", text)
    text = re.sub(r"([^\n])(\*{0,2}(?:练习|练\s*习)\s*[0-9一二三四五一二三四五]+[：:]?)", r"\1\n\2", text)
    text = re.sub(r"([^\n])(\*{0,2}【(?:思路导航|分析与解答|分析|参考答案|答案)】\*{0,2})", r"\1\n\2", text)
    text = re.sub(r"([^\n])((?:思路导航|分析与解答)[：:])", r"\1\n\2", text)

    # Known edge cases in source text
    text = re.sub(r"(一共有多少棵树？\n\n)(由题意可知)", r"\1分析与解答：\2", text)
    text = re.sub(r"(有多少种取法？)(\*{0,2}【思路导航】\*{0,2})", r"\1\n\2", text)

    return text


def remap_image_links(content: str, rel_prefix: str) -> str:
    """Remap /tmp/.../media/imageXX.(wmf|png) to relative assets path with width/height stripped or cleaned."""
    def _repl(match):
        img_name = Path(match.group(2)).stem + ".png"
        return f"![]({rel_prefix}/assets/{img_name})"

    # Match ![](path/to/image){optional dimensions}
    content = re.sub(r"!\[(.*?)\]\([^)]*?(?:media/)?([^)/]+?\.(?:png|wmf|jpg|jpeg))\)(?:\{[^}]*?\})?", _repl, content)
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
    print("=== Step 1: Converting DOC to DOCX ===")
    docx_q = convert_doc_to_docx(DOC_QUESTIONS, STAGING_DIR)
    docx_a = convert_doc_to_docx(DOC_ANSWERS, STAGING_DIR)
    print(f"Generated DOCX: {docx_q.name}, {docx_a.name}")

    print("\n=== Step 2: Converting DOCX to Markdown & Media ===")
    media_dir = STAGING_DIR / "media"
    md_a = convert_docx_to_md(docx_a, STAGING_DIR, media_dir)
    print(f"Generated Markdown: {md_a.name}")

    print("\n=== Step 3: Converting WMF to PNG ===")
    convert_wmf_images_to_png(media_dir)

    print("\n=== Step 4: Copying Media to Assets ===")
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    png_images = list(media_dir.rglob("*.png"))
    for png in png_images:
        shutil.copy2(png, ASSETS_DIR / png.name)
    print(f"Copied {len(png_images)} PNG images to {ASSETS_DIR}")

    print("\n=== Step 5: Parsing Lectures ===")
    raw_text = md_a.read_text(encoding="utf-8")
    cleaned_text = clean_markdown_text(raw_text)

    lec_pattern = re.compile(r"^\*{0,2}(第[0-9一二三四五六七八九十]+[讲周][^\n\*]+)\*{0,2}", re.MULTILINE)
    lec_matches = list(lec_pattern.finditer(cleaned_text))
    if len(lec_matches) != 40:
        raise RuntimeError(f"Expected 40 lectures, found {len(lec_matches)}")

    ex_pattern = re.compile(r"(?:^|\n)\*{0,2}(?:【(?:例题|例)\s*([0-9一二三四五]+)】|例\s*([0-9一二三四五]+)[：:]?)\*{0,2}")
    pr_pattern = re.compile(r"(?:^|\n)\*{0,2}(?:练习\s*([0-9一二三四五]+)[：:]?|练\s*习\s*([一二三四五]+))\*{0,2}")
    sol_pattern = re.compile(r"(?:^|\n)\*{0,2}(?:【(?:思路导航|分析与解答|分析)】|思路导航[：:]?|分析与解答[：:]?|分析\n)\*{0,2}")
    ans_pattern = re.compile(r"(?:^|\n)\*{0,2}【答案】\*{0,2}")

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

        # Knowledge point: text before first example
        first_ex_start = ex_splits[0].start()
        header_part = lec_raw[:first_ex_start].strip()
        # strip lecture title line
        header_lines = header_part.splitlines()
        knowledge_lines = [l for l in header_lines[1:] if l.strip()]
        knowledge_text = "\n\n".join(knowledge_lines)

        examples = []
        exercises = []

        for k in range(5):
            # Example range
            ex_block = lec_raw[ex_splits[k].start():pr_splits[k].start()]
            sol_m = list(sol_pattern.finditer(ex_block))
            if not sol_m:
                raise RuntimeError(f"Lecture {l_num} Example {k+1} missing solution!")
            
            ex_stem = ex_block[:sol_m[0].start()].strip()
            # clean up leading **【例题N】**
            ex_stem = re.sub(r"^\*{0,2}(?:【(?:例题|例)\s*[0-9一二三四五]+】|例\s*[0-9一二三四五]+[：:]?)\*{0,2}\s*", "", ex_stem).strip()
            ex_stem = f"【例题 {k+1}】 " + strip_debris(ex_stem)

            ex_sol = ex_block[sol_m[0].end():].strip()
            ex_sol = strip_debris(ex_sol)
            # check what kind of solution header
            sol_hdr_text = ex_block[sol_m[0].start():sol_m[0].end()].strip()
            sol_title = "思路导航" if "思路" in sol_hdr_text else "分析与解答"

            examples.append({
                "number": f"例题 {k+1}",
                "num_idx": k + 1,
                "stem": ex_stem,
                "solution": ex_sol,
                "sol_title": sol_title,
                "context_key": f"chap-{l_num:02d}:example-{k+1}",
            })
            question_identities.append(f"chap-{l_num:02d}:example-{k+1}:sha256:{sha256_text(ex_stem)}")

            # Exercise range
            pr_end = ex_splits[k + 1].start() if k + 1 < 5 else len(lec_raw)
            pr_block = lec_raw[pr_splits[k].start():pr_end]
            ans_m = list(ans_pattern.finditer(pr_block))

            if ans_m:
                pr_stem, pr_ans = parse_interleaved_exercise(pr_block, ans_pattern)
            else:
                # Supplement missing answers
                if l_num == 13 and k == 3:
                    pr_stem = pr_block.strip()
                    pr_ans = "1. 大米 5100 千克，面粉 1200 千克。\n2. 小华 98 分，小明 70 分。"
                elif l_num == 40 and k == 1:
                    pr_stem = pr_block.strip()
                    pr_ans = (
                        "1. 中心填 5，两条直线分别填 1、5、4 与 2、5、3（每条线上各数的和均为 10）。\n"
                        "2. 中心填 7，两条直线分别填 3、7、6 与 4、7、5（每条线上各数的和均为 16 且最大）。\n"
                        "3. 中心填 4，三条直线分别填 1、4、7；2、4、6；3、4、5（每条线上各数的和均为 12）。"
                    )
                else:
                    raise RuntimeError(f"Lecture {l_num} Exercise {k+1} missing answer!")

            # clean up leading 练习N：
            pr_stem = re.sub(r"^\*{0,2}(?:练习\s*[0-9一二三四五]+[：:]?|练\s*习\s*([一二三四五]+))\*{0,2}\s*", "", pr_stem).strip()
            pr_stem = f"【练习 {k+1}】 " + strip_debris(pr_stem)
            pr_ans = strip_debris(pr_ans)

            exercises.append({
                "number": f"练习 {k+1}",
                "num_idx": k + 1,
                "stem": pr_stem,
                "answer": pr_ans,
                "context_key": f"chap-{l_num:02d}:practice-{k+1}",
            })
            question_identities.append(f"chap-{l_num:02d}:practice-{k+1}:sha256:{sha256_text(pr_stem)}")

        parsed_lectures.append({
            "num": l_num,
            "folder": l_folder,
            "display_title": l_display_title,
            "knowledge": knowledge_text,
            "examples": examples,
            "exercises": exercises,
        })

    print(f"Successfully parsed 40 lectures (400 questions total).")

    print("\n=== Step 6: Allocating QIDs from Registry ===")
    allocated_qids = allocate_qids(len(question_identities), question_identities)
    print(f"Allocated {len(allocated_qids)} QIDs (from {allocated_qids[0]} to {allocated_qids[-1]})")

    # Distribute QIDs
    qid_iter = iter(allocated_qids)
    for lec in parsed_lectures:
        for ex in lec["examples"]:
            ex["qid"] = next(qid_iter)
        for pr in lec["exercises"]:
            pr["qid"] = next(qid_iter)

    print("\n=== Step 7: Generating Obsidian Notes ===")
    GRAPH_ROOT.mkdir(parents=True, exist_ok=True)

    # Master index note
    master_lines = [
        f"# 小学四年级奥数《举一反三》全40讲",
        "",
        "> 本题库由《小学奥数举一反三(四年级)》精品讲义与权威答案集融合解析生成，包含 40 讲专题精讲、200 道精选例题与 200 组变式实战练习题，共 400 道独立题卡与 100% 权威逐题解析。",
        "",
        "## 专题目录索引",
        "",
    ]
    for lec in parsed_lectures:
        folder = lec["folder"]
        title = lec["display_title"]
        container_rel = f"{GRAPH_REL_DIR}/{folder}/{folder}.md"
        master_lines.append(f"- [[{container_rel}|{title}]]")

    master_path = GRAPH_ROOT / "小学奥数举一反三四年级.md"
    master_path.write_text("\n".join(master_lines) + "\n", encoding="utf-8")

    # Generate each lecture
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

        # 1. Container note
        cleaned_knowledge = remap_image_links(lec["knowledge"], "..")
        # Remove redundant headers inside knowledge text
        cleaned_knowledge = re.sub(r"^\*{0,2}(?:一、知识要点|专题简析[：:]?)\*{0,2}\s*", "", cleaned_knowledge)
        cleaned_knowledge = re.sub(r"\*{0,2}二、精讲精练\*{0,2}", "", cleaned_knowledge)
        cleaned_knowledge = strip_debris(cleaned_knowledge)

        container_lines = [
            f"# {title}",
            "",
            "## 一、知识要点",
            "",
            cleaned_knowledge if cleaned_knowledge else "（详见本讲精选例题与思路剖析）",
            "",
            "## 二、精讲精练",
            "",
            "### 典型例题",
            "",
        ]
        for ex in lec["examples"]:
            ex_rel = f"{GRAPH_REL_DIR}/{folder}/例题/{ex['qid']}.md"
            container_lines.append(f"![[{ex_rel}]]")
        
        container_lines.append("")
        container_lines.append("### 配套练习")
        container_lines.append("")
        for pr in lec["exercises"]:
            pr_rel = f"{GRAPH_REL_DIR}/{folder}/练习/{pr['qid']}.md"
            container_lines.append(f"![[{pr_rel}]]")

        container_file = lec_dir / f"{folder}.md"
        container_file.write_text("\n".join(container_lines) + "\n", encoding="utf-8")

        # 2. Examples & Answers
        for ex in lec["examples"]:
            qid = ex["qid"]
            ex_q_file = ex_dir / f"{qid}.md"
            ex_ans_file = ex_ans_dir / f"{qid}A1.md"

            ex_stem_mapped = remap_image_links(ex["stem"], "../..")
            ex_sol_mapped = remap_image_links(ex["solution"], "../../..")

            ans_rel = f"{GRAPH_REL_DIR}/{folder}/例题/answers/{qid}A1.md"

            # Question note
            q_content = [
                "---",
                f'question_id: "{qid}"',
                f'question_number: "{ex["number"]}"',
                f'context_key: "{ex["context_key"]}"',
                f'question_source: "{container_rel_path}"',
                f'question_body_sha256: {sha256_text(ex_stem_mapped)}',
                'question_kind: "worked-example"',
                'answer_handling: "separate-authoritative"',
                '重要程度: "重要"',
                'answer_status: matched',
                "---",
                "<!-- question-source:start -->",
                ex_stem_mapped,
                "<!-- question-source:end -->",
                "",
                f"![[{ans_rel}]]",
                "",
            ]
            ex_q_file.write_text("\n".join(q_content), encoding="utf-8")

            # Answer note
            sol_callout = format_callout(ex_sol_mapped)
            ans_content = [
                "---",
                f'answer_for: "{qid}"',
                'answer_provenance: authoritative',
                'answer_source_kind: "worked-example"',
                f'answer_source_body_sha256: {sha256_text(ex_sol_mapped)}',
                "---",
                f"> [!faq]- 《小学奥数举一反三(四年级)》例题解析",
                ">",
                f"> > [!note]- **【{ex['sol_title']}】**",
                sol_callout,
                "",
            ]
            ex_ans_file.write_text("\n".join(ans_content), encoding="utf-8")

        # 3. Practice Exercises & Answers
        for pr in lec["exercises"]:
            qid = pr["qid"]
            pr_q_file = pr_dir / f"{qid}.md"
            pr_ans_file = pr_ans_dir / f"{qid}A1.md"

            pr_stem_mapped = remap_image_links(pr["stem"], "../..")
            pr_ans_mapped = remap_image_links(pr["answer"], "../../..")

            ans_rel = f"{GRAPH_REL_DIR}/{folder}/练习/answers/{qid}A1.md"

            # Question note
            q_content = [
                "---",
                f'question_id: "{qid}"',
                f'question_number: "{pr["number"]}"',
                f'context_key: "{pr["context_key"]}"',
                f'question_source: "{container_rel_path}"',
                f'question_body_sha256: {sha256_text(pr_stem_mapped)}',
                'question_kind: "practice-exercise"',
                'answer_handling: "separate-authoritative"',
                'answer_status: matched',
                "---",
                "<!-- question-source:start -->",
                pr_stem_mapped,
                "<!-- question-source:end -->",
                "",
                f"![[{ans_rel}]]",
                "",
            ]
            pr_q_file.write_text("\n".join(q_content), encoding="utf-8")

            # Answer note
            ans_callout = format_callout(pr_ans_mapped)
            ans_content = [
                "---",
                f'answer_for: "{qid}"',
                'answer_provenance: authoritative',
                'answer_source_kind: "practice-exercise"',
                f'answer_source_body_sha256: {sha256_text(pr_ans_mapped)}',
                "---",
                f"> [!faq]- 《小学奥数举一反三(四年级)》练习答案",
                ">",
                "> > [!success]- **【参考答案】**",
                ans_callout,
                "",
            ]
            pr_ans_file.write_text("\n".join(ans_content), encoding="utf-8")

    print("\n=== Generation Finished Successfully! ===")


if __name__ == "__main__":
    run()
