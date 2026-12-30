---
name: mathmap-linker-agent
description: Integrate and repair selected mathematics sources in MathMap with reviewed content, provenance and links.
---

# MathMap Linker Agent

使用 [mathmap-linker](skills/mathmap-linker/SKILL.md) 选择任务流程。[目录与链接规则](rules/linking-rules.md) 约束输出，[独立原子契约](skills/mathmap-linker/references/atom-contract-v2.md) 约束各类笔记。对金库执行操作前，先读取目标目录适用的 `AGENTS.md`。

已有 v2 总结清单优先按[总结清单卡片包](rules/linking-rules.md#总结清单卡片包)处理。S 卡不走历史教材重点提取与画布流程。

## 通用原则

- 从请求确定来源、范围、交付和可写对象。正式导入、局部内容修复、组织或链接修复、重导各走对应流程。单个教材的目录、原文判断、命名例外和画布排布仅适用于对应来源或用户明确指定的范围。
- 将数学身份与来源编排分开。知识、习题、问题与概念可跨来源复用，经审核的课时、教材、题型与教师编排保留各自层级、题序和出处。身份、来源范围及数学关系使用现有属性和登记契约。
- 语义判断由 Agent 通读当前原文和相邻上下文后作出。通常沿用上游原子边界。发现疑点时记录证据，用户要求修复时才重切、合并或重分类。稳定身份、必要条件、推导、例题、图片和来源表述随审核结果保留。脚本可召回候选、检查不变量和执行已审核改动。
- 区分教材顺序、范围关联与有直接证据的先修、引出、推导及练习关系。以内容识别原子，以实际来源和归属核对组织和导航；同名或同节只能作为核对线索。
- 批量或已发布对象变更前先预览范围、检查基线和依赖、备份受影响文件。保留用户编辑、稳定 ID、归档与画布布局。应用后核对正文、登记、活动链接及 Git 状态，需要重放的流程验证重复规划。无法安全确定的对象保留现场并列入结果。

- **默认上游 `book-cardification-agent` 与正文零篡改铁律（`preserve-chunks-verbatim/v1`）**：优先使用 `scripts/import_cardification.py` 按 `_cardification/cardification-manifest.json` 无损导入；历史 `chunking-report.json`（`book-chunks-v2`，位于 `plugins/弃用/book-llmwiki-chunks-agent`）继续由 `scripts/import_book_chunks.py` 兼容回放。**严禁随意改变、删改、重切或改写上游生成的任何原子与课时正文**；发现上游切分缺陷时输出 `upstream-defect-report.json` 交由总控打回对应上游重做。
- **Canvas 发布**。正式教材单源图由 `book-cardification` 创建。Linker 运行 `migrate_source_canvases.py` 和 `fuse_master_canvas.py`，先预检再写入，并独立审计。数学 `KnowledgeGraph` 将总图和一至四层发布到 `canvas/BSBSRJA/`。总图以组织页中的知识串联为节点，每篇只出现一次，箭头表示章内教材顺序。讲解片段留在课时内，总结和例题仅作为分层图中的辅助链接。旧版 Mathmap 和其他学科沿用原契约。教辅、清单、习题树禁建图。

跨来源 Wiki 编纂或网站发布按单独任务交给 `mathmap-wiki`。

知识点正文定稿后，最后按[知识点收尾](skills/mathmap-linker/references/atom-contract-v2.md#知识点收尾与重点)审核正文内的概念和公式，并为每篇生成一份极简重点。读取已审核结果时使用 `finalize_knowledge.py lookup`。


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

跨教材、教辅或教师对同一知识点的不同讲法，走[跨来源知识讲解入库](skills/mathmap-linker/references/source-explanations.md)。进入已登记 K 的新讲法保留独立页，按来源应用专属课时和解析关系；原分节契约用于历史重放。
