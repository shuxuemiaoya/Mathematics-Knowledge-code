# -*- coding: utf-8 -*-
"""
Pan Materials Classifier Engine
实现基于现有网盘目录树的智能落位确认与建夹决策：
1. 原子文件夹防拆分检测 (is_atomic_folder)
2. 规则/关键词高精度路径匹配 (match_taxonomy_rules)
3. 现有文件夹目录树索引与全子树检索 (CloudTreeIndex / build_tree_index)
4. 新文件落位确认与新建文件夹门禁 (confirm_placement / plan_quark_organize)
5. LLM 语义判断 Prompt 生成 (build_llm_classification_prompt)
6. 无法判断时的未分类降级机制 (get_fallback_path)
7. 重复文件取舍策略 (rank_duplicate_candidates / choose_duplicate_keeper)
8. 教辅容器层扁平化判定与散文件归套 (is_container_layer / derive_jiaofu_folder_name)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import doc_namer as _doc_namer
except ImportError:
    _doc_namer = None  # type: ignore

# 标准学段
STAGES = ["高中", "初中", "小学"]

# 学段科目表
SUBJECTS = {
    "高中": ["数学", "语文", "英语", "物理", "化学", "生物", "思想政治", "历史", "地理"],
    "初中": ["数学", "语文", "英语", "物理", "化学", "生物", "道德与法治", "历史", "地理"],
    "小学": ["数学", "语文", "英语"],
}

# 标准三级/四级目录（与 contracts/workflow.json & TAXONOMY.md 对齐）
STAGE_MODULES = ["课本", "课堂同步", "总复习", "公式总结", "奥数", "强基", "思维方法", "论文", "学生定制化作业", "其他"]
SYNC_SUBMODULES = ["教辅", "试卷", "专题", "讲义", "题库", "创新教学", "课外延申", "其他"]
REVIEW_SUBMODULES = ["一轮", "二轮", "三轮", "专题", "教辅", "真题", "试卷", "讲义", "题库", "其他"]

# 目录/子模块别名归一化映射
FOLDER_ALIAS_MAP = {
    "二轮复习": "二轮",
    "二轮总复习": "二轮",
    "三轮冲刺": "三轮",
    "三轮复习": "三轮",
    "三轮总复习": "三轮",
    "一轮复习": "一轮",
    "一轮总复习": "一轮",
    "大一轮": "一轮",
    "专项复习": "专题",
    "万维": "万唯",
}

# 品牌字典（仅作识别线索，禁止在 教辅/ 下建品牌容器层）
BRANDS = [
    "53", "必刷题", "万唯", "一本", "天星教育", "优化设计", "一遍过", "步步高",
    "解题觉醒", "金版教程", "高考帮", "一数", "中小学智慧平台题", "天利38套",
    "万向思维", "百题大过关", "小题狂做", "全品", "薛金星", "王后雄", "腾远",
    "蝶变", "浙大优辅", "春雨教育", "勤学早", "经纶学霸", "启东中学作业本",
    "教材全解", "举一反三", "PASS绿卡", "一飞冲天", "王朝霞", "荣德基", "挑战压轴题",
]

EDITION_PATTERNS = [
    ("人教A版", ("人教A版", "人教a版", "RJ-A", "RJA", "人教A")),
    ("人教B版", ("人教B版", "人教b版", "RJ-B", "RJB", "人教B")),
    ("人教版", ("人教版", "PEP", "RJ")),
    ("北师大版", ("北师大版", "北师版", "BSD")),
    ("苏教版", ("苏教版", "SJ")),
    ("沪教版", ("沪教版", "HJ")),
    ("浙教版", ("浙教版", "ZJ")),
    ("冀教版", ("冀教版", "JJ")),
    ("湘教版", ("湘教版", "XJ")),
    ("青岛版", ("青岛版",)),
    ("统编版", ("统编版", "部编版")),
]

# 仅用于结构容器识别、不参与书籍实体相似度匹配的通用层级名
STRUCTURAL_CONTAINER_NAMES = frozenset(
    STAGES
    + ["其他", "全部文件"]
    + [s for subs in SUBJECTS.values() for s in subs]
    + STAGE_MODULES
    + SYNC_SUBMODULES
    + REVIEW_SUBMODULES
    + list(FOLDER_ALIAS_MAP.keys())
)

_ROLE_PATTERNS = [
    ("answer", re.compile(r"(答案解析|全解全析|参考答案|快对答案|解析版|答案册|答案|解析)")),
    ("key_notes", re.compile(r"(狂[kK]重点|重难点手册|重点册|知识梳理|早背晚默|核心考点)")),
    ("courseware", re.compile(r"(配套课件|教学设计|课件|PPT|ppt|教案)")),
    ("exam", re.compile(r"(测试卷|单元卷|月考卷|期中|期末|模拟卷|真题卷|试卷|原卷版)")),
    ("main", re.compile(r"(学生用书|练习册|精讲册|精练册|主书|正文)")),
]

_BOOK_SUFFIX_STRIP_RE = re.compile(
    r"(?:[\(（\[\【]?(?:答案解析|全解全析|参考答案|快对答案|解析版|原卷版|学生版|教师版|答案册|答案|解析|"
    r"狂[kK]重点|重点册|主书|正文|练习册|精讲册|精练册|配套课件|课件|A4|a4)[\)）\]\】]?)+$"
)
_DUP_TAIL_RE = re.compile(r"[\(（]\s*\d+\s*[\)）]$")
_PUNCT_STRIP_RE = re.compile(r"[\s·•・\-_—–\(\)（）\[\]【】《》<>.,，。:：/\\|]+")
_ASCII_COMMA_RE = re.compile(r",")


def normalize_folder_key(name: str) -> str:
    """将目录或书名归一化用于等价/别名匹配（忽略标点、大小写与常见别名差异）。"""
    s = name.strip().lower()
    if not s:
        return ""
    s = _DUP_TAIL_RE.sub("", s).strip()
    # 先按完整词检查别名映射
    if s in FOLDER_ALIAS_MAP:
        s = FOLDER_ALIAS_MAP[s].lower()
    s = s.replace("北师大版", "北师版").replace("北师大", "北师")
    s = s.replace("人教a版", "rja").replace("人教b版", "rjb")
    s = s.replace("上册", "上").replace("下册", "下")
    s = s.replace("二轮复习", "二轮").replace("三轮冲刺", "三轮").replace("专项复习", "专题").replace("大一轮", "一轮")
    s = _PUNCT_STRIP_RE.sub("", s)
    return s


def extract_publisher_edition(text: str) -> Optional[str]:
    """提取教材/教辅出版社版本。"""
    for canonical, aliases in EDITION_PATTERNS:
        if any(a.lower() in text.lower() for a in aliases):
            return canonical
    return None


def extract_book_identity(name: str, is_folder: bool = False) -> Dict[str, Any]:
    """
    提取文件/文件夹的归一化书目实体信息，用于：
    1) 同批散落单文件配套聚合（主书+答案+狂K重点 -> 同书夹）
    2) 在现有目录树中查找已有书夹
    """
    raw = name.strip()
    stem = raw if is_folder else Path(raw).stem
    clean = _DUP_TAIL_RE.sub("", stem).strip()

    role = "main"
    for role_code, pat in _ROLE_PATTERNS:
        if pat.search(clean):
            role = role_code
            break

    # 剥离尾部的角色标记以得到同一本书的共用书名
    folder_candidate = clean
    for _ in range(3):
        updated = _BOOK_SUFFIX_STRIP_RE.sub("", folder_candidate).strip(" -_·•・")
        if updated == folder_candidate or len(updated) < 4:
            break
        folder_candidate = updated

    book_key = normalize_folder_key(folder_candidate)
    edition = extract_publisher_edition(raw)
    return {
        "raw_name": raw,
        "stem": stem,
        "clean_folder_name": folder_candidate or clean,
        "book_key": book_key,
        "role": role,
        "edition": edition,
    }


def sanitize_quark_filename(name: str) -> Optional[str]:
    """
    预检文件名是否含夸克 file-organize check 会拒绝的字符（如半角逗号 `,`）。
    若需改名则返回安全建议名，否则返回 None。
    """
    if not name:
        return None
    fixed = _ASCII_COMMA_RE.sub("，", name).strip()
    if "/" in fixed:
        fixed = fixed.replace("/", "_")
    return fixed if fixed != name else None


def is_atomic_folder(folder_name: str, child_items: Optional[List[Dict[str, Any]]] = None) -> bool:
    """
    判断一个文件夹是否为不可分割的原子教辅/套系单元。
    如：
      - /一数/常规版2026电子版
      - /金版教程/2025-2026《金版教程》导学案-数学-选择性必修第一册-A版
      - /必刷题/2026 八上必刷题 北师大数学
      - 2026版《初中必刷题》数学 RJ 7上 (内部含正文、答案、狂K重点)
    """
    clean_name = folder_name.strip()

    single_book_patterns = [
        r"必修\s*[一二三四1234]",
        r"选择性必修\s*[一二三123]",
        r"选必\s*[一二三123]",
        r"[七八九789]\s*[上下]",
        r"[1-6一二三四五六]\s*年级\s*[上下]",
        r"常规版",
        r"导学案",
        r"电子版",
        r"狂[kK]重点",
        r"学案",
        r"微专题",
        r"大一轮",
        r"二轮",
        r"高[一二三]\s*[上下]?",
    ]
    for p in single_book_patterns:
        if re.search(p, clean_name):
            if not re.search(r"(\d科全|全科|全套全科|多学科|语数外|数理化|小四门)", clean_name):
                return True

    if child_items:
        names = [item.get("name") or item.get("filename") or "" for item in child_items]
        internal_roles = sum(
            1 for n in names if any(k in n for k in ["答案", "解析", "重点", "主书", "正文", "练习", "试卷", "册"])
        )
        if len(names) > 0 and internal_roles / len(names) >= 0.5:
            return True

    return False


def _detect_stage(full_text: str) -> Optional[str]:
    cleaned = full_text.replace("中小学", "")
    if re.search(r"(高中|高一|高二|高三|高考|选必|选择性必修|选修|必修|人教A版|人教B版)", cleaned):
        return "高中"
    if re.search(r"(初中|中考|七年级|八年级|九年级|初一|初二|初三|7上|7下|8上|8下|9上|9下)", cleaned):
        return "初中"
    if re.search(r"(小学|小升初|[1-6一二三四五六]年级|AMC8)", cleaned):
        return "小学"
    return None


def _detect_subject(full_text: str, stage: str) -> Optional[str]:
    if re.search(r"数学", full_text):
        return "数学"
    if re.search(r"语文|作文|文言文", full_text):
        return "语文"
    if re.search(r"英语|外刊|词汇|单词|英文报|长难句|语法|完形|阅读理解", full_text):
        return "英语"
    if re.search(r"物理", full_text):
        return "物理"
    if re.search(r"化学|化竞", full_text):
        return "化学"
    if re.search(r"生物|生命科学|遗传|细胞|生态", full_text):
        return "生物"
    if re.search(r"政治|思想政治|道法|道德与法治|科学思维|科学社会主义|社会主义|逻辑与思维|哲学|法治", full_text):
        return "思想政治" if stage == "高中" else "道德与法治"
    if re.search(r"历史", full_text):
        return "历史"
    if re.search(r"地理", full_text):
        return "地理"
    if re.search(r"科学", full_text):
        # 「科学」极易误伤，无其他学科词时交由 summary / LLM 判定
        return None
    return None


def _detect_brand(full_text: str) -> Optional[str]:
    for b in BRANDS:
        aliases = [b]
        if b == "53":
            aliases.extend(["5年高考3年模拟", "五年高考三年模拟", "5·3", "五三", "曲一线"])
        elif b == "必刷题":
            aliases.extend(["理想树", "必刷卷"])
        elif b == "天星教育":
            aliases.extend(["教材帮", "金考卷", "试题调研"])
        elif b == "薛金星":
            aliases.extend(["教材全解"])
        elif b == "一本":
            aliases.extend(["一本涂书"])

        for alias in aliases:
            if alias == "53":
                if re.search(r"(?<![0-9])53(?![0-9])", full_text):
                    return b
            elif alias == "一数":
                if re.search(r"一数(?!学)", full_text):
                    return b
            elif alias == "一本":
                if re.search(r"一本(?!通)", full_text):
                    return b
            elif alias.lower() in full_text.lower():
                return b
    return None


def match_taxonomy_rules(
    item_name: str,
    parent_context: str = "",
    child_items: Optional[List[Dict[str, Any]]] = None,
    include_root_prefix: bool = False,
) -> Optional[Dict[str, str]]:
    """
    通过确定性规则与特征匹配目标归档路径。
    默认输出夸克网盘根相对路径（如 "高中/数学/课堂同步/教辅"）；
    如需兼容旧版 "全部文件/..." 前缀，传入 include_root_prefix=True。
    若无法通过高置信度规则判定，返回 None，交由 summary / LLM 推理。
    """
    child_names = ""
    if child_items:
        samples = [str(c.get("name") or c.get("filename") or "") for c in child_items[:8]]
        child_names = " ".join(s for s in samples if s)
    full_text = f"{parent_context} {item_name} {child_names}".strip()

    def _fmt(rel_path: str) -> str:
        return f"全部文件/{rel_path}" if include_root_prefix else rel_path

    # 0. 跨学科成套/工具软件快速识别
    if re.search(r"(\d科全|全科|全套全科|全9科|九科全)", item_name):
        stage_hint = _detect_stage(full_text)
        if stage_hint:
            brand = "天星教育" if re.search(r"(天星|一遍过|金考卷|教材帮)", full_text) else "其他品牌"
            return {
                "stage": stage_hint,
                "subject": "全科综合",
                "target_path": _fmt(f"其他/全科综合/{stage_hint}/{brand}"),
            }

    stage = _detect_stage(full_text)
    if not stage:
        return None

    subject = _detect_subject(full_text, stage)
    if not subject:
        return None

    matched_brand = _detect_brand(full_text)
    has_sync_grade = bool(
        re.search(r"(同步|必修|选择性必修|选必|高一|高二|七年级|八年级|初一|初二|[78][上下])", full_text)
    )
    has_review_sig = bool(
        re.search(r"(大一轮|一轮|二轮|三轮|总复习|高考调研|冲刺|信息卷|模拟卷|考前|高考真题|中考真题|高考|中考|高三)", full_text)
    )
    is_review = has_review_sig and not has_sync_grade
    primary_module = "总复习" if is_review else "课堂同步"

    # 1. 官方电子教材
    if re.search(r"(电子课本|课本|教材)", full_text) and not matched_brand and not is_review:
        if "教材全解" not in full_text and "教材帮" not in full_text and "笔记" not in full_text:
            return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/课本")}

    # 2. 学科特色拓展模块（与现网及 workflow.json 保持一致）
    if subject == "数学":
        if re.search(r"(公式总结|必备.*公式|常用公式|公式本|公式手册|二级结论|公式汇总)", full_text) and not matched_brand:
            return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/公式总结")}
        if re.search(r"(强基|自主招生)", full_text) and not matched_brand:
            target = f"{stage}/{subject}/强基" if stage == "高中" else f"{stage}/{subject}/奥数"
            return {"stage": stage, "subject": subject, "target_path": _fmt(target)}
        if re.search(r"(奥数|奥林匹克|数学竞赛|小蓝本|AMC8|丁一杯)", full_text) and not matched_brand:
            target = f"{stage}/{subject}/奥数" if stage in ("小学", "初中") else f"{stage}/{subject}/强基"
            return {"stage": stage, "subject": subject, "target_path": _fmt(target)}
        if re.search(r"(思维方法|解题图谱|解题新体系)", full_text) and not matched_brand:
            return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/思维方法")}
        if re.search(r"(论文|数学教学通讯|期刊)", full_text) and not matched_brand:
            return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/论文")}

    # 3. 品牌教辅（扁平化：直接放入 教辅/，品牌仅作识别线索）
    if matched_brand:
        return {
            "stage": stage,
            "subject": subject,
            "brand_hint": matched_brand,
            "target_path": _fmt(f"{stage}/{subject}/{primary_module}/教辅"),
        }

    # 4. 试卷 / 讲义 / 题库 / 专题
    if re.search(r"(期中|期末|模拟卷|特快专递|真题|联考|测试卷|试卷|金考卷45套|单元卷|月考|押题卷|活页卷)", full_text):
        return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/{primary_module}/试卷")}

    if re.search(r"(讲义|暑假班|寒假班|网课配套|名师|备课|教案|教学设计|导学案)", full_text):
        return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/{primary_module}/讲义")}

    if re.search(r"(题库|刷题库|百题|小题)", full_text):
        return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/{primary_module}/题库")}

    if re.search(r"(专题|破题|模型|大招|题型总结|专项|微专题|压轴)", full_text):
        return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/{primary_module}/专题")}

    # 5. 非数学学科拓展放入 {stage}/{subject}/其他
    if re.search(r"(强基|联赛|奥林匹克|奥数|自主招生|公式|二级结论|速记|思维方法|论文)", full_text):
        return {"stage": stage, "subject": subject, "target_path": _fmt(f"{stage}/{subject}/其他")}

    return None


# ---------------------------------------------------------------------------
# 现有文件夹目录树索引 (CloudTreeIndex)
# ---------------------------------------------------------------------------

class CloudTreeIndex:
    """
    基于现有网盘扫描结果（scan_state.json / browse / 目录树清单）的只读索引。
    用于在制定迁移方案前：
      1) 复用已有目录 fid 与语义别名夹（二轮复习 -> 二轮 等）
      2) 在同科现有子树中检索既有书夹/专题夹/出版社夹
      3) 识别父目录现有组织风格（folder_grouped / flat_files / publisher_subfolders）
      4) 阻断同名碰撞与跨模块重复建夹
    """

    def __init__(self) -> None:
        self.nodes_by_fid: Dict[str, Dict[str, Any]] = {}
        self.path_to_fid: Dict[str, str] = {}
        self.children_by_path: Dict[str, List[Dict[str, Any]]] = {}
        self.files_by_path: Dict[str, List[Dict[str, Any]]] = {}

    @staticmethod
    def _clean_path(path: str) -> str:
        p = path.strip().strip("/")
        if p.startswith("全部文件/"):
            p = p[len("全部文件/"):]
        return p

    def add_node(
        self,
        path: str,
        fid: Optional[str],
        subdirs: Optional[List[Dict[str, Any]]] = None,
        files: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        clean = self._clean_path(path)
        if not clean:
            return
        fid_str = fid or f"__virtual__:{clean}"
        sd_list = list(subdirs or [])
        f_list = list(files or [])
        node = {
            "path": clean,
            "name": clean.split("/")[-1],
            "fid": fid,
            "subdirs": sd_list,
            "files": f_list,
        }
        self.nodes_by_fid[fid_str] = node
        if fid:
            self.path_to_fid[clean] = fid
        elif clean not in self.path_to_fid:
            self.path_to_fid[clean] = ""
        self.children_by_path[clean] = sd_list
        self.files_by_path[clean] = f_list

        # 确保逐级子目录至少在 children_by_path 可见
        for sd in sd_list:
            sd_name = sd.get("name") or sd.get("filename") or ""
            sd_fid = sd.get("fid")
            if sd_name:
                sub_path = f"{clean}/{sd_name}"
                if sd_fid and sub_path not in self.path_to_fid:
                    self.path_to_fid[sub_path] = sd_fid

    def resolve_path(self, rel_path: str) -> Dict[str, Any]:
        """
        沿现有目录树逐级解析 rel_path：
        - 优先精确匹配，其次匹配同父夹下的别名/归一化等价目录（如 二轮 <-> 二轮复习）
        - 返回 existing_prefix、resolved_path、fid、missing_segments、anchor_fid
        """
        clean = self._clean_path(rel_path)
        if not clean:
            return {
                "resolved_path": "",
                "fid": "0",
                "matched_via": "root",
                "existing_prefix": "",
                "anchor_fid": "0",
                "missing_segments": [],
            }

        parts = clean.split("/")
        cur_path = ""
        cur_fid: Optional[str] = "0"
        matched_via = "exact"

        for idx, seg in enumerate(parts):
            candidate = f"{cur_path}/{seg}" if cur_path else seg
            if candidate in self.path_to_fid:
                cur_path = candidate
                cur_fid = self.path_to_fid[candidate] or None
                continue

            # 在当前父目录下的已知子目录中做别名/归一化匹配
            siblings = self.children_by_path.get(cur_path, [])
            if not siblings and not cur_path:
                # 顶层目录可能只录在 path_to_fid 中
                top_names = [p for p in self.path_to_fid if "/" not in p]
                siblings = [{"name": n, "fid": self.path_to_fid[n]} for n in top_names]

            target_alias = FOLDER_ALIAS_MAP.get(seg, seg)
            target_norm = normalize_folder_key(target_alias)
            matched_sd = None
            for sd in siblings:
                sd_name = sd.get("name") or sd.get("filename") or ""
                if sd_name == target_alias or normalize_folder_key(sd_name) == target_norm:
                    matched_sd = sd
                    break

            if matched_sd:
                sd_name = matched_sd.get("name") or matched_sd.get("filename") or seg
                cur_path = f"{cur_path}/{sd_name}" if cur_path else sd_name
                cur_fid = matched_sd.get("fid") or self.path_to_fid.get(cur_path) or None
                matched_via = "alias"
                continue

            if not cur_path:
                # 兼容仅扫描局部子树的场景：直接从最深精确已扫描前缀锚定
                for k in range(len(parts), 0, -1):
                    prefix_k = "/".join(parts[:k])
                    if prefix_k in self.path_to_fid and self.path_to_fid[prefix_k]:
                        missing_k = parts[k:]
                        return {
                            "resolved_path": clean,
                            "fid": self.path_to_fid[prefix_k] if not missing_k else None,
                            "matched_via": "exact" if not missing_k else None,
                            "existing_prefix": prefix_k,
                            "anchor_fid": self.path_to_fid[prefix_k],
                            "missing_segments": missing_k,
                        }

            missing = parts[idx:]
            resolved = f"{cur_path}/{'/'.join(missing)}" if cur_path else "/".join(missing)
            return {
                "resolved_path": resolved,
                "fid": None,
                "matched_via": None,
                "existing_prefix": cur_path,
                "anchor_fid": cur_fid or "0",
                "missing_segments": missing,
            }

        return {
            "resolved_path": cur_path,
            "fid": cur_fid,
            "matched_via": matched_via,
            "existing_prefix": cur_path,
            "anchor_fid": cur_fid or "0",
            "missing_segments": [],
        }

    def inspect_parent_convention(self, parent_path: str) -> str:
        """
        判断目标父目录在现有树中的组织习惯：
        - publisher_subfolders: 课本下按出版社分夹（人教A版、北师大版等）
        - folder_grouped: 子文件夹为主（如 教辅/ 一书一夹）
        - flat_files: 直接平铺文件（如 试卷/、讲义/、专题/）
        - mixed / empty / unknown
        """
        clean = self._clean_path(parent_path)
        if clean not in self.children_by_path and clean not in self.path_to_fid:
            return "unknown"
        subdirs = self.children_by_path.get(clean, [])
        files = self.files_by_path.get(clean, [])
        if not subdirs and not files:
            return "empty"
        if subdirs and not files:
            sd_names = [sd.get("name") or "" for sd in subdirs]
            pub_hits = sum(1 for n in sd_names if extract_publisher_edition(n) is not None)
            if clean.endswith("/课本") and pub_hits > 0:
                return "publisher_subfolders"
            return "folder_grouped"
        if files and not subdirs:
            return "flat_files"
        return "mixed"

    def search_existing_subtree(
        self,
        stage: str,
        subject: str,
        item_name: str,
        item_type: str = "file",
        extra_context: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        基于现有目录树在 {stage}/{subject} 全子树检索是否已有匹配的书夹、专题夹或出版社夹。
        仅在命中明确、唯一的现有文件夹时返回匹配结果。
        """
        prefix = f"{stage}/{subject}/"
        ident = extract_book_identity(item_name, is_folder=(item_type == "folder"))
        book_key = ident["book_key"]
        item_edition = ident["edition"] or extract_publisher_edition(extra_context)
        item_meta = (
            _doc_namer.extract_naming_metadata(first_pages_text=extra_context, fallback_name=item_name)
            if _doc_namer is not None
            else None
        )

        candidates: List[Tuple[int, int, str, str]] = []
        for path, fid in self.path_to_fid.items():
            if not path.startswith(prefix):
                continue
            parts = path.split("/")
            if "教辅" in parts[:-1]:
                unit = parts[parts.index("教辅") + 1]
                if needs_jiaofu_title(unit):
                    continue
            leaf_name = parts[-1]
            if leaf_name in STRUCTURAL_CONTAINER_NAMES:
                continue

            leaf_ident = extract_book_identity(leaf_name, is_folder=True)
            leaf_key = leaf_ident["book_key"]
            depth = path.count("/")
            score = 0

            if book_key and leaf_key and book_key == leaf_key and len(book_key) >= 4:
                score = 100
            elif depth <= 4 and item_meta is not None and _doc_namer is not None:
                # 支持极简短文件夹名（如 "2026-2027 教材帮" / "教材帮"）与前3页识别名双向匹配
                leaf_meta = _doc_namer.extract_naming_metadata(fallback_name=leaf_name)
                if (
                    item_meta.get("title")
                    and leaf_meta.get("title")
                    and item_meta["title"] == leaf_meta["title"]
                ):
                    iy, ly = item_meta.get("academic_year"), leaf_meta.get("academic_year")
                    if not iy or not ly or iy == ly:
                        score = 92
            if score == 0 and depth <= 4 and book_key and leaf_key and len(leaf_key) >= 6:
                y_item = re.findall(r"202\d", item_name)
                y_leaf = re.findall(r"202\d", leaf_name)
                years_ok = not y_item or not y_leaf or y_item[0] == y_leaf[0]
                if years_ok:
                    # 计算最长公共前缀，避免深层短子夹抢占匹配
                    common_prefix = 0
                    for ch_a, ch_b in zip(book_key, leaf_key):
                        if ch_a != ch_b:
                            break
                        common_prefix += 1
                    if leaf_key in book_key or (len(book_key) >= 8 and book_key in leaf_key):
                        overlap = int(100 * min(len(book_key), len(leaf_key)) / max(len(book_key), len(leaf_key)))
                        score = 80 + min(overlap // 10, 9)
                    elif common_prefix >= 10:
                        score = 85
            elif (
                item_type == "file"
                and "/课本/" in f"/{path}/"
                and item_edition
                and extract_publisher_edition(leaf_name) == item_edition
            ):
                # 课本下按出版社匹配已有夹（如 人教A版 / 【2024版】【人教版】）
                score = 90

            if score >= 80:
                candidates.append((score, -depth, path, fid))

        if not candidates:
            return None
        candidates.sort(key=lambda x: (-x[0], -x[1], len(x[2])))
        top_score, top_neg_depth, top_path, top_fid = candidates[0]
        # 若同深度存在多个同分候选，保持保守不强行猜并
        tied = [c for c in candidates if c[0] == top_score and c[1] == top_neg_depth]
        if len(tied) > 1:
            return None
        return {
            "path": top_path,
            "fid": top_fid or None,
            "score": top_score,
            "book_key": book_key,
        }

    def detect_name_collision(self, target_path: str, item_name: str) -> Optional[Dict[str, Any]]:
        """检查目标目录下是否已有同名文件/目录（含归一化及 `(1)` 变体）。"""
        clean = self._clean_path(target_path)
        item_norm = normalize_folder_key(Path(item_name).stem if "." in item_name else item_name)
        for f in self.files_by_path.get(clean, []):
            fn = f.get("filename") or f.get("name") or ""
            if fn == item_name or (item_norm and normalize_folder_key(Path(fn).stem) == item_norm and Path(fn).suffix.lower() == Path(item_name).suffix.lower()):
                return {"type": "file", "existing_name": fn, "existing_fid": f.get("fid"), "existing_size": f.get("size")}
        for sd in self.children_by_path.get(clean, []):
            sn = sd.get("name") or sd.get("filename") or ""
            if sn == item_name or (item_norm and normalize_folder_key(sn) == item_norm):
                return {"type": "folder", "existing_name": sn, "existing_fid": sd.get("fid")}
        return None

    def detect_cross_module_duplicate(
        self,
        stage: str,
        subject: str,
        book_key: str,
        intended_parent_path: str,
    ) -> Optional[Dict[str, Any]]:
        """检查同 (学段, 学科) 现有目录树的其他分支下是否已存在同名书夹。"""
        if not book_key or len(book_key) < 5:
            return None
        prefix = f"{stage}/{subject}/"
        intended_clean = self._clean_path(intended_parent_path)
        for path, fid in self.path_to_fid.items():
            if not path.startswith(prefix):
                continue
            parent = "/".join(path.split("/")[:-1])
            if parent == intended_clean:
                continue
            leaf = path.split("/")[-1]
            if leaf in STRUCTURAL_CONTAINER_NAMES:
                continue
            if extract_book_identity(leaf, is_folder=True)["book_key"] == book_key:
                return {"existing_path": path, "existing_fid": fid or None}
        return None

    def format_subtree_summary(self, stage: str, subject: str, max_depth: int = 4, max_items: int = 60) -> str:
        """导出 {stage}/{subject} 现有目录树摘要供 LLM 推理使用。"""
        prefix = f"{stage}/{subject}"
        paths = sorted(
            p for p in self.path_to_fid
            if (p == prefix or p.startswith(prefix + "/")) and len(p.split("/")) <= max_depth + 1
        )
        if not paths:
            return "（当前现有目录树尚无该学科记录）"
        lines = []
        for p in paths[:max_items]:
            depth = len(p.split("/")) - 2
            indent = "  " * max(depth, 0)
            lines.append(f"{indent}- {p.split('/')[-1]} ({p})")
        if len(paths) > max_items:
            lines.append(f"  ... 共 {len(paths)} 个目录，已截断")
        return "\n".join(lines)


def build_tree_index(source: Any) -> CloudTreeIndex:
    """
    从多种输入构建 CloudTreeIndex：
    - None -> 空索引
    - CloudTreeIndex -> 原样返回
    - dict (scan_state.json: {"browsed": {...}, "files": [...]})
    - list[dict] ([{"path": ..., "fid": ..., "subdirs": ..., "files": ...}])
    """
    if isinstance(source, CloudTreeIndex):
        return source
    idx = CloudTreeIndex()
    if not source:
        return idx

    if isinstance(source, dict) and "browsed" in source:
        browsed = source.get("browsed") or {}
        files_by_parent: Dict[str, List[Dict[str, Any]]] = {}
        for f in source.get("files") or []:
            pfid = f.get("parent_fid")
            if pfid:
                files_by_parent.setdefault(pfid, []).append(f)
        for fid, node in browsed.items():
            path = node.get("path") or ""
            files = node.get("files")
            if files is None:
                files = files_by_parent.get(fid, [])
            idx.add_node(path=path, fid=fid, subdirs=node.get("subdirs") or [], files=files)
        return idx

    if isinstance(source, list):
        for node in source:
            idx.add_node(
                path=node.get("path") or "",
                fid=node.get("fid"),
                subdirs=node.get("subdirs") or [],
                files=node.get("files") or [],
            )
    return idx


# ---------------------------------------------------------------------------
# 新文件落位确认与新建文件夹决策门禁
# ---------------------------------------------------------------------------

def _new_folder_segments(existing_prefix: str, target_path: str) -> List[str]:
    """返回从 existing_prefix 到 target_path 需要新增的逐级路径列表。"""
    target_parts = target_path.strip("/").split("/")
    existing_parts = existing_prefix.strip("/").split("/") if existing_prefix else []
    if len(target_parts) <= len(existing_parts):
        return []
    return ["/".join(target_parts[:i]) for i in range(len(existing_parts) + 1, len(target_parts) + 1)]


def confirm_placement(
    item_name: str,
    item_type: str = "file",
    parent_context: str = "",
    child_items: Optional[List[Dict[str, Any]]] = None,
    existing_tree: Any = None,
    batch_siblings: Optional[List[Dict[str, Any]]] = None,
    summary_text: Optional[str] = None,
    first_pages_text: Optional[str] = None,
    qa_text: Optional[str] = None,
    normalize_names: bool = False,
    single_workbook_folder: bool = True,
    textbook_publisher_folder: bool = True,
) -> Dict[str, Any]:
    """
    综合现有目录树、多信号规则、网盘 summary、前3页命名要素、同批兄弟文件与防重规则，
    确认单个新文件/新文件夹应该放在哪里，以及是否应该创建新文件夹/规范改名。
    """
    tree = build_tree_index(existing_tree)
    suggested_rename = sanitize_quark_filename(item_name)
    ident = extract_book_identity(item_name, is_folder=(item_type == "folder"))
    evidence: List[str] = []

    naming_meta: Optional[Dict[str, Any]] = None
    standard_filename: Optional[str] = None
    short_folder_name: Optional[str] = None
    if _doc_namer is not None and (normalize_names or first_pages_text or qa_text):
        naming_meta = _doc_namer.extract_naming_metadata(
            first_pages_text=first_pages_text or "",
            fallback_name=item_name,
            parent_context=parent_context,
            qa_text=qa_text or "",
        )
        if item_type == "file":
            ext = Path(item_name).suffix
            cand_file = _doc_namer.format_standard_filename(naming_meta, ext=ext)
            has_core = bool(naming_meta.get("title") and naming_meta.get("subject_full"))
            if cand_file and has_core:
                standard_filename = cand_file
                if normalize_names and cand_file != item_name:
                    suggested_rename = cand_file
                    evidence.append(f"按前3页/元数据规范文件名: {cand_file}")
        else:
            cand_dir = _doc_namer.format_short_folder_name(naming_meta)
            if cand_dir:
                short_folder_name = cand_dir
                if normalize_names and cand_dir != item_name:
                    suggested_rename = cand_dir

    combined_context = f"{parent_context} {summary_text or ''} {first_pages_text or ''} {qa_text or ''}".strip()
    rule_hit = match_taxonomy_rules(item_name, parent_context=combined_context, child_items=child_items)

    # 1. 若规则未能唯一判定，优先引导调用网盘 summary / LLM（禁止盲目归类或擅自建夹）
    if rule_hit is None:
        if summary_text is None:
            action = "needs_summary"
            evidence.append("规则未能确定唯一学段/学科，建议先调用网盘 summary 内容理解")
        else:
            action = "needs_llm"
            evidence.append("规则与 summary 仍不足以高置信判定，交由附带现有目录树的 LLM 推理或降级未分类")
        return {
            "item_name": item_name,
            "item_type": item_type,
            "action": action,
            "target_parent_path": get_fallback_path(include_root_prefix=False),
            "target_parent_fid": tree.resolve_path(get_fallback_path(include_root_prefix=False)).get("fid"),
            "target_folder_path": None,
            "should_create_folder": False,
            "new_folders_needed": [],
            "folder_rule": "fallback_or_defer",
            "matched_existing_tree_path": None,
            "parent_convention": "unknown",
            "suggested_rename": suggested_rename,
            "confidence": "low",
            "evidence": evidence,
        }

    stage = rule_hit["stage"]
    subject = rule_hit["subject"]
    rule_target_path = rule_hit["target_path"]
    evidence.append(f"规则命中: {rule_target_path}")

    workbook_name = item_name if item_type == "folder" else ident["clean_folder_name"]
    folder_meta = naming_meta
    if normalize_names and naming_meta and item_type == "file":
        folder_meta = _doc_namer.extract_naming_metadata(
            first_pages_text=first_pages_text or "", fallback_name=workbook_name,
            parent_context=parent_context, qa_text=qa_text or "",
        )
    if rule_target_path.endswith("/教辅"):
        children = [c.get("filename") or c.get("name") for c in child_items or []]
        source_shell = item_type == "folder" and needs_jiaofu_title(item_name, children)
        if normalize_names and folder_meta:
            short_name = _doc_namer.format_short_folder_name(folder_meta)
            if short_name and needs_jiaofu_title(short_name):
                # 极简名会丢失具体书目的分册信息，优先保留有依据的完整名。
                short_name = workbook_name
                if folder_meta.get("grade_or_volume") and folder_meta.get("title") in _doc_namer.KNOWN_TITLES:
                    short_name = _doc_namer.format_standard_filename({**folder_meta, "role": None})
            workbook_name = short_name or workbook_name
            if item_type == "folder":
                suggested_rename = sanitize_quark_filename(workbook_name) or (
                    workbook_name if workbook_name != item_name else None
                )
        if source_shell or needs_jiaofu_title(workbook_name):
            return {
                "item_name": item_name, "item_type": item_type, "action": "review_book_title",
                "target_parent_path": rule_target_path, "target_parent_fid": None,
                "target_folder_path": None, "should_create_folder": False, "new_folders_needed": [],
                "folder_rule": "require_book_title", "matched_existing_tree_path": None,
                "parent_convention": "unknown", "suggested_rename": None, "confidence": "low",
                "evidence": evidence + ["需核对子目录、正文文件名或封面书名，逐套教辅重新预检"],
            }

    if item_type == "folder" and suggested_rename:
        evidence.append(f"拟用文件夹名: {suggested_rename}")

    # 2. 先在同 (学段, 学科) 现有目录树全子树检索是否有既有匹配文件夹（专题夹 / 同书夹 / 出版社夹）
    if subject != "全科综合":
        subtree_hit = tree.search_existing_subtree(
            stage,
            subject,
            item_name,
            item_type=item_type,
            extra_context=f"{first_pages_text or ''} {qa_text or ''}".strip(),
        )
    else:
        subtree_hit = None

    if subtree_hit is not None:
        matched_path = subtree_hit["path"]
        matched_fid = subtree_hit["fid"]
        evidence.append(f"基于现有目录树命中既有夹: {matched_path}")

        if item_type == "folder":
            # 文件夹已存在等价目标：不覆盖，不新建重复夹，转冲突/去重审查
            return {
                "item_name": item_name,
                "item_type": item_type,
                "action": "conflict_review",
                "target_parent_path": "/".join(matched_path.split("/")[:-1]),
                "target_parent_fid": matched_fid,
                "target_folder_path": matched_path,
                "should_create_folder": False,
                "new_folders_needed": [],
                "folder_rule": "C1_reuse_existing",
                "matched_existing_tree_path": matched_path,
                "parent_convention": "folder_grouped",
                "suggested_rename": suggested_rename,
                "confidence": "high",
                "evidence": evidence + ["目标目录树已存在同名或归一化等价书夹，转 C5 去重/合并审查"],
            }

        # 单文件落入既有匹配夹（先检查同名碰撞）
        collision = tree.detect_name_collision(matched_path, item_name)
        if collision:
            return {
                "item_name": item_name,
                "item_type": item_type,
                "action": "conflict_review",
                "target_parent_path": matched_path,
                "target_parent_fid": matched_fid,
                "target_folder_path": matched_path,
                "should_create_folder": False,
                "new_folders_needed": [],
                "folder_rule": "C1_reuse_existing",
                "matched_existing_tree_path": matched_path,
                "parent_convention": tree.inspect_parent_convention(matched_path),
                "suggested_rename": suggested_rename,
                "confidence": "high",
                "evidence": evidence + [f"目标已有同名项 {collision['existing_name']}，需按 C5 判重"],
            }

        return {
            "item_name": item_name,
            "item_type": item_type,
            "action": "move_to_existing",
            "target_parent_path": matched_path,
            "target_parent_fid": matched_fid,
            "target_folder_path": matched_path,
            "should_create_folder": False,
            "new_folders_needed": [],
            "folder_rule": "C1_reuse_existing",
            "matched_existing_tree_path": matched_path,
            "parent_convention": tree.inspect_parent_convention(matched_path),
            "suggested_rename": suggested_rename,
            "confidence": "high",
            "evidence": evidence,
        }

    # 3. 未在现有子树命中已有叶子夹 -> 将规则路径绑定到现有目录树（复用已有层及别名层）
    resolved = tree.resolve_path(rule_target_path)
    resolved_parent = resolved["resolved_path"]
    resolved_parent_fid = resolved["fid"]
    parent_conv = tree.inspect_parent_convention(resolved_parent) if resolved_parent_fid else "unknown"
    if resolved["matched_via"] == "alias":
        evidence.append(f"复用现有目录树别名夹: {rule_target_path} -> {resolved_parent}")

    # 4. 目标父目录内碰撞检查
    if resolved_parent_fid:
        collision = tree.detect_name_collision(resolved_parent, suggested_rename or item_name)
        if collision:
            return {
                "item_name": item_name,
                "item_type": item_type,
                "action": "conflict_review",
                "target_parent_path": resolved_parent,
                "target_parent_fid": resolved_parent_fid,
                "target_folder_path": resolved_parent,
                "should_create_folder": False,
                "new_folders_needed": [],
                "folder_rule": "C1_reuse_existing",
                "matched_existing_tree_path": None,
                "parent_convention": parent_conv,
                "suggested_rename": suggested_rename,
                "confidence": "high",
                "evidence": evidence + [f"目标目录已存在同名项 {collision['existing_name']}，需按 C5 判重"],
            }

    # 5. 跨模块防重复建夹守卫
    if subject != "全科综合":
        cross_dup = tree.detect_cross_module_duplicate(stage, subject, ident["book_key"], resolved_parent)
        if cross_dup is not None:
            return {
                "item_name": item_name,
                "item_type": item_type,
                "action": "conflict_review",
                "target_parent_path": resolved_parent,
                "target_parent_fid": resolved_parent_fid,
                "target_folder_path": cross_dup["existing_path"],
                "should_create_folder": False,
                "new_folders_needed": [],
                "folder_rule": "C5_cross_module_block",
                "matched_existing_tree_path": cross_dup["existing_path"],
                "parent_convention": parent_conv,
                "suggested_rename": suggested_rename,
                "confidence": "high",
                "evidence": evidence + [f"同科其他位置已存在同名书夹: {cross_dup['existing_path']}，阻止重复建夹"],
            }

    # 6. 分情况执行建夹决策门禁
    if item_type == "folder":
        missing = resolved["missing_segments"]
        need_create = len(missing) > 0
        new_folders = _new_folder_segments(resolved["existing_prefix"], resolved_parent) if need_create else []
        return {
            "item_name": item_name,
            "item_type": item_type,
            "action": "create_and_move" if need_create else "move_to_existing",
            "target_parent_path": resolved_parent,
            "target_parent_fid": resolved_parent_fid,
            "target_folder_path": resolved_parent,
            "should_create_folder": need_create,
            "new_folders_needed": new_folders,
            "folder_rule": "C2_atomic_folder",
            "matched_existing_tree_path": None,
            "parent_convention": parent_conv,
            "suggested_rename": suggested_rename,
            "confidence": "high",
            "evidence": evidence + ["原子文件夹整夹平迁，不在外层套品牌/年份壳"],
        }

    # 单文件分支：检查同批兄弟文件是否构成配套组 (C3)
    siblings = batch_siblings or []
    matching_siblings = []
    if ident["book_key"] and len(ident["book_key"]) >= 4:
        for sib in siblings:
            sib_name = sib.get("filename") or sib.get("name") or ""
            if sib.get("file_type") == "0" or not sib_name:
                continue
            sib_ident = extract_book_identity(sib_name, is_folder=False)
            if sib_ident["book_key"] == ident["book_key"]:
                matching_siblings.append(sib_name)

    if len(matching_siblings) >= 2:
        book_folder_name = workbook_name
        if normalize_names and folder_meta and not rule_target_path.endswith("/教辅"):
            book_folder_name = _doc_namer.format_short_folder_name(folder_meta) or book_folder_name
        final_folder = f"{resolved_parent}/{book_folder_name}"
        res_final = tree.resolve_path(final_folder)
        if res_final["fid"]:
            return {
                "item_name": item_name,
                "item_type": item_type,
                "action": "move_to_existing",
                "target_parent_path": res_final["resolved_path"],
                "target_parent_fid": res_final["fid"],
                "target_folder_path": res_final["resolved_path"],
                "should_create_folder": False,
                "new_folders_needed": [],
                "folder_rule": "C1_reuse_existing",
                "matched_existing_tree_path": res_final["resolved_path"],
                "parent_convention": parent_conv,
                "suggested_rename": suggested_rename,
                "confidence": "high",
                "evidence": evidence + [f"同批 {len(matching_siblings)} 个配套文件命中已有书夹"],
            }
        new_folders = _new_folder_segments(res_final["existing_prefix"], res_final["resolved_path"])
        return {
            "item_name": item_name,
            "item_type": item_type,
            "action": "group_with_siblings",
            "target_parent_path": resolved_parent,
            "target_parent_fid": resolved_parent_fid,
            "target_folder_path": res_final["resolved_path"],
            "should_create_folder": True,
            "new_folders_needed": new_folders,
            "folder_rule": "C3_companion_group",
            "matched_existing_tree_path": None,
            "parent_convention": parent_conv,
            "suggested_rename": suggested_rename,
            "confidence": "high",
            "evidence": evidence + [f"同批存在 {len(matching_siblings)} 个同书配套散落文件，新建原子书夹整组收纳"],
        }

    # 孤立单文件：根据目标模块性质与父夹现有目录树风格判定
    leaf_module = resolved_parent.split("/")[-1]
    if leaf_module == "教辅" and single_workbook_folder and parent_conv != "flat_files":
        final_folder = f"{resolved_parent}/{workbook_name}"
        res_final = tree.resolve_path(final_folder)
        new_folders = _new_folder_segments(res_final["existing_prefix"], res_final["resolved_path"])
        return {
            "item_name": item_name,
            "item_type": item_type,
            "action": "create_and_move" if new_folders else "move_to_existing",
            "target_parent_path": resolved_parent,
            "target_parent_fid": resolved_parent_fid,
            "target_folder_path": res_final["resolved_path"],
            "should_create_folder": bool(new_folders),
            "new_folders_needed": new_folders,
            "folder_rule": "C4_workbook_book_folder",
            "matched_existing_tree_path": None,
            "parent_convention": parent_conv,
            "suggested_rename": suggested_rename,
            "confidence": "high",
            "evidence": evidence + ["遵循 教辅/ 一书一夹现有结构，为独立整书教辅建同名书夹"],
        }

    if leaf_module == "课本" and ident["edition"] and textbook_publisher_folder and parent_conv != "flat_files":
        final_folder = f"{resolved_parent}/{ident['edition']}"
        res_final = tree.resolve_path(final_folder)
        new_folders = _new_folder_segments(res_final["existing_prefix"], res_final["resolved_path"])
        return {
            "item_name": item_name,
            "item_type": item_type,
            "action": "create_and_move" if new_folders else "move_to_existing",
            "target_parent_path": resolved_parent,
            "target_parent_fid": resolved_parent_fid,
            "target_folder_path": res_final["resolved_path"],
            "should_create_folder": bool(new_folders),
            "new_folders_needed": new_folders,
            "folder_rule": "C4_textbook_publisher_folder",
            "matched_existing_tree_path": res_final["resolved_path"] if not new_folders else None,
            "parent_convention": parent_conv,
            "suggested_rename": suggested_rename,
            "confidence": "high",
            "evidence": evidence + [f"按出版社归档课本: {ident['edition']}"],
        }

    # 默认：试卷 / 讲义 / 专题 / 题库 / 其他 的孤立单文件不新建单文件空壳夹
    missing = resolved["missing_segments"]
    need_create = len(missing) > 0
    new_folders = _new_folder_segments(resolved["existing_prefix"], resolved_parent) if need_create else []
    return {
        "item_name": item_name,
        "item_type": item_type,
        "action": "create_and_move" if need_create else "move_to_existing",
        "target_parent_path": resolved_parent,
        "target_parent_fid": resolved_parent_fid,
        "target_folder_path": resolved_parent,
        "should_create_folder": need_create,
        "new_folders_needed": new_folders,
        "folder_rule": "C4_leaf_direct",
        "matched_existing_tree_path": None,
        "parent_convention": parent_conv,
        "suggested_rename": suggested_rename,
        "confidence": "high",
        "evidence": evidence + ["孤立单文件直接落入现有/标准叶夹，禁止新建 1 文件包装夹"],
    }


def plan_quark_organize(
    items: List[Dict[str, Any]],
    existing_tree: Any = None,
    normalize_names: bool = False,
    single_workbook_folder: bool = True,
    textbook_publisher_folder: bool = True,
) -> Dict[str, Any]:
    """
    批量生成符合夸克 file-organize v4 协议的整理方案（最小化 new_folders + 复用现有 fid + 配套聚合 + 可选规范改名）。
    """
    tree = build_tree_index(existing_tree)
    decisions: List[Dict[str, Any]] = []
    new_folder_plan_ids: Dict[str, str] = {}
    new_folders: List[Dict[str, Any]] = []
    ops_by_target: Dict[str, List[Dict[str, Any]]] = {}
    unplanned: List[Dict[str, Any]] = []
    seen_target_names: Dict[str, set] = {}

    for idx, item in enumerate(items, 1):
        name = item.get("filename") or item.get("name") or ""
        fid = item.get("fid")
        pfid = item.get("parent_fid")
        is_dir = str(item.get("file_type", "1")) == "0"
        dec = confirm_placement(
            item_name=name,
            item_type="folder" if is_dir else "file",
            parent_context=item.get("parent_context") or "",
            child_items=item.get("child_items"),
            existing_tree=tree,
            batch_siblings=items,
            summary_text=item.get("summary_text"),
            first_pages_text=item.get("first_pages_text"),
            qa_text=item.get("qa_text"),
            normalize_names=normalize_names,
            single_workbook_folder=single_workbook_folder,
            textbook_publisher_folder=textbook_publisher_folder,
        )
        dec["fid"] = fid
        decisions.append(dec)

        if dec["action"] in ("review_book_title", "needs_summary", "needs_llm", "conflict_review", "fallback_unclassified"):
            unplanned.append({
                "name": name,
                "fid": fid,
                "reason": "other",
                "detail": "; ".join(dec["evidence"]),
            })
            continue

        target_path = dec["target_folder_path"] or dec["target_parent_path"]
        final_name = dec["suggested_rename"] or name
        seen_set = seen_target_names.setdefault(target_path, set())
        if final_name in seen_set:
            unplanned.append({
                "name": name,
                "fid": fid,
                "reason": "other",
                "detail": f"同批目标 {target_path} 已存在同名项 {final_name}",
            })
            continue
        seen_set.add(final_name)

        # 确定 move.to（优先已有 fid，其次 minimal new_folder plan_id）
        res = tree.resolve_path(target_path)
        if res["fid"]:
            to_ref = res["fid"]
        else:
            if target_path not in new_folder_plan_ids:
                pid = f"s_dir_{len(new_folder_plan_ids) + 1:03d}"
                anchor_fid = res["anchor_fid"] or "0"
                existing_prefix = res["existing_prefix"]
                rel_from_anchor = (
                    target_path[len(existing_prefix) + 1:]
                    if existing_prefix and target_path.startswith(existing_prefix + "/")
                    else target_path
                )
                new_folder_plan_ids[target_path] = pid
                new_folders.append({
                    "plan_id": pid,
                    "parent_fid": anchor_fid,
                    "path": rel_from_anchor,
                })
            to_ref = new_folder_plan_ids[target_path]

        move_item: Dict[str, Any] = {
            "fid": fid or f"__missing_fid_{idx}",
            "parent_fid": pfid or "",
            "origin_name": name,
        }
        if dec["suggested_rename"]:
            move_item["new_name"] = dec["suggested_rename"]
        ops_by_target.setdefault(to_ref, []).append(move_item)

    operations = [{"op": "move", "to": to_ref, "items": batch} for to_ref, batch in ops_by_target.items()]
    return {
        "version": 4,
        "new_folders": new_folders,
        "operations": operations,
        "unplanned": unplanned,
        "decisions": decisions,
    }


def build_llm_classification_prompt(
    item_name: str,
    parent_folder: str,
    sample_children: List[str],
    existing_tree: Any = None,
    summary_text: Optional[str] = None,
    sibling_names: Optional[List[str]] = None,
    stage_hint: Optional[str] = None,
    subject_hint: Optional[str] = None,
) -> str:
    """
    当规则无法明确判断时，生成附带现有目录树、网盘 summary 与同批兄弟线索的 LLM 推理 Prompt。
    """
    tree = build_tree_index(existing_tree)
    tree_section = ""
    if stage_hint and subject_hint and tree.path_to_fid:
        tree_section = (
            f"\n目标学科「{stage_hint}/{subject_hint}」现有网盘目录树摘要:\n"
            f"{tree.format_subtree_summary(stage_hint, subject_hint)}\n"
        )
    elif tree.path_to_fid:
        top_sample = sorted(p for p in tree.path_to_fid if len(p.split("/")) <= 3)[:40]
        tree_section = "\n现有网盘前三层目录树摘要:\n" + "\n".join(f"- {p}" for p in top_sample) + "\n"

    summary_block = f"\n网盘内容理解(summary)摘要: {summary_text}" if summary_text else ""
    siblings_block = f"\n同批待整理兄弟文件示例: {sibling_names[:8]}" if sibling_names else ""

    prompt = f"""【网盘教育资料落位与建夹判定任务】
请优先基于现有网盘目录树，判断待分类对象的目标位置以及是否需要新建文件夹。

待分类对象名称: {item_name}
当前所在父目录: {parent_folder}
内部包含的部分文件/子项示例: {sample_children[:8]}{summary_block}{siblings_block}{tree_section}

分类与建夹标准规则：
1. 第一层仅允许：高中、初中、小学、其他（根相对路径不加"全部文件/"前缀）。
2. 第二层为学科：数学、语文、英语、物理、化学、生物、思想政治（初中为道德与法治）、历史、地理。
3. 第三层核心功能目录：课堂同步、课本、总复习、其他（数学学科可复用现有 公式总结/奥数/强基/思维方法/论文）。
4. 第四层标准子类：教辅、试卷、专题、讲义、题库、其他（总复习可复用现有 一轮/二轮/三轮/真题；禁止自造 二轮复习/三轮冲刺/专项复习）。
5. 教辅扁平化：教辅/ 下直接放置各教辅（单本/套系）文件夹，不得再按品牌/系列建容器层（如 教辅/53/...）。
6. 现有目录树优先复用与建夹边界：
   - 若现有目录树中已有该书、该专题或等价别名文件夹，必须直接落入已有目录，禁止新建重复文件夹；
   - 原子教辅文件夹整夹平迁，不拆散、不套品牌壳；
   - 孤立单张试卷/讲义/专题直接放进对应模块目录，禁止新建 1 文件空壳夹；
   - 同批多个配套散落单文件（主书+答案+重点）应聚合并新建 1 个原子书夹。
7. 兜底保护：仍无法断定归属或属非学科杂项时，输出：其他/未分类。

请输出 JSON（不要多余解释）：
{{"target_path": "学段/学科/...", "reuse_existing_folder": true, "should_create_new_folder": false, "new_folder_name": null, "reason": "..."}}
"""
    return prompt


def get_fallback_path(include_root_prefix: bool = False) -> str:
    """分类失败或无法断定时，安全降级的收容目录"""
    return "全部文件/其他/未分类" if include_root_prefix else "其他/未分类"


# ---------------------------------------------------------------------------
# 重复文件取舍策略：页数多者优先；页数相同/未知时体积大者优先
# ---------------------------------------------------------------------------

def estimate_pdf_page_count(file_path: str) -> Optional[int]:
    """尽力估算本地 PDF 页数。优先 pypdf，其次对原始字节做轻量匹配；取不到返回 None。"""
    p = Path(file_path)
    if not p.is_file():
        return None
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(p))
        return len(reader.pages)
    except Exception:
        pass
    try:
        data = p.read_bytes()
        n = len(re.findall(rb"/Type\s*/Page(?![sA-Za-z])", data))
        return n or None
    except Exception:
        return None


def _candidate_rank(candidate: Dict[str, Any]) -> tuple:
    """排序键：(页数, 字节数)。页数缺失/非法按 -1 处理，字节数缺失按 0 处理。"""
    pages = candidate.get("pages")
    try:
        pages_v = int(pages) if pages is not None and int(pages) > 0 else -1
    except (TypeError, ValueError):
        pages_v = -1
    size = candidate.get("size")
    try:
        size_v = int(size) if size is not None and int(size) > 0 else 0
    except (TypeError, ValueError):
        size_v = 0
    return (pages_v, size_v)


def rank_duplicate_candidates(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按保留优先级降序返回重复候选：先比页数（多优先），再比字节数（大优先）。"""
    return sorted(candidates, key=_candidate_rank, reverse=True)


# ---------------------------------------------------------------------------
# 教辅/ 存量结构扁平化：零品牌容器层，每个子文件夹只放一个教辅
# ---------------------------------------------------------------------------

# 明确的品牌/系列容器名（只允许这些名字在 教辅/ 下被当作容器拆解）
CONTAINER_BRANDS = {
    "53", "MST", "一数", "一本", "一遍过", "一飞冲天", "一英", "万向思维", "举一反三",
    "优化设计", "作业帮", "全品", "其他精品", "其他品牌", "南方凤凰台", "天利38套",
    "天星教育", "小题狂做", "张天德", "必刷题", "文脉教育", "春雨教育", "校本教材",
    "步步高", "浙大优辅", "王后雄", "百题大过关", "育甲高考", "腾远", "蝶变",
    "解题觉醒", "高考蓝皮书", "高途", "老孟系列", "薛金星", "北京西城", "高考帮",
    "金版教程", "快捷英语", "PASS绿卡", "维克多英语", "星火英语", "凉学长数学",
    "金太阳", "二十一世纪英文报",
}
_CONTAINER_SERIES_KW = ("系列合集", "系列", "合集", "套装", "全套", "9科全", "9科")
# 跨科/全科/套系壳：命中的目录不是单本教辅，必须拆到具体教辅单元
_CONTAINER_COLLECTION_KW = (
    "系列合集", "各科各本全套", "全科全版本", "全科全套", "各科全套", "九科全套",
    "9科全套", "9科全", "6科全", "A+B版", "全版本", "全科全",
)
# 具体分册/版本标记：命中说明目录已定位到单本/单册，防止误拆原子单元
_ATOMIC_VOLUME_RE = re.compile(
    r"(必修第?[一二三四1234]册|必修[一二三四1234]|选择性必修|选修第?[一二三123]册|"
    r"选修[一二三123]|人教[AB]?版|RJ[AB]?|北师大版|苏教版|湘教版|"
    r"高一|高二|高三|[789]上|[789]下|7上|8下)"
)
# 品牌短名 / 品牌+年份 / 品牌+系列（不含具体分册时视为容器，而非教辅名）
_CONTAINER_BRAND_ALIASES = (
    "53", "5·3", "曲一线", "必刷题", "天星", "一本", "一遍过", "一数", "一化", "一英",
    "万唯", "全品", "腾远", "高途", "作业帮", "王后雄",
)
_CONTAINER_SUBJECT_NAMES = {
    "英语", "语文", "数学", "物理", "化学", "生物", "生物学", "政治", "思想政治", "历史", "地理",
}
# 按内容组织、不是品牌壳的目录：保留整体，另轮处理
KEEP_WHOLE_DIRS = {
    "必修一", "必修二", "选修一", "选修二", "选修三", "教师用书配套课件",
    "中小学智慧平台题", "原子物理", "课堂笔记", "化学实验", "天星试题调研",
    "解题觉醒数学", "金版新学案", "金版新学案一轮", "步步高大二轮复习",
    "张天德让真题说话", "2026高考小题狂练",
}


def is_jiaofu_label(name: str) -> bool:
    """识别只含品牌、编号或分类标签的名字，忽略副本号和学年等外包装。"""
    label = _DUP_TAIL_RE.sub("", name.strip())
    label = re.sub(r"(?:20\d{2}(?:\s*[-—–~～]\s*20\d{2})?|^2\d(?=版))(?:学年|年|版|届)?", "", label)
    if label.strip() in CONTAINER_BRANDS:
        return True
    label = re.sub(
        r"高中|初中|小学|新?高考|中考|高[一二三]|初[一二三]|课堂同步|数学|语文|英语|物理|化学|生物学?|"
        r"思想政治|政治|历史|地理|系列合集|系列|电子版|参考答案|答案解析|答案|主书|正文", "", label,
    )
    label = _PUNCT_STRIP_RE.sub("", label)
    if re.fullmatch(r"(?:53|五三|曲一线)(?:必修|选择性必修|选修)第?[一二三四五12345]册?", label):
        return True
    if not label or label.isdecimal() or label in CONTAINER_BRANDS or label in _CONTAINER_BRAND_ALIASES:
        return True
    if label in {"五三", "理想树", "教辅资料", "资料", "资料包", "教辅", "专区", "解析",
                 "曲一线53", "53和一数", "全品学练考", "一数核心", "天星一遍过"}:
        return True
    return label in {"53全优卷", "53拔尖特训"} and bool(re.match(r"^\s*(?:20\d\d|\d\d版)", name))


def _looks_book_name(name: str) -> bool:
    if re.match(r"^\d+_", name):
        return False
    if re.search(r"20\d\d", name) or re.match(r"^\d\d版", name):
        return True
    if "《" in name and len(name) >= 8:
        return True
    return "【" in name and len(name) >= 10


def is_container_layer(name: str, child_names: Optional[List[str]] = None, at_root: bool = False) -> bool:
    """判断 教辅/ 子树里某个目录是不是应被拆解的品牌/系列/通用容器层。

    - 显式品牌壳、品牌+年份/系列短名、跨科「全套/全科全版本/系列合集」壳一律判容器；
    - 含《》且定位到具体分册/版本的长名、数字前缀资源分类夹（1_习题WORD）、
      章节/专题夹一律返回 False，作为原子教辅单元整体保留，禁止拆散。
    """
    child_names = child_names or []
    if name in KEEP_WHOLE_DIRS:
        return False
    if name in CONTAINER_BRANDS:
        return True
    if name in _CONTAINER_SUBJECT_NAMES:
        return not at_root
    if is_jiaofu_label(name):
        return True
    if re.match(r"^\d+_", name):
        return False
    # 长名成套资源包（PPT/课件/教案/讲义/素材/视频课程等）是一个完整原子单元，只改名不拆散
    if len(name) >= 12 and re.search(
        r"(PPT|课件|教案|讲义|素材|视频课程|资料包|培优|全五册|同步五册|word和pdf|校本课程)", name, re.I
    ):
        return False
    # 跨科/全科/套系容器：即使名字带年份或【】，也不是单本教辅
    if any(k in name for k in _CONTAINER_COLLECTION_KW) and not _ATOMIC_VOLUME_RE.search(name):
        return True
    if any(k in name for k in _CONTAINER_SERIES_KW) and "《" not in name and "》" not in name:
        dirs = [c for c in child_names if c]
        if not dirs:
            return True
        return sum(1 for d in dirs if _looks_book_name(d)) >= max(1, len(dirs) * 0.4)
    if at_root:
        return False
    if re.match(r"^20\d\d版?.{0,4}(\(\d+\))?$", name):
        return True
    if len(name) <= 10 and re.search(r"\(\d+\)$|（\d+）$", name) and not re.search(r"[《【]", name):
        return True
    return False


def needs_jiaofu_title(name: str, children: Optional[List[str]] = None) -> bool:
    """检查拟直接放在教辅根下的书夹名，学科层本身也不能作为书名。"""
    if name in _CONTAINER_SUBJECT_NAMES or re.fullmatch(
        r"(?:选择性必修|必修|选修)第?[一二三四五12345]册?|(?:\d+[_ -])?(?:习题WORD|讲解PPT|配套课件)", name, re.I
    ):
        return True
    return is_container_layer(name, children, at_root=True)


def derive_jiaofu_folder_name(filename: str, existing_unit_names: Optional[List[str]] = None) -> Tuple[str, str]:
    """为品牌壳里的散落文件推导教辅夹名，返回 (folder_name, kind)。

    kind: unit-match（复用已有书夹）/ book（按《书名》归套）/ single（一文件一夹）/ needs_title（留原位）。
    绝不按品牌词/关键词做粗分组，避免一个子文件夹混放多套教辅。
    """
    existing_unit_names = existing_unit_names or []
    stem = filename
    if "." in stem and len(stem.rsplit(".", 1)[-1]) <= 5:
        stem = stem.rsplit(".", 1)[0]
    stem = re.sub(r"\(\d+\)$|（\d+）$", "", stem).strip()
    stem = re.sub(r"[-－]\s*\d+$", "", stem).strip()

    m = re.match(r"^(\d\d)版", stem)
    ym = re.search(r"(20\d\d)", stem)
    year = ym.group(1) if ym else ("20" + m.group(1) if m else "")

    def _norm(s: str) -> str:
        return re.sub(r"[\s()（）]", "", s).lower()

    for unit in sorted(existing_unit_names, key=len, reverse=True):
        if needs_jiaofu_title(unit):
            continue
        a, b = _norm(unit), _norm(stem)
        if len(a) >= 10 and len(b) >= 10 and (a[:14] in b or b[:14] in a):
            return unit, "unit-match"

    mb = re.search(r"[《【]([^》】]{2,60})[》】]", stem)
    if mb:
        core = re.sub(r"[-•·]?(第?\d+册|附赠册|大招解析册|解析册|合订本|手册)$", "", mb.group(1)).strip(" -•·")
        if len(core) >= 2:
            book_name = f"{year}《{core}》"
            if not needs_jiaofu_title(book_name):
                return book_name, "book"
            # 书名号内可能只有品牌，保留外侧用于区别具体书目的信息。
            stem = extract_book_identity(stem, is_folder=True)["clean_folder_name"]
    if needs_jiaofu_title(stem):
        return "", "needs_title"
    # 无法归套：一文件一夹，夹名取文件名主体
    return stem[:100], "single"


def choose_duplicate_keeper(candidates: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """在重复文件/副本中选出应保留的一份，返回副本并附带 keep_reason。"""
    ranked = rank_duplicate_candidates(candidates)
    if not ranked:
        return None
    best = dict(ranked[0])
    if len(ranked) == 1:
        best["keep_reason"] = "single"
        return best
    bp, bs = _candidate_rank(best)
    sp, ss = _candidate_rank(ranked[1])
    if bp > sp and bp > 0:
        best["keep_reason"] = "more_pages"
    elif bs > ss:
        best["keep_reason"] = "larger_size"
    else:
        best["keep_reason"] = "tie"
    return best
