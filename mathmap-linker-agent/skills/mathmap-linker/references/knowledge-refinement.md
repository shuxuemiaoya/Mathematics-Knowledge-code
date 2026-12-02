# 知识点完整性与内容命名

本流程用于用户明确要求的知识修复。普通教材导入直接复用来源原子文件边界，发现独立阅读、分类或切分问题时，在导入计划中记录 `source_atom_issues` 并交回上游复核。来源完整性审核本身不启动知识页重组。已审核的历史精修继续按来源快照重放，导入计划同时显示继承的边界差异。

知识点以独立学习目标组织。正文应说明必要的对象、条件、局部符号、解释或推导、结论和配图；普通前置知识可以声明或链接，当前推理的“该图”“上面结果”、局部变量和公式编号必须在本页有依据。字数只召回复审，完整短性质和方法可以独立保留。

## 先判断教学角色

1. 从上下文确定每段服务的学习目标。对照当前笔记、课时嵌入和相邻源文，核对段落起止、变量、公式、图注及引用。来源顺序提供编排证据，段落标题提供查找线索。
2. 看内容在课时中何时需要出现。引导内容靠近被引出的范围，可能面向全节、某个知识点或某道例题。独立问题按其教学位置嵌入，解后反思跟随其依赖的讲解。必要的推导示范连同题设和图表保留在可读的位置，正文转入另一独立学习目标时再审查边界。
3. 先写出各段去向和新的阅读顺序，再动文件。检查新原子脱离课时能否独立阅读、课时能否按原顺序衔接，以及原解析、组织页和 Canvas 中哪些引用确实受影响。对照适用的原子契约处理条件、约定、小提示与练习入口。

先由大模型阅读全文及相邻讲解、例题的上下文，提出 keep、composition、merge、split 或 new 决策；可大幅重组切分和标题，但必须解释学习目标、例题的教学作用与衔接。边界或标题变化的 operation 记录 `review_method: llm` 和具体 reason，再复审阅读完整性。程序不得依据标题、字数、编号、正则或固定模板自动决定边界，也不能自动填写“模型已审核”。脚本验证来源、范围、摘要、路径、编号、原始覆盖和事务安全；结构通过不能替代语义判断。

例题及分析、解答是知识点讲解的一部分。Q/A 可独立存储以便复用，但在知识串联中必须回到 `## 知识讲解` 的阅读流程；仅独立练习进入 `## 本节练习`。不能为保持原子“纯粹”而把原文教学示范机械移出讲解。先修知识仅放 YAML 属性 `先修知识`（双链列表）。

从原文补齐上下文时保留准确范围与哈希，按教学逻辑排列片段。当前已校核内容优先复用；新增衔接文字明确其来源。PDF 校核修订须绑定唯一旧文本、其摘要、原因、PDF 摘要和页码。保留原校核记录、手工批注和多来源信息，冲突阻断覆盖。知识专项脚本以知识页和必要引用为工作对象。用户明确要求同步修复混入题目、解析或问题的段落时，单独核对目标原子、段落证据与课时位置，保留已有身份、其余正文和原始归档。按现有入口处理可执行的变更，其余逐项做局部编辑并同步登记。

## 命名与身份

新来源采用[独立原子契约v2](atom-contract-v2.md)：知识文件只用内容名，KID与knowledge_number保留为属性，来源与原文表述写正文，source_spans等精确证据只存隐藏记录。已有旧数字文件名保留至独立审核迁移，下述数字命名记录属于旧契约兼容要求。

- 文件使用 `规范名称--000001.md`，十进制编号至少六位，YAML 写 `knowledge_number` 正整数和明确 `learning_objective`。
- `id` 中的 KID 保持语义身份。初次迁移在边界审核后按来源顺序分配；以后仅追加，改名和章节重排不重编号，停用号不复用。初迁尚未拿过号码的退休身份可记 `number: null`。
- 全局台账为 `.mathmap-linker/knowledge-number-ledger.json`，包含 `version`、`next_number` 和 `assignments[KID] = {number, status, redirect_to?}`。教材输出的每书台账与 Mathmap 全局台账独立。
- merge 指定存续 KID，退休身份记录重定向；split 保留原 KID 对应主学习目标，新增目标分配新身份并记录一对多 lineage。文件路径重定向不能代替拆分关系。

## 专项入口

```bash
python3 scripts/refine_knowledge.py prepare <vault> <source-id> --out baseline.json
python3 scripts/refine_knowledge.py plan <vault> baseline.json review.json --out plan.json
python3 scripts/refine_knowledge.py apply <vault> plan.json --backup <new-backup-directory>
```

prepare 冻结当前知识页、注册表、来源归档和编号台账。审核 JSON 使用 `kind: knowledge-refinement-review`，绑定 `baseline_sha256`；`operations` 恰好覆盖全部旧知识身份。每项记录 action、old_ids、reason、learning_objective 和输出 pages；merge 另指定 survivor_id。新身份采用稳定 `new:<semantic-key>`，新页有 template_id 与主目标的 source_order。

page 的有序 components 支持：current（现有讲解字符范围）、native（冻结源笔记正文字字符范围）、raw（冻结源 Markdown 的包含端点行范围及可选字符范围）。每段绑定 sha256。motivations 可明确选择相关问题 ID 或设为空，避免把整小节活动重复置于所有知识页首。v2的范围证据在隐藏记录中保留，不写来源属性；旧契约按原样重放。

plan 不修改目录或消耗编号。apply 重编核对计划、复验所有观察到的文件和来源哈希，先备份再原子写入；失败回滚。删除仅限基线中明确列出的旧知识文件。更新 Markdown、Wiki、引用式、HTML 及 Canvas 文件目标，保留其他正文、别名和布局。知识串联同步合并、拆分和新增入口，source_node_targets 保存展示投影成员。

规划与后续审计还会复验纯图片图注、计算标签、未闭合展示公式及TeX花括号；审核文件的 passed 不能替代这些内容门禁。包含行内数学的链接标签仍按完整链接更新目标，公式或代码里的字面链接保持原样。

来源记录的 knowledge_refinement 保存审核后的完整页面、来源组件、编号、原始审核摘要和身份映射。primary coverage、input_inventory、原始 review、归档和其他原子保持原样。相同来源与原始审核的普通重导验证并重放此快照，不能回到旧切分。审核、来源或目标改变时阻断普通重导，使用新专项审核处理。网页发布及历史 Wiki 版本不属于本流程。

## 验收

教材已经采用完整书页时，知识改名、合并或拆分须同步核对 `组织层/<体系名>.md` 的实际成员与隐藏 `book_organization` 结构，再运行[全书组织规划](book-organization.md)确认稳定；不得为了更新入口恢复知识串联中的纯导航文件。

逐篇独立阅读，核对名称与号码唯一、图片可解析、图和原文出处可追溯。同步检查课时嵌入、组织归属、相关属性和实际 Canvas 目标。非知识原子正文改动限于用户要求且有证据的修复。使用专项脚本时跨进程复验计划与重导，确认范围、备份和手工内容受到保护。

## 课时排版修复

调整先修属性、例题/后置问题顺序以及课时练习组织归集时，使用 `scripts/repair_lesson_presentation.py`（配合 `--organize-exercises` 可同步生成 `题型/按章节分类/<教材>/<章>/<知识点>练习.md` 并更新 `相关练习组织` 与 `## 本节练习` 嵌入），不重切知识或 Q/A：

```bash
python3 scripts/repair_lesson_presentation.py prepare <vault> --out baseline.json
python3 scripts/repair_lesson_presentation.py plan <vault> --baseline baseline.json --review review.json --organize-exercises --out plan.json
python3 scripts/repair_lesson_presentation.py apply <vault> --plan plan.json --backup <new-backup-directory>
```

prepare 冻结现有课时页、来源归档/角色/顺序、原子与解析，供大模型审核。review 使用 `kind: lesson-presentation-review`、`status: passed`、`review_method: llm` 和 `baseline_sha256`，`lessons[页面路径]` 逐页列出 `examples`、完整 `teaching_order`、`exercise_order` 与 `reason`。沿用已有页面的成员关系，不因同章同节而发明精确考点。代码只执行显式列表、转换先修属性并校验成员无丢失，不从题名或来源类别自行选择例题。已有手工文字若不能安全处理则阻断，原子与解析内容不写入。apply 备份、复验依赖后事务写入，登记课时页及来源审核记录，普通重导保留这次排版。

本方案参考 [Chroma 切分评估](https://www.trychroma.com/research/evaluating-chunking)、[Anthropic 上下文检索](https://www.anthropic.com/research/contextual-retrieval)与 [CMU 教学原则](https://www.cmu.edu/teaching/principles/)，将保留上下文和明确学习目标应用于数学讲解。检索实验并不证明教学笔记的统一最优粒度；最终以本库的来源与独立阅读审核验收。
