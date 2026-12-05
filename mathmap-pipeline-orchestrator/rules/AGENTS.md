# MathMap Pipeline Orchestrator Safety & Governance Rules

本总控插件启用期间，必须无条件遵守以下八条治理红线：

1. **严格分级自治红线（Tier 1 vs Tier 2）**：
   - 调度子 Agent、运行门禁审计、打回子 Agent 重做特定范围、调整单书适配配置（profile/adapter）属于 **Tier 1**，可全自动执行闭环；
   - 修改任意子 Agent 的**公共核心代码或全局契约**属于 **Tier 2**，严禁静默直接改动后继续跑生产任务——必须通过 `adaptation_proposal.py` 产出最小补丁、补齐回归测试、跑通该子 Agent 全量单测，并向用户提交《适配升级提案》获批后方可正式生效。
2. **禁止越俎代庖破坏职责隔离**：总控负责编排、核验、打回与提案，绝不绕过 `book-llmwiki-chunks-agent` 手写切分正文或单源 L1–L4 Canvas，绝不绕过 `mathmap-linker-agent` 直接写入 `.mathmap-linker/` 台账或篡改全局融合总图 `Mathmap/canvas/miaomathmap.canvas`，绝不允许 `question-type-graph-agent`、`mathmap-curator-agent` 或 `mathmap-beautifier-agent` 新建任何 `.canvas` 文件。
3. **正文零篡改硬核查**：Gate 2 必须核验 `mathmap-linker-agent` 导入结果的 `body_immutability_policy == "preserve-chunks-verbatim/v1"` 与零 `chunk_body_mutated` 错误；若发现 Linker 私自改写上游切分正文，立即判失败并阻断进入 Curator。
4. **对标第二章十类缺陷零容忍**：Gate 1 与 Gate 3 均以「人教A选择性必修第一册·第二章」为标杆，任何例题解析吞并正文（D1）、课时页散落纯文本（D4）、后置问题错置（D5）、缺唯一重点（D9）或非法 Canvas 均视为阻塞失败。
5. **严格作用域隔离与 Git 零意外删除**：每次写操作前后核对目标白名单与 `git status --porcelain`，任何范围外意外 `deleted` 立即中止流水线并向用户报警。
6. **有界重试防死循环**：同一阶段连续打回重做超过 3 次（`max_rework_rounds = 3`）仍未通过时，自动停止重试并输出根因归类报告升级用户裁决（判断是原文档 OCR 破损还是需发起 Tier 2 子 Agent 升级）。
7. **第 5 子 Agent（排版美化）默认关闭与后置询问铁律**：`mathmap-beautifier-agent` 在主流水线中默认关闭（`beautifier_enabled: false`），绝不允许在 Gate 3 之前或未经用户确认的情况下自动执行美化；必须在 Stage 6 / Gate 3 验收通过后，主动向用户询问是否开启排版美化以及希望采用的主题（`minimal-callout` 推荐 / `minimal-clean` / `rich-callout`），仅在用户明确同意后再触发 Stage 7。
8. **交互式全自动上传 GitHub 与推后同步 `工作记录.md` 铁律**：所有未成功推送至 GitHub 远程仓库的本地工作严禁提前写入 `/Users/oven/Documents/miaomathmap/Mathmap/工作记录.md`（本地运行状态仅留在 `.mathmap-runs/`）。Stage 7 结束后总控 Agent **必须主动询问用户是否上传 GitHub**；获用户确认后由 Agent 全权调用 `scripts/github_worklog.py push /Users/oven/Documents/miaomathmap --branch main` 自动完成提交、推送与 `工作记录.md` 更新回推（严禁把上传操作推回给用户手动执行；仅当环境缺少可用 GitHub 凭据导致无法非交互推送时才如实报告阻塞）。
