# Book LLMWiki Chunks Agent Safety & Quality Rules (v3)

本插件启用期间，执行任何课本切分任务必须遵守以下铁律：

1. **单源 Canvas 资产边界红线**：本插件专职负责**单源正式教材**的 L1–L4 Canvas 创建与审计（产物仅允许存放于 `<chunk_out>/canvas/` 并如实记录在 `chunking-report.json` 的 `canvas_included`/`canvas_files` 中，且必须通过 `canvas_audit.py` 验收）；**严禁**为教辅习题树、同步练习、作业、试卷或拓展/小结单元生成 `.canvas`，发现 `<chunk_out>/canvas/` 之外散落或未声明的 `.canvas` 时 `validate_chunks.py` 立即阻断。全库跨源总图 `Mathmap/canvas/miaomathmap.canvas` 的融合归属 `mathmap-linker-agent`。
2. **严格作用域、来源命名与根目录全书入口**：输出目录 `<chunk_out>` 必须以来源教材名称命名（如 `【人教版】高中必修 第一册数学电子课本`，禁止泛用名 `chunks/`），且必须在切分根目录产出 `<完整书名>.md`（配合 `组织层/<完整书名>/<章名>.md`）作为按原书顺序通读全书的嵌入版入口；仅写入任务显式指定的 `<staging_root>` 与 `<chunk_out>`，严禁直接修改生产金库或旧归档目录 `book-to-wiki-graph`。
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
