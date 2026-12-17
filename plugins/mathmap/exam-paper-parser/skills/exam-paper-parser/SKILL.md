---
name: exam-paper-parser
description: Parse standardized combined exam-and-solution PDFs and Word documents (.doc/.docx) into audited Obsidian section notes, stable-QID atomic question notes, standalone authoritative solution callouts, and images without Canvas output. Features automatic title standardization, 6-attribute metadata extraction via LLM/rules, questions/answers topology, strict choice/fill-in answers without '详见解析', draft paper and noise stripping, and 1-5 difficulty level normalization.
---

# Exam Paper Parser

专职用于数学试卷（PDF/Word）的高速解析、命名规整、属性提取、原子切分与答案匹配技能。无需为每张试卷配置 adapter，全面遵循标准化产物契约。

## Run

单张试卷（PDF 或 Word）：

```bash
python scripts/exam_paper_parser.py run <paper.doc / paper.docx / paper.pdf> \
  --vault-root <obsidian-vault> \
  --output-root <classified-root> \
  [--overwrite] [--provenance <blocks.json>]
```

批量处理：

```bash
python scripts/exam_paper_parser.py batch <paper-1.pdf> <paper-2.pdf> ... \
  --vault-root <obsidian-vault> \
  --output-root <classified-root> --jobs 4
```

直接复用既有 MinerU OCR 结果（免二次 OCR）：

```bash
python scripts/exam_paper_parser.py run <paper.pdf> \
  --markdown <path/to/raw.md> \
  --vault-root <obsidian-vault> \
  --output-root <classified-root>
```

独立审计已有 manifest：

```bash
python scripts/exam_paper_parser.py audit <path/to/exam-paper-manifest.json>
```

## 核心流程与标准契约 (Fast-path Contract)

1. **Stage 0 统一命名规范 (Title Standardization)**：
   - 自动清洗时间戳后缀（`_20260425...`）、清洗修饰符号（`❖`、`【解析版】` 等）；
   - 自动识别匿名试卷（如 `xPad_paper_...`），从 PDF 首页文本恢复真实试卷名称；
   - 统一年份连字符（`2018-2019`），规范中英文括号。
2. **6 大试卷核心属性提取 (Metadata Extraction)**：
   - 自动解析 `年份`、`学校`（剥离区县前缀）、`地区`、`年级`、`学期`、`考试种类`（期中/期末/月考等）；
   - 考试种类优先由 LLM 分析试卷名与卷头推导，保底规则引擎托底；
   - 注入主试卷笔记、题目笔记 Frontmatter 及 manifest。
3. **拓扑结构与题库规范一致 (Topology Integrity)**：
   - 严格遵循 `questions/` 与 `questions/answers/` 目录组织：
     - `<试卷名>.md`（嵌入各大题及题目卡片）
     - `questions/Q*.md`（原子题笔记）
     - `questions/answers/Q*A1.md`（独立解析笔记）
   - 坚决不创建中间多层子目录，不生成 `.canvas` 文件。
4. **题号绝对不变与大题分节呈现**：
   - 完整保留 `## 一、选择题`、`## 二、填空题`、`## 三、解答题` 等原卷分节；
   - 题目编号保持原试卷题号绝对不变。
5. **选择题与填空题答案严禁“详见解析” (Forbid '详见解析')**：
   - 选择题严格提取选项（A~F 或组合）；
   - 填空题提取纯净数值、表达式或序号推导（如 `6`、`\frac{2\sqrt{39}}{3}`、`①③`）；
   - 剥除行内题号、Markdown 标题（`## 15.`）、`【答案】` 重叠引起的答案重复。
6. **正文杂质清洗与答案边界优先截断 (Noise Cleansing)**：
   - 物理过滤整行“草稿纸”、“草稿区”等水印噪音；
   - 彻底清除“作答区”引导提示语；
   - 优先探测答案解析总标题行（`# ...【答案解析】`），杜绝试卷尾部大标题混入最后一题。
7. **难度等级智能映射 (Difficulty Normalization)**：
   - 识别原文中出现的 `## 难度 | ★★★★★`、`## 难度`、`【难度】`；
   - 转换为数字等级 `1, 2, 3, 4, 5` 写入题目 Frontmatter（`难度: 5`）；
   - 题干与解析正文中的难度标记彻底清除。
8. **解析零吞噬与长推导保护 (Zero Explanation Swallowing)**：
   - 严禁因标记清洗导致原卷已有的实质解析被清空并降级为“本题未单列解析”；
   - 单行 `【答案】` 后紧跟的长推导公式与推断必须完整保留为 `【解析】`；
   - 审计门禁严厉拦截实质推导被降级的情况。
9. **按需渲染【分析】模块 (Conditional Analysis Rendering)**：
   - 当原卷无单列实质分析时，答案栏目严禁出现 `> > [!note]- **【分析】**`，直接呈现【答案】和【解析】；
   - 严禁输出“本题未单列分析。”、“本题解析推导如下：”等虚假占位符。

## 审计硬门禁 (Audit Gate)

运行结束后自动触发 `audit_manifest`：
- 校验主笔记中 6 大属性的完整性；
- 断言选择题与填空题答案非空且严禁为 `详见解析`；
- 断言解析零吞噬：凡原卷有实质推导的题目，严禁输出“本题未单列解析”；
- 断言答案栏目无无意义的分析占位符（“本题未单列分析”/“本题解析推导如下”）；
- 断言无意外生成的 `.canvas`；
- 断言题目与答案数量 100% 吻合。
