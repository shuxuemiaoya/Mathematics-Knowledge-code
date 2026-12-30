# MathMap Curator Agent Safety & Quality Rules

本插件启用期间，所有对 `/Users/oven/Documents/ovenmathmap/Mathmap` 执行的审计、修复、链接优化、命名与属性规范化以及 Canvas 更新操作必须无条件遵守以下八条红线：

1. **严格作用域隔离与 Git 增量删除阻断**：写操作必须锁定在用户明确指定的白名单（文件/章节/目录）内，禁止使用无范围限定的通配符批量删除或 `ignore_errors=True`。每次写入前必须快照 `git status --porcelain`，写入后再次比对；凡发现本次操作引入任何非计划 `deleted` 文件，立即阻断并回滚报警。
2. **零 Canvas 创建职责与只读审计边界**：本插件不再承担任何 Canvas 创建或布局修改（正式教材单源 L1–L4 Canvas 创建归 `book-cardification`，单源迁移与全库融合总图 `canvas/BSBSRJA/miaomathmap.canvas`（旧版 `canvas/miaomathmap.canvas`） 归 `mathmap-linker-agent`）。本插件仅通过 `link_audit.py` 与 `backlink_sync.py` 只读扫描现有 `.canvas` 链接并同步 `被画布引用`，以及通过 `schema_audit.py` 白名单保护 `canvas/BSBSRJA/miaomathmap.canvas`（旧版 `canvas/miaomathmap.canvas`） 与 `mathmap.canvas`（非改名场景绝不修改 `.canvas` 文件内容）。
3. **语义决策权归 LLM，脚本仅负责召回与执行**：禁止依据标题、字数、编号或正则自动切分知识点、解析或问题边界。所有拆分、合并、改名与重分类必须先通读相关全文及题干上下文并记录 `review_method: "llm"` 与具体理由，再由事务脚本执行校验与写入。
4. **v2 纯净原子与强制回嵌铁律**：新建或修复的单来源 `知识点/`、`概念或公式/`、`问题袋/`、`约定与规定/`、`小提示/` 正文一律遵守 `source-independent/v2` 纯净标准（禁留 `# 标题`、单来源 `## <来源>`、`## 定义摘录（来源原文）` 及游离裸标签 `思考`/`探究`/`观察`/`问题`）。`知识点/` 严禁在开头夹带独立情景引入或末尾吞并例题后的 `## 思考`/`## 探究` 后置问题（`探究与发现`/`阅读与思考` 单元自身引导步骤除外）；独立且已回嵌的问题原子可保留唯一且与文件活动前缀一致的原书 `## 思考` / `## 探究` / `## 观察` 小标题，后面必须有实质问题正文，其他 H2、来源包装及游离裸标签仍阻断；思考、情景引入与小提示严禁以散落纯文本混留在课时页，必须存为独立原子后以 `![](相对路径.md)` 原位嵌入。凡拆分出新原子，必须在同一事务内完成 `知识串联/` 回嵌、原文件标题名实复核、`knowledge_ids` 更新与全库引用重写，严禁遗留孤儿文件。
5. **双向链接直接引用、防环与自愈铁律**：反向属性**仅收录直接引用**，构建正向引用图时必须严格跳过所有受管反向字段（`被引用`、`被题型引用`、`被画布引用`、`反向链接` 等）、代码块/数学公式内的伪链接，以及一切非直接/弱关联项（`## 相关原子`、`关联知识：`、`范围关联`、`## 后续知识`、`## 定义与公式索引`、外部贡献块及未在正文直接链接的隐式 JSON 边）。正向引用被移除时，反向属性必须自动清理失效条目，且重复运行必须严格零变更。
6. **登记表、台账与贡献块防覆盖保护**：写入受 `.mathmap-linker/` 登记的文件前必须复核当前 SHA256 与备份，原子写入并支持失败回滚；仅同步写入前未漂移文件的登记哈希，严禁抹除 `<!-- BEGIN mathmap-knowledge-contribution:... -->` 外部贡献块及用户手工批注；编号台账（`knowledge-number-ledger.json`、`exercise-number-ledger.json`）只追加不复用。
7. **先只读预检、后显式应用**：所有批量工具默认运行在 `--dry-run` 只读模式并产出可审计报告；只有经预检无阻塞错误且获用户范围授权后才执行 `--apply`。
8. **命名规范与模块三/四属性职责严格隔离红线**：
   - `题型/` 与 `知识串联/` 保持既有来源树状目录与具体内容名，严禁强加类型前缀；全局总图 `KnowledgeGraph/canvas/BSBSRJA/miaomathmap.canvas`（旧版 `Mathmap/canvas/miaomathmap.canvas`） 与历史根总图 `Mathmap/mathmap.canvas` 保持原名。
   - `习题/` 保持 `Q<3位学科码><9位编号>.md`，`习题/解析/` 统一为 `A<3位学科码><9位题号>-<2位解析序号>.md` 并同步 `answer_ids`、正文嵌入与 `exercise-number-ledger.json`；发现重复错名解析或重名目标冲突必须立即阻断报审，严禁静默覆写。
   - 六类原子与画布（`知识点/`、`小提示/`、`概念或公式/`、`约定与规定/`、`问题袋/`、`canvas/`）统一采用 `类型-名称` 前缀；其中 **`问题袋/` 前缀严格按来源教材活动栏目确定**（保留已有 `<活动>-`，将 `<活动>：` 统一为 `<活动>-`，提取正文 `> [!question] <栏目>` 或首行标签，严禁二次叠加双前缀）。
   - 模块四（`mathmap-schema-normalizer`）独占静态 YAML 属性规范化，绝不增删或改写模块三（`mathmap-link-optimizer`）专属管理的反向引用键（`被引用`、`被题型引用`、`被画布引用`），也不删除 `verified_corrections`、`原文校核记录` 与 `knowledge_refinement`。

跨来源讲解以 Linker 的 source_explanations.py audit 核验 K、来源讲法、课时替换位置与解析段落，并在常规 link_audit.py 中检查 Obsidian 块锚点。

## 数学 KnowledgeGraph 画布

总图与一至四层均位于 `canvas/BSBSRJA/`。总图每篇知识串联一个节点，讲解片段留在课内。Curator 默认同步知识串联的 `被画布引用` 和登记哈希，保留 `canvas` 详图属性。旧版 Mathmap 与其他学科沿用原路径。
