# Book LLMWiki Chunks Agent Safety & Quality Rules (v3)

本插件启用期间，执行任何课本切分任务必须遵守以下铁律：

1. **单源 Canvas 资产边界红线**：本插件专职负责**单源正式教材**的 L1–L4 Canvas 创建与审计（产物仅允许存放于 `<chunk_out>/canvas/` 并如实记录在 `chunking-report.json` 的 `canvas_included`/`canvas_files` 中，且必须通过 `canvas_audit.py` 验收）；**严禁**为教辅习题树、同步练习、作业、试卷或拓展/小结单元生成 `.canvas`，发现 `<chunk_out>/canvas/` 之外散落或未声明的 `.canvas` 时 `validate_chunks.py` 立即阻断。全库跨源总图 `Mathmap/canvas/miaomathmap.canvas` 的融合归属 `mathmap-linker-agent`。
2. **严格作用域、来源命名与单文件组织层入口**：输出目录 `<chunk_out>` 必须以来源教材名称命名（如 `【人教版】高中必修 第一册数学电子课本`，禁止泛用名 `chunks/`），`组织层/<体系名>.md` 须通过 `![...](...)` 直接嵌入原书/原来源全部内容（每书/体系仅保留单一 `.md` 文件，**严禁建分章子目录**）；独立切分包根目录产出 `<完整书名>.md` 作为通读入口；小学/情景式教材的 `知识串联/` 课时名与对应四层画布必须采用 `<原书课名>（<具体知识点名称>）` 格式；所有文件名严禁携带 `（教材原序）` 标记（改为写入 YAML 属性 `source_order_preserved: true` / `教材原序: true`）；仅写入任务显式指定的 `<staging_root>` 与 `<chunk_out>`，严禁直接修改生产金库或旧归档目录 `book-to-wiki-graph`。
3. **LLM 100% 独占切分决策 + GraphRAG 多轮 Gleaning 零漏提**：
   - Python 脚本严禁按正则、字数或模板硬编码切分知识点、分类概念/公式或强套扁平课时布局；
   - 必须通过 `recall_scanner.py` 扫描全部公式/记法表信号、概念定义信号与教学过渡提问信号，由 LLM 逐窗口审读并 100% 问责（任何漏提的公式/符号记法表如「常用数集及其记法」或概念定义如「集合相等」均触发 `gleaning-job.json` 强制补全，严禁静默跳过）；
   - 课时组织优先采用 LLM 自主编排的层级 `lesson_layouts`，并完整建立多目标 `motivates`（如总引出问题同时关联列举法与描述法）；
   - 例题解析必须对照题干双端审核尾界，杜绝解析吞并后续正文（D1）；严禁通过 `inline_heading_lines` 剥离 `思考`/`探究`/`观察` 活动标题或跨越 `例题` 将后置问题倒吸进 `知识点/`（D5），由后置问题引出的性质/公式在 Pass 3 通过 `source_atom_id` 从 `problem_atoms` 摘录 `excerpt`。
4. **v2 纯净正文标准与正文安全内链**：单来源原子正文禁留 `# 标题`、`## <来源>`、`## 定义摘录（来源原文）`、游离裸标签及管理导航分节；所有概念、公式、重点、约定与小提示必须语义独立自洽并通过 KaTeX 校验；鼓励通过 `inline_anchors` 在 `知识点/` 安全纯文本首现处直链已提取的概念、公式与约定。
5. **报告即交接契约**：必须通过 `validate_chunks.py`（`status: "passed"`）并生成完整 `chunking-report.json`（含 `gleaning_audit`、`granularity_advisories`、`engine_version: "v3-llm-gleaning"`）与 `chunking-report.md` 方可交付。

6. **源序视图不降低 D5**：只有 LLM 显式声明且通过严格来源摘要、完整覆盖与实际嵌入顺序校验的 `teaching_excerpts` 才能呈现被 P/Q/A 穿插的同一完整 K。所有视图只属组织呈现、不新增 K/C/H；未声明视图仍按最新 D5 拒绝。独立 K 的 P 前提须逐字符精确源复制且不含设问；T 独占源消费不得与任何主干重叠。
7. **对标 `mathmap.canvas` 的画布美学与强逻辑拓扑铁律**（详见 `skills/book-canvas-builder/references/canvas-style-and-logic-rules.md`）：
   - **严格 `知识串联/` 来源与零孤立**：入图知识点 100% 源自 `知识串联/`，禁止私造非串联卡片；多知识点单元必须构建强逻辑连通 DAG，不得遗留无依据孤立节点；
   - **前向传递约简与零交叉树形排布**：L3/L4 知识主干严格自左向右单调推演（`right -> left`），严禁反向回穿边；强制执行**传递约简（Transitive Reduction）**剔除跨列冗余弦，并通过 **2-pass 重心法（Barycenter）消交叉 + 树形垂直居中对齐**消除网格砖头堆砌感；
   - **沉静灰边克制与去噪标签**：常规推导边一律使用沉静无色细灰线（`color: None`）且自动剔除「递进/延伸/推进/推广/应用/衍生/相关」等泛化废话标签；仅在关键数学转化边使用暖橙 `color: "2"` 并保留 `<= 5` 字精炼方法词（且仅置于宽阔相邻水平间隙，严禁标签遮挡卡片）；
   - **零蜘蛛网跨组路由与分层配色纪律**：L2 保持纯白极简零 `group`/零 `color`/零嵌入；多分组场景下跨子主题/跨专题/跨学科桥接一律走 **Group → Group 边框通道**并避开中间障碍分组，严禁长斜线硬穿卡片。

分类与边界复核统一遵守[源边界复核规范](../skills/book-llmwiki-chunks/references/source-boundary-review.md)：R/T 信号逐项问责、同一行多定义逐分句核查、图注不独立成片、短 LX 必须逐项终审，连续讲解声明 `continuity_groups`。阅读栏目按整篇源文呈现，禁止用讲解片段拼装。

练习闭合后的新教学目标必须独立建课时：即使无新标题、无情境引入或例号连续，也须通读原文判定；前后练习各归各课，详见[源边界复核规范](../skills/book-llmwiki-chunks/references/source-boundary-review.md#练习闭合后的新课时边界)。Python 仅召回候选并要求跨候选合并时的 LLM 同目标理由，绝不自动切分。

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
