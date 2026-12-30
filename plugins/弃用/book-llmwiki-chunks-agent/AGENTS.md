# Book LLMWiki Chunks Agent Contract (v3 · LLM-Native Multi-Pass Gleaning)

本仓库（`book-llmwiki-chunks-agent`）专职负责**各学科教材与系统化书籍的 LLM 原生语义切分**，学科差异通过共享注册配置与提示词扩展表达。融合六大前沿工程与文献范式（Karpathy LLM Wiki 三层架构与 `Lint` 闭环、LumberChunker 滑动窗口边界检测、PageIndex 层级教学树、Microsoft GraphRAG 多轮 Gleaning 召回问责、Dense X 命题化卡片与 Meta-Chunking、KGGen 跨单元实体对齐），完全独立于已归档的旧版 `book-to-wiki-graph`。

## 核心哲学：切分决策 100% 归大模型，Python 零语义硬编码

- **Python 脚本只做四件事**：① 源码冻结与 MinerU OCR；② **零决策召回信号扫描（`recall_scanner.py`）**（标出每一处公式/记法表、概念定义、约定、小提示、过渡提问与粒度提醒，但绝不自作主张建卡或切分）；③ 强制执行 **GraphRAG Gleaning 问责门禁**、结构覆盖与十类缺陷校验；④ 严格按 LLM 编排的 `lesson_layouts` 与 `inline_anchors` 原子落盘。
- **LLM 独占全部语义决策**（经由 `prompts/01–04` 四阶段认知协议）：
  1. `01_structure_tree.md`（PageIndex）：按教学主题划分章/节/课时树；
  2. `02_lumber_chunking.md`（LumberChunker）：逐滑动窗口审读编号原文与召回信号，划分防臃肿、防过碎的 `K/P/Q/A/R/T` 原子，双端核验例题解析尾界（D1），并自主编排每课嵌套层级 `lesson_layouts`；
  3. `03_semantics_gleaning.md`（GraphRAG 多轮 Gleaning）：按严格数学分类标准区分 `公式/`（含标准符号记法表如常用数集及其记法、形式化表达式、运算性质与公式）与 `概念/`（含 `一般地…称为/相等` 等全部核心定义），允许概念+公式双提取，对全部召回信号 100% 问责（漏提即触发 `gleaning-job.json` 进入 Pass 2 补全），并声明 `inline_anchors` 与多目标 `motivates`；
  4. `04_critic_lint.md`（Karpathy Critic Lint）：落盘前独立复核公式/概念召回、粒度建议与课时引出关系。

## 刚性交付边界

1. **单源 Canvas 归属、美学风格与资产边界红线**：本 Agent 专职负责**单源正式教材**的 L1–L4 Canvas 创建与审计（经由 `skills/book-canvas-builder` 与 `scripts/canvas_updater.py` / `scripts/canvas_audit.py`，产出至 `<chunk_out>/canvas/`）；**严禁**为非知识点目录、纯练习、同步作业、试卷或拓展/小结单元生成 `.canvas`，也**严禁**在 `<chunk_out>/canvas/` 之外散落 `.canvas`。所有 Canvas 必须遵守对标 `mathmap.canvas` 的 [视觉美学与强逻辑拓扑规范](skills/book-canvas-builder/references/canvas-style-and-logic-rules.md)：严格 `知识串联/` 来源、前向 DAG 传递约简、2-pass 重心法消交叉与树形垂直居中、沉静灰线为主并剔除泛化废话标签、关键转化才用暖橙高亮、跨分组严禁长斜线穿卡。单源 Canvas 迁移入全库及跨源总图 `Mathmap/canvas/miaomathmap.canvas` 融合归属 `mathmap-linker-agent`。
2. **来源命名目录 + 根目录全书通读入口 + 11 目录对齐**：输出目录以来源书名命名，根目录直接产出 `<完整书名>.md`（逐章嵌通全书），内部严格遵守 Mathmap 11 内容目录（加可选单源 `canvas/`）与统一前缀 `prefixed-bound-v2`。
3. **正文安全内链 + 严格零改写原文**：主干原子基于冻结源 `source_range(s)` 切片，仅在 LLM 声明的 `inline_anchors` 安全纯文本处注入至概念/公式/约定的相对内链（避开公式与代码）。
4. **结构化交接报告**：必须通过 `validate_chunks.py` 并产出 `chunking-report.json`（`book-chunks-report/v1`, `engine_version: "v3-llm-gleaning"`, `body_immutability: "strict-verbatim"`, 如实记录 `canvas_included` 与 `canvas_files`）与 `chunking-report.md`。

## 源序呈现补充

- 原习题分组由 LLM 显式 `exercise_layouts` 决定，所有 Q 按原序恰好一次；原栏目标签与可选性保持。
- 课堂可通过经过完整覆盖、摘要与实际源序校验的 LX 源讲解视图呈现穿插式推导，完整 K 数学身份不变。不得把此能力作为取消 D5 的一般豁免；未声明或证据不足继续阻断。
- 独立 K 所需的 P 前提只允许严格 `context_source_ranges` 精确复制；纯旁注通过已绑定 T 的显式源消费处理。完整 K 与其视图不得同时嵌入同课，视图不新增 K/C/H。

- `阅读与思考` 按[整篇阅读契约](skills/book-llmwiki-chunks/references/whole-reading-units.md)以 `presentation: "whole-source"` 输出完整学习单元，不切讲解片段，不以原子嵌入拼装正文。

- 分类问责、并列定义、图注/短尾片段及连续讲解遵守[源边界复核规范](skills/book-llmwiki-chunks/references/source-boundary-review.md)。R/T 漏提与概念/公式一样触发复审；仅凭整行覆盖不得消掉多个定义。

练习闭合后的新教学目标必须独立建课时：即使无新标题、无情境引入或例号连续，也须通读原文判定；前后练习各归各课，详见[源边界复核规范](skills/book-llmwiki-chunks/references/source-boundary-review.md#练习闭合后的新课时边界)。Python 仅召回候选并要求跨候选合并时的 LLM 同目标理由，绝不自动切分。

## 课时拆分必须同步拆分四层画布

已审核为不同教学目标的正课课时，必须分别对应独立四层 Canvas，不能只拆 Markdown、改图标题或设置 `shared_lesson_canvas` 就宣告完成。同步核对每张图的 `scope_key`、知识点/例题/后置问题/趣味知识归属、该课时专属练习入口、三层图的两个课时入口和组织页 `canvas` 属性；不得让应用例题继续挂在前一课时的几何性质骨架下。

保护手工布局通过备份并迁移所属节点原对象实现：保留其 ID、坐标、尺寸、颜色和用户文案；各图内部连线原样保留。跨边界连线由 LLM 逐条审核，记录原边、数学依据及必要的先修入口/替代边，不能盲目保留造成悬空端点，也不能为了保留一条跨界线继续共用整图。先 dry-run 与可验证备份，写后检查节点归属、边端点、上下层导航及实际显示。

共用 Canvas 仅能来自用户明确要求或已存在的独立审核，不能作为课时拆分的默认替代。历史 `scope_keys` / `shared_lesson_canvas: true` 只描述旧状态，不能证明当前拆分已完成。`canvas_audit.py` 对两个不同课时仍指向同一四层图报告 `distinct_lessons_share_l4_canvas`；确需保留共用图时，必须在 `mathmap.shared_lesson_canvas_approval` 记录 `authorization: "user-explicit"` 或 `"reviewed-existing"`、`review_method: "llm"`、具体 `reason` 及完整 `lesson_keys`，只写共享标记或标题不放行。

## 例题身份与主要教学作用分开判断

- 一道完整的例题（题干、条件、配图、求解/证明任务及其解答）保持 `question` + 独立 `answer`，`question_role: "worked-example"`；不能仅因它承担推导示范、方法讲解或应用建模主线，就把整道例题改名为 `knowledge` 或额外复制一份 K。
- **例题可以引出其他知识点**：确有来源中的后继独立知识讲解时，在其真实位置保留 K，并以带原文范围与具体理由的 `motivates` 关系声明 `Q → K`（可多目标）。Q 的 `相关知识点` 表示它应用/涉及的已有 K，`引出知识点` 表示它实际引出的后继 K，两者不能混淆；没有后继独立知识讲解则不虚造 K，只保留 Q/A。
- **例题可以成为知识串联的主要讲解内容**：正式教材的一个已审定课时可以由若干例题、完整解答和后置思考承担主要教学，`knowledge_local_ids: []` 是合法状态；既不要求伪造情境引入，也不要求为凑数量创造 K/重点。按 `lesson_layouts` 与 `teaching_sequence` 中的 `worked-example` 记录实际主线即可，不另造“主要讲解知识点”身份。
- Q/A 主导的正式 `lesson-unit` 与纯课后习题集/题型树不同：前者保留知识串联和对应 L3 导航/L4 教学详图，后者继续禁止 Canvas。零 K 课时的 L4 可以 Q、后置问题和已有先修入口组织教学拓扑；连线由 LLM 根据原文通过 `lesson_spec` 明确声明，不能添加空 K 作骨架或凭阅读顺序伪造数学推导。
- 终审逐道核对例题身份、题干/解析尾界与教学作用。只将例题真正引出的独立知识内容切为 K，不能把例题内部求解再复制为 K，也不能因零 K 而删掉整个应用课时。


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
