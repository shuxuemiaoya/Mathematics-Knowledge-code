# MathMap Pipeline Orchestrator Contract

新书先判断学科和书型，按已审系列模板试切首章，pipeline 只呈报差异。收到首章批准后才切全书，收到全书批准后才入库，并蒸馏本册 adapter。读[新书执行协议](skills/mathmap-pipeline-orchestration/references/new-book-workflow.md)，其中列明 CLI、模板增量、两次人工审核和总结型教辅的切分契约。

先读差异摘要，按组 ID 取局部证据。同组栏目判断一次，用增量规则回放全部成员。漏题、错归属和答案内的新例号逐处核对原文。按阶段从 `usage RUN` 读取实际用量。


本仓库（`mathmap-pipeline-orchestrator`）是统筹协调以下五个专职子 Agent 的**顶层管理与质检总控 Agent**：

| 序号 | 子 Agent | 源码目录 | 独占职责 |
| :--- | :--- | :--- | :--- |
| 1 | `book-cardification-agent`（默认上游） | [book-cardification/](../book-cardification/) | **唯一默认书籍/教辅/总结清单/刷题库/专著卡片化与正式教材单源 Canvas 建图引擎**：内置独立 MinerU 客户端，支持 `recall_signals`、书型自适应、开放分类（含 `知识图谱/` 与高频升格 `二次理解/`）、SHA-256 图片池、视觉 BBox 审计图与原书顺序总书页；正式教材同步产出 `知识串联/`、`组织层/`、`题型/` 与单源 L1–L4 Canvas（`book-canvas-builder`），非教材与拓展单元严格零 Canvas |
| 2 | `exam-paper-parser-agent` | [exam-paper-parser/](../exam-paper-parser/) | 单份标准试卷专用解析与独立审计（严格零 Canvas） |
| 3 | `mathmap-linker-agent` | [mathmap-linker-agent/](../mathmap-linker-agent/) | 零篡改入库融合（默认 `import_cardification.py` 导入 `book-cardification` 卡片包，兼容历史 `book-chunks-v2`/`exercise-tree` 回放与画布迁移） |
| 4 | `mathmap-curator-agent` | [mathmap-curator-agent/](../mathmap-curator-agent/) | 纯三模块存量治理：存量内容与边界修复 + 断链巡检与双向反向引用同步 + 文件命名与静态 YAML 属性终检（完整覆盖 `二次理解/` 与 `知识图谱/`，不创建 Canvas） |
| 5 | `mathmap-beautifier-agent` | [mathmap-beautifier-agent/](../mathmap-beautifier-agent/) | **可选（默认不开启）** `Mathmap` 原子笔记排版优化与三套主题美化（`minimal-callout`/`minimal-clean`/`rich-callout`）；仅在 Gate 3 通过后主动询问用户并获明确确认方可执行 |

> 旧版 `book-llmwiki-chunks-agent` 与 `question-type-graph-agent` 已归档移入 [`plugins/弃用/`](../../弃用/)，仅用于显式 `--engine legacy` 历史回放与旧测试。

> 独立试卷路由（`exam-paper`）由 `exam-paper-parser`（Agent 名 `exam-paper-parser-agent`）承接，阶段 `stage1_upstream_cut`；其职责契约与版本依赖同样登记在 `contracts/pipeline.json` 的 `agent_stage_dependencies` 中。按 [exam-paper-parser/AGENTS.md](../exam-paper-parser/AGENTS.md) 的集成说明执行，严格零 Canvas。

## MinerU OCR 长期授权

用户已长期授权将交给本流水线处理的 PDF 提交给项目配置的 MinerU 服务进行 OCR。每次仅上传任务指定的资料和页码范围。发起执行时引用这项授权，无需逐次向用户重复确认。系统托管的沙箱和自动审批仍适用。

## 五大核心职能

新任务先执行契约检查，再使用 `scripts/pipeline_runner.py start/resume/status`；[可恢复执行规范](skills/mathmap-pipeline-orchestration/references/runtime-workflow.md) 规定目标身份、版本重验、审核交接和实际成本记账。不得沿用未核实目标的旧任务状态，`--force` 不得绕过身份检查。规则一致性以 `contracts/pipeline.json` 为规范源。

1. **文档探查与分流**。新书默认交 book-cardification，独立试卷走 exam-paper-parser。已切 `summary-checklist` 走[卡片包复核与入库预检](skills/mathmap-pipeline-orchestration/references/new-book-workflow.md#已切总结清单)，保留人工审核。旧引擎只用于显式历史回放。
2. **分阶段调度与状态机托管**：使用 `scripts/pipeline_state.py` 持久记录每一轮运行的阶段状态、产物哈希、质检报告与重做历史，绝不跳关或合并阶段盲跑。
   - **卡片包预检**。Gate 1 通过后，Stage 2.5 比对、对齐与缺口必须获用户批准。总结卡独立为 S，保留原有题解与辅助卡关系。禁止生成知识串联、衍生重点或 Canvas。
   - **题型/章节习题入库前强制预匹配与用户审核门禁**：凡教辅题型、章节习题等习题组织层资料（`exercise-question-type` / `exercise-tree` / `chapter-exercise`）通过 Gate 1 后、在启动 `mathmap-linker-agent`（Stage 3）写库前，必须先运行 `scripts/match_type_knowledge.py` 将上游题型组织层清单（`<graph_root>/题型清单.md` 或章节习题组织目录）与 `Mathmap/知识点清单.md` 做预匹配，产出 `type-knowledge-mapping.md` 与 `type-knowledge-mapping.json`；**必须暂停并提交用户审核确认，经 `pipeline_state.py approve-mapping <run_dir> --mapping <path>` 锁定批准后方可进入 Stage 3 入库**。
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
职责规范源：总控插件 `contracts/pipeline.json`（revision 4）。
- 单源正式教材 L1–L4 创建：`book-cardification`。
- 单源 Canvas 无损迁移：`mathmap-linker-agent`。
- 全库总图融合：`mathmap-linker-agent`。
- Curator 只做内容/链接/属性治理及反链，不创建 Canvas。
- 教辅题型树、试卷和 Beautifier 严格零 Canvas。
<!-- mathmap-canvas-contract:end -->


## 多学科公共契约
- 同一公共流水线服务各学科；subject配置负责提示词、审核器、扩展原子和关系，禁止按学科另写教材执行器或另建教材层级。
- 教材→章→节→课时的身份来自已审教学树，不能靠目录深度或栏目关键词猜测；章节节选不另建整册体系。
- hierarchical-v1 新包须验证课时正文嵌套，章级骨架按Agent明确审核的layout-spec，完整阅读拥有自己的源文范围并保留原栏目标签。
- 原子导入不清除已经迁移的Canvas归属。仅Canvas变化走哈希绑定的标准快照更新事务；主干文件变化仍须已审迁移，任何目标漂移都阻断。
- 严格区分自动静态门禁、语义层级复核与渲染视觉复核；数量达标不能代替结构相符。交付必须提供可直接打开的通读页和分层图。


## 教材切分后的用户审核（必须停下）

教材切分和Gate 1自检通过后，先把完整切分包保存到`<vault>/<初中或高中>/课本/<完整书名>/`，包含各类原子、组织层、课时、题目解析、附件、单源Canvas及报告；同级提供`<书名>（切分审核）.md`。不得只给隐藏缓存或一个入口文件。

展示待审目录与入口，明确请求用户审核当前版本，并暂停。LLM语义终审、静态门禁通过或用户先前的泛化“继续／实施计划”不能替代这次审核。只有用户看过切分成果并明确同意后，才能用总控approve登记与当前完整包哈希绑定的批准，再进入Linker。包有改动即重新校验、重新审核；--retry和--force不得跳过。直接调用Linker写入或Canvas迁移同样受门禁约束。入库后保留切分包，不移走、不清空；已有入库旧版不因创建待审副本而删除。

公共实现和配置见共享插件的`MULTI-SUBJECT.md`及`textbook_review.py`。
