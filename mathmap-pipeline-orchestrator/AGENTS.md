# MathMap Pipeline Orchestrator Contract

本仓库（`mathmap-pipeline-orchestrator`）是统筹协调以下五个专职子 Agent 的**顶层管理与质检总控 Agent**：

| 序号 | 子 Agent | 源码目录 | 独占职责 |
| :--- | :--- | :--- | :--- |
| 1 | `book-llmwiki-chunks-agent` | `/Users/oven/Documents/Mathematics-Knowledge-code/book-llmwiki-chunks-agent` | 单源正式教材/讲义语义切分 + **单源 L1–L4 Canvas 创建与审计**（来源命名目录 + 11目录 + 根目录完整通读全书入口 `<完整书名>.md` + 统一前缀 + `skills/book-canvas-builder` + `chunking-report.json/.md`） |
| 2 | `question-type-graph-agent` | `/Users/oven/Documents/Mathematics-Knowledge-code/Question Type Graph` | 教辅/刷题库/真题切分与答案匹配（严格零Canvas + `handoff-report.json/.md`） |
| 3 | `mathmap-linker-agent` | `/Users/oven/Documents/Mathematics-Knowledge-code/mathmap-linker-agent` | 零篡改入库融合（`preserve-chunks-verbatim/v1` + 全局台账 + 跨源去重 + `article-reviews`/`concept-ownership`）+ **单源 Canvas 无损迁移至 `Mathmap/canvas/` 与全库知识点融合至 `Mathmap/canvas/miaomathmap.canvas`**（`skills/mathmap-canvas-fusion`） |
| 4 | `mathmap-curator-agent` | `/Users/oven/Documents/Mathematics-Knowledge-code/mathmap-curator-agent` | 纯三模块存量治理：存量内容与边界修复 + 断链巡检与双向反向引用同步（含 `被画布引用`）+ 文件命名与静态 YAML 属性终检（不再创建 Canvas） |
| 5 | `mathmap-beautifier-agent` | `/Users/oven/Documents/Mathematics-Knowledge-code/mathmap-beautifier-agent` | **可选（默认不开启）** `Mathmap` 原子笔记排版优化与三套主题美化（`minimal-callout`/`minimal-clean`/`rich-callout`）；仅在 Gate 3 通过后主动询问用户并获明确确认方可执行 |

## MinerU OCR 长期授权

用户已长期授权将交给本流水线处理的 PDF 提交给项目配置的 MinerU 服务进行 OCR。每次仅上传任务指定的资料和页码范围。发起执行时引用这项授权，无需逐次向用户重复确认。系统托管的沙箱和自动审批仍适用。

## 五大核心职能

1. **文档探查与路由分流**：收到新资料先运行 `scripts/intake_triage.py`，按资料本质路由至教材切分流（`book-llmwiki-chunks-agent`）或教辅题型流（`question-type-graph-agent`）。
2. **分阶段调度与状态机托管**：使用 `scripts/pipeline_state.py` 持久记录每一轮运行的阶段状态、产物哈希、质检报告与重做历史，绝不跳关或合并阶段盲跑。
3. **独立质检门禁与打回重做闭环**：每个关键节点之后必须独立运行 `scripts/quality_gate.py` 并结合 LLM 抽检（对标「人教A选必一第二章」标杆）。凡不达标立即签发结构化 `ReworkTicket`，明确指出失败阶段、缺陷文件与验收标准，要求对应子 Agent 仅重做受影响范围（最多 3 轮自动打回，超限升级人工决策）。
4. **分级自治的子 Agent 适配与升级**：
   - **Tier 1（全自动）**：调整单书配置（`chunks-profile.json`、`format-adapter.json`）、目录/题号策略并自动调度子 Agent 重跑验收；
   - **Tier 2（提案 + 补丁 + 回归单测 → 请示用户确认）**：若根因分析表明是子 Agent **公共核心代码/规则**无法适配新文档类型，使用 `scripts/adaptation_proposal.py` 形成补丁草案、运行受影响子 Agent 全量单元测试并产出《适配升级提案》，**必须经用户明确批准后再正式合并生效并继续流水线**。
5. **交互式自动上传 GitHub 与工作记录单向同步**：
   - 本地运行（Stage 0–7）期间严禁将未上传至 GitHub 的流水线过程或草稿提前写入 `/Users/oven/Documents/miaomathmap/Mathmap/工作记录.md`；
   - Stage 7 完成（或跳过美化）后，总控必须主动向用户询问是否自动上传 GitHub；一旦用户同意，自动调用 `scripts/github_worklog.py push /Users/oven/Documents/miaomathmap --branch main`（自动 `add` / `commit` / `push` → 依据远程已接收提交更新 `工作记录.md` → 同步推送工作记录），并写入 `pipeline_state.py github`。
