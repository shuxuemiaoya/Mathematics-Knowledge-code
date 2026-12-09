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

新任务先执行契约检查，再使用 `scripts/pipeline_runner.py start/resume/status`；[可恢复执行规范](skills/mathmap-pipeline-orchestration/references/runtime-workflow.md) 规定目标身份、版本重验、审核交接和实际成本记账。不得沿用未核实目标的旧任务状态，`--force` 不得绕过身份检查。规则一致性以 `contracts/pipeline.json` 为规范源。

1. **文档探查与路由分流**：收到新资料先运行 `scripts/intake_triage.py`，按资料本质路由至教材切分流（`book-llmwiki-chunks-agent`）或教辅题型流（`question-type-graph-agent`）。
2. **分阶段调度与状态机托管**：使用 `scripts/pipeline_state.py` 持久记录每一轮运行的阶段状态、产物哈希、质检报告与重做历史，绝不跳关或合并阶段盲跑。
3. **独立质检门禁与打回重做闭环**：每个关键节点之后必须独立运行 `scripts/quality_gate.py` 并结合 LLM 抽检（对标「人教A选必一第二章」标杆）。凡不达标立即签发结构化 `ReworkTicket`，明确指出失败阶段、缺陷文件与验收标准，要求对应子 Agent 仅重做受影响范围（最多 3 轮自动打回，超限升级人工决策）。
4. **分级自治的子 Agent 适配与升级**：
   - **Tier 1（全自动）**：调整单书配置（`chunks-profile.json`、`format-adapter.json`）、目录/题号策略并自动调度子 Agent 重跑验收；
   - **Tier 2（提案 + 补丁 + 回归单测 → 请示用户确认）**：若根因分析表明是子 Agent **公共核心代码/规则**无法适配新文档类型，使用 `scripts/adaptation_proposal.py` 形成补丁草案、运行受影响子 Agent 全量单元测试并产出《适配升级提案》，**必须经用户明确批准后再正式合并生效并继续流水线**。
5. **一次确认、记录工作内容与上传 GitHub 一并执行**：
   - 本地运行（Stage 0–7）及用户尚未选择上传时，不将本次流水线过程或草稿写入 `/Users/oven/Documents/miaomathmap/Mathmap/工作记录.md`；保留已有记录。
   - Stage 7 完成（或跳过美化）后，主动询问是否“记录本次工作内容并上传 GitHub”。用户选择上传即同时授权记录与上传，无需再次询问是否写工作记录。
   - 确认后调用 `scripts/github_worklog.py push /Users/oven/Documents/miaomathmap --branch main --note "<本次已完成工作、范围与验收结果>"`：先生成工作内容记录，再把成果和 `工作记录.md` 一并提交、一次推送，核验远程后写入 `pipeline_state.py github`；不再先上传成果、再另行补推工作记录。
   - 推送失败时保留同一本地提交中的成果和工作记录供重试，不标记上传完成；重试不得重复追加本批次。

<!-- mathmap-canvas-contract:start -->
职责规范源：总控插件 `contracts/pipeline.json`（revision 1）。
- 单源正式教材 L1–L4 创建：`book-llmwiki-chunks-agent`。
- 单源 Canvas 无损迁移：`mathmap-linker-agent`。
- 全库总图融合：`mathmap-linker-agent`。
- Curator 只做内容/链接/属性治理及反链，不创建 Canvas。
- 教辅题型树、试卷和 Beautifier 严格零 Canvas。
<!-- mathmap-canvas-contract:end -->
