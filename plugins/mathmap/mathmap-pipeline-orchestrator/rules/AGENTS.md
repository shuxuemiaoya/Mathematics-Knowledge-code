# MathMap Pipeline Orchestrator Safety & Governance Rules

本总控插件启用期间，必须无条件遵守以下九条治理红线：

新任务运行前必须通过 `contract_audit.py` 并建立目标/来源/版本绑定，统一使用 `pipeline_runner.py` 保存恢复步骤、日志与成本。来源或目标变化不能作为“工具升级”重绑；只对真实受影响的阶段失效，不清零累计尝试。token没有实际usage时必须标记未知。大日志存文件，默认仅向对话返回摘要和异常项。

1. **严格分级自治红线（Tier 1 vs Tier 2）**：
   - 调度子 Agent、运行门禁审计、打回子 Agent 重做特定范围、调整单书适配配置（profile/adapter）属于 **Tier 1**，可全自动执行闭环；
   - 修改任意子 Agent 的**公共核心代码或全局契约**属于 **Tier 2**，严禁静默直接改动后继续跑生产任务——必须通过 `adaptation_proposal.py` 产出最小补丁、补齐回归测试、跑通该子 Agent 全量单测，并向用户提交《适配升级提案》获批后方可正式生效。
2. **禁止越俎代庖破坏职责隔离**：总控负责编排、核验、打回与提案，绝不绕过 `book-cardification-agent` 手写切分正文或单源教材 L1–L4 Canvas，绝不绕过 `mathmap-linker-agent` 直接写入 `.knowledge-linker/`/`.mathmap-linker/` 台账或篡改全局融合总图 `canvas/BSBSRJA/miaomathmap.canvas`（旧版 `canvas/miaomathmap.canvas`），绝不允许 `mathmap-curator-agent`、`mathmap-beautifier-agent` 或非教材卡片包新建任何 `.canvas` 文件。
3. **正文零篡改硬核查**：Gate 2 必须核验 `mathmap-linker-agent` 导入结果的 `body_immutability_policy == "preserve-chunks-verbatim/v1"` 与零 `chunk_body_mutated` 错误；若发现 Linker 私自改写上游切分正文，立即判失败并阻断进入 Curator。
4. **对标第二章十类缺陷零容忍**：Gate 1 与 Gate 3 均以「人教A选择性必修第一册·第二章」为标杆，任何例题解析吞并正文（D1）、课时页散落纯文本（D4）、后置问题错置（D5）、缺唯一重点（D9）或非法 Canvas 均视为阻塞失败。
5. **严格作用域隔离、Obsidian 可见审阅目录与 Git 零意外删除**：每次写操作前后核对目标白名单与 `git status --porcelain`，任何范围外意外 `deleted` 立即中止流水线并向用户报警。所有面向用户审阅的首章试切包与全书切分包必须直接输出至 Obsidian 可见路径 `<vault>/<学段>/课本/<书名>/`（禁止以 `.` 开头隐藏目录作为用户审阅入口；`.mathmap-runs/` 仅存放状态、日志与中间缓存）。
6. **有界重试防死循环**：同一阶段连续打回重做超过 3 次（`max_rework_rounds = 3`）仍未通过时，自动停止重试并输出根因归类报告升级用户裁决（判断是原文档 OCR 破损还是需发起 Tier 2 子 Agent 升级）。
7. **第 5 子 Agent（排版美化）默认关闭与后置询问铁律**：`mathmap-beautifier-agent` 在主流水线中默认关闭（`beautifier_enabled: false`），绝不允许在 Gate 3 之前或未经用户确认的情况下自动执行美化；必须在 Stage 6 / Gate 3 验收通过后，主动向用户询问是否开启排版美化以及希望采用的主题（`minimal-callout` 推荐 / `minimal-clean` / `rich-callout`），仅在用户明确同意后再触发 Stage 7。
8. **记录工作内容与上传 GitHub 同批执行**：Stage 7 结束后总控 Agent **必须主动询问用户是否“记录本次工作内容并上传 GitHub”**。选择上传即同时授权记录与上传，无需再询问工作记录。获确认后调用 `scripts/github_worklog.py push /Users/oven/Documents/miaomathmap --branch main --note "<本次已完成工作、范围与验收结果>"`，自动先写入 `Mathmap/工作记录.md`，再将成果与记录一并提交、一次推送并核验远程。用户尚未确认或选择暂不上传时，保留已有工作记录，不添加本次批次；运行过程仍留在 `.mathmap-runs/`。上传失败时保留整批本地提交供重试，不将 Stage 8 标记完成，不重复追加记录，不另行补推工作记录；不得将 Git 命令交回用户手动执行。
9. **外部 API 优先与极简本地环境铁律**：PDF/Word 转 Markdown、OCR、视觉理解、元数据抽取与缺解补全默认优先调用外部云端 API（MinerU Cloud v4 API、Gemini/OpenAI/Anthropic/DeepSeek/DashScope 等 HTTP API 或宿主多模态 Agent）；核心转换与单测优先保持 Python 标准库零重型依赖，严禁在本地部署重型模型或顶层硬绑定 `fitz`/`requests`/`pytest`。
