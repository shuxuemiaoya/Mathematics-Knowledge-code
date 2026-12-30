---
name: book-cardification
description: PDF 卡片化。通过 MinerU 或已解析的页面块获取原文、公式和坐标，宿主只输出块 ID 分组和 Mathmap 语义属性。支持选页视觉复核与显式视觉转写。
---

# Book Cardification（按书型分组与出卡）

1. **以原书页面块为单位**。从 MinerU 取得原文与版面，保留书页顺序、公式与图表框。以语义决定哪几块共成一卡，按需复核复杂页面。
2. **开放式内容驱动分类与属性**：
   - 既兼容 `/Users/oven/Documents/miaomathmap/Mathmap` 既有核心分类（含新增的 `二次理解/`），**也不局限于旧分类与旧属性**；
   - 完全可以根据具体卡片内容自主定义新分类目录（如 `知识图谱/`、`方法模型/`、`实验探究/`）与新 YAML 属性（如 `kind: "知识图谱"`、`知识属性: "总结"`、`原栏目: "深度剖析"`、`覆盖范围`、`星级` 等）；
3. **按书籍类别自适应微调（对接 `mathmap-pipeline-orchestrator`）**：
   - 可直接传入总控的 `--processing-plan <run_dir>/processing-plan.json` 或 `--book-type`：
     - **`summary-checklist`（总结性知识清单 / 公式手册）**：**不建知识串联、不拆衍生概念/公式/重点、不建 Canvas**；聚焦 `总结性知识点/`（旧包兼容 `知识点/`，知识属性保留具体数学类别），保留 `小提示/`、`知识图谱/`、`约定与规定/`、`习题/解析`，并将高频特色栏目（如大量出现的「深度剖析」）自动升格为 `二次理解/`；
     - **`textbook`（正式教材）**：保留完整教学栏目并同步提炼 `概念`/`公式`/`重点` 与 `约定与规定`（`derived_conventions`）衍生卡；支持 `recall_signals` 召回（公式/定义/约定/脚注/练习闭合候选）、`inline_anchors`（含 `statement` 整句含行内公式内链）、`motivates_block_ids`（`引出知识点` 与 `相关知识点` 分离，允许零 K 例题主导课时）、`阅读与思考` 整篇保留（`presentation: "whole-source"`）；同时输出 `知识串联/<体系名>/<章>/<节>/<课时>.md`、`组织层/<体系名>.md`、`题型/按章节分类/<体系名>/<章>/<练习/习题>.md`（区分课时专属 `相关练习组织` 与节级 `相关练习组织（范围关联）`）与**单源 L1–L4 Canvas**（`canvas/`，拓展/小结/阅读单元禁建三/四层 Canvas）；支持 `--series-template` 与 `.mathmap-series/<subject>/<book_type>/*.json` 模板复用；
     - **`workbook-hybrid`（同步教辅/讲义）**：默认不强拆衍生概念/公式/重点，保留 `知识点/`、`二次理解/`、`小提示/`、`知识图谱/`、`习题/解析`；
     - **`exercise-exam`（纯题库/试卷）**：聚焦 `习题/` + 绑定 `习题/解析/` + 少量 `小提示/`；
     - **`monograph`（专著/论文）**：完全按内容自由定义分类与属性；
4. **扁平按类型存放 + 单一总书序嵌入式 Markdown**：不建章节树状文件夹；根目录生成 `<完整书名>.md`，按原书顺序使用 `![](相对路径.md)` 将全部物理卡片无缝串联（支持 `--book-index-mode details` 按章折叠，防止 2,000+ 卡片大书导致 Obsidian 渲染卡顿）；`知识图谱/` 保持纯净，不注入内联导航栏；
5. **跨页 KaTeX 自动愈合、同义栏目语义升格与配对体检**：
   - `stitch_and_crop.py` 在缝合 `continues_from_prev_page` 时自动识别并愈合跨页截断的 `$` / `$$` 定界符；
   - `profile_adapter.py` 将同义特色栏目（如「深度剖析」+「剖析」+「深度解读」）按语义组联合计数并统一升格至 `二次理解/`（同时保留精确 `原栏目`）；
   - `emit_cards.py` 对 `所属小节` 启用章节隔离 + 编号/后缀归一化匹配（如 `3.2 双曲线` 精准关联 `双曲线知识图谱`），并生成 `pairing_audit` 交由 `validate_cards.py` 核对卡片 ID、题解双向归属与窗口覆盖。缺解例题告警，悬空绑定或错窗、漏页、重页阻断。旧包即使缺少 pairing_audit 也须核对；
6. **所见即所得彩色视觉审计图 + 正式教材单源 L1–L4 Canvas（非教材严格零 Canvas）**：
   - 配合 [`book-canvas-builder`](../book-canvas-builder/SKILL.md) 为正式教材生成 `canvas/{一层,二层,三层,四层}/` + `canvas/索引.md`（也可通过 `run_cardification.py canvas --book-dir <dir> [--audit-only] [--preview-dir <pngs>]` 单独构建、审计与渲染预览）；
   - `summary-checklist`、`workbook-hybrid`、`exercise-exam`、`monograph` 及教材拓展/小结/阅读单元严格零 Canvas。

## 参考契约与提示词

- [扁平卡片分类、书型策略与开放属性契约](references/mathmap-card-schema.md)
- [默认 MinerU 语义分组协议](../../prompts/03_group_mineru_blocks.md)
- [可选 VLM 视觉分块 JSON 协议（v2）](references/visual-block-protocol.md)
- [Prompt 01 · 视觉窗口分块与转写](../../prompts/01_visual_cardify_window.md)
- [Prompt 02 · 视觉审计图复核](../../prompts/02_visual_audit_review.md)

## 标准命令

脚本根目录：`/Users/oven/Documents/Mathematics-Knowledge-code/plugins/mathmap/book-cardification/scripts`

### 默认模式

在插件根目录运行。若已有与整本原始 PDF 对应的扁平 `*content_list.json` 或 MinerU 结果 ZIP，增加 `--content-list <文件>` 即可离线使用。文件中的 `page_idx` 从原书第 0 页开始。默认优先走 **MinerU Cloud v4 API**（从环境或仓库 `.env` 读取 `MINERU_API_KEY`，也可用 `--env-file` 指定）：整本 `<=50` 页且 `<=200 MB` 直接上传原 PDF 免本地切片；超限时按 PDF 哈希与页段复用解析结果并按需切片（懒加载 PyMuPDF / pypdf，无硬性本地依赖）。`run-api` 外部云端 VLM 模式亦自动从 `.env` 读取 `CARDIFY_VLM_API_KEY` / `GEMINI_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `DASHSCOPE_API_KEY` / `DEEPSEEK_API_KEY` / `LLM_API_KEY`。

```bash
python3 scripts/run_cardification.py prepare \
  --pdf "/path/to/book.pdf" --output-root "/path/to/output_parent" \
  --source-name "2026高中知识清单数学" --book-title "2026版 高中知识清单 数学" \
  --source-label "2026版《高中知识清单·数学》" --pages 25-42 --book-type summary-checklist

# 宿主读取 _cardification/windows-manifest.json 列出的窗口。按 prompt_file 在 expected_output 写入块 ID 和属性。
# 大书推荐使用带波次并发上限（max_concurrency=5）、429 指数退避重试与断点续跑的分片工作流生成器：
python3 scripts/run_cardification.py plan-workflow \
  --book-dir "/path/to/output_parent/2026高中知识清单数学" \
  --shard-size 5 --max-concurrency 5 --agent-type self

python3 scripts/run_cardification.py build \
  --book-dir "/path/to/output_parent/2026高中知识清单数学" \
  --book-index-mode flat  # 千卡以上大书可改用 details 按章折叠防卡顿
```

可传 `--processing-plan <文件>` 继承总控的书型策略。默认预览图宽度最多 800 像素，原页按 240 dpi 渲染用于审计与裁图。用 `prepare --mode visual` 可以显式生成旧视觉任务。已有视觉窗口仍可直接用 build 构建。

### 方式二：外部云端 VLM API 全自动模式（Gemini / Qwen-VL / GPT-4.1 / Claude）

```bash
export CARDIFY_VLM_PROVIDER="gemini"            # 或 "openai" / "anthropic"
export CARDIFY_VLM_API_KEY="your-api-key"
export CARDIFY_VLM_MODEL="gemini-2.5-pro"

python3 scripts/run_cardification.py run-api \
  --pdf "/path/to/book.pdf" \
  --output-root "/path/to/output_parent" \
  --source-name "2026高中知识清单数学" \
  --book-title "2026版 高中知识清单 数学" \
  --source-label "2026版《高中知识清单·数学》" \
  --book-type auto \
  --pages 25-42 \
  --resume
```

## 审核交付门禁

产出完成后，必须向用户同时展示：
1. 命中的书籍策略（`book_type`）、自动升格的特色分类与自定义分类清单；
2. 根总书页 `<完整书名>.md` 与扁平类型目录；
3. 视觉审计图目录 `_cardification/audit-pages/` 与 `validate_cards.py` 校验结果。
