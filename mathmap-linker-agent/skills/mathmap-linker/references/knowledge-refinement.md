# 知识点完整性与内容命名

本流程用于用户明确要求的知识修复。普通教材导入直接复用来源原子文件边界，发现独立阅读、分类或切分问题时，在导入计划中记录 `source_atom_issues` 并交回上游复核。来源完整性审核本身不启动知识页重组。已审核的历史精修继续按来源快照重放，导入计划同时显示继承的边界差异。

知识点以独立学习目标组织。正文应说明必要的对象、条件、局部符号、解释或推导、结论和配图；普通前置知识可以声明或链接，当前推理的“该图”“上面结果”、局部变量和公式编号必须在本页有依据。字数只召回复审，完整短性质和方法可以独立保留。

先阅读全文上下文提出 keep、composition、merge、split 或 new 决策，再隐藏邻页与问题嵌入复审正文。脚本验证来源、范围、摘要、路径、编号、原始覆盖和事务安全；结构通过不能替代数学正确性和独立阅读审核。

从原文补齐上下文时保留准确范围与哈希，按教学逻辑排列片段。当前已校核内容优先复用；原文没有的解释不能伪装为源文。PDF 校核修订须绑定唯一旧文本、其摘要、原因、PDF 摘要和页码。保留原校核记录、手工批注和多来源信息，冲突阻断覆盖。题目、解析、问题和概念卡不重新切分、分类或改写；需要的内容以讲解投影进入知识页，原始主覆盖和归档字节不变。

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

逐篇独立阅读、名称与号码唯一、图片可解析且原图字节不变；核对所有新增图的来源和归属。源覆盖与其他原子身份不变，非知识原子只允许必要链接变更。跨进程验证序列化计划可应用及重复导入零变更，测试并发修改、越界写入、失败回滚和原有手工内容保护。

本方案参考 [Chroma 切分评估](https://www.trychroma.com/research/evaluating-chunking)、[Anthropic 上下文检索](https://www.anthropic.com/research/contextual-retrieval)与 [CMU 教学原则](https://www.cmu.edu/teaching/principles/)，将保留上下文和明确学习目标应用于数学讲解。检索实验并不证明教学笔记的统一最优粒度；最终以本库的来源与独立阅读审核验收。
