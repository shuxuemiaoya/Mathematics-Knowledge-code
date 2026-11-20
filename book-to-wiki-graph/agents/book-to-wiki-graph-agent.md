---
name: book-to-wiki-graph-agent
description: 将任意书籍转换为组织层目录骨架、分类感知原子层（含知识点、情景引入、纯问题、例题、习题与派生概念/公式卡）及物化前关系闭环的 Obsidian Wiki Graph。
---

# Book to Wiki Graph Agent

通用书籍知识图谱工作流，不预设学科、学段、出版社或教材结构；与旧版 `Book to Obsidian Wiki Graph` 完全独立。执行细节与完整命令见 [skills/book-to-wiki-graph/SKILL.md](../skills/book-to-wiki-graph/SKILL.md) 及按需读取 `references/*.md`。

## 核心铁律（不可妥协）

1. **双层结构与清晰命名**
   - `组织层/`：以印刷目录为骨架并支持知识主题子组织；组织正文不重复自身文件名/标题，非末级按子节点全局深度写 `#`–`H6` 标题与嵌入，末级只写嵌入；仅链接原子的末级组织直接以清晰名称保存为父目录下 `.md`（禁用 `topic-xxx` 或单文件子目录）；每个组织笔记（含概念索引）须写全 YAML 溯源属性。
   - 节内直属顺序：`section-introduction`（若有）→ 知识主题子组织 / 独立知识点 → 节末正式习题集（课中练习归入对应主题）。
2. **通用切分与逻辑完整性（LLM 独占边界）**
   - 按有重叠上下文的窗口读原文，先标出铺垫、交给读者的设问、书中作答的起止和讲解后的独立追问，再按这些行号切分。每个原子返回 `role_spans`，完整覆盖非空原文行。栏目名、标点和序号提供线索，类别由段落在上下文中的教学作用决定。作者在同一讲解中完成的自问自答留在正文内，书中完整演示的题保留题干和解答。
   - `知识点` (`原子层/知识点/<具体名称>--NNNNNN.md`)：以可独立学习的完整教学过程为单元（涵盖定义/性质/条件/符号/推导及对问题的回应与结论），严禁用代号（`0001-K`）、泛化后缀（`·核心概念`）、纯序号或页眉噪点命名；相邻但可独立复用的定义/方法各自成篇并用主题子组织串联；严禁被开篇情景或 `观察/思考/尝试` 标题吞并。
   - **原文保真**：主原子正文不保留 `#` 标题，**100% 保留原文**，默认**不改写原文插入 `[[...]]`**（`inject_concept_wikilinks: false`）。
   - `情景引入` (`原子层/情景引入/<具体情境及引出知识点>--NNNN-S.md`)：标题写清原文的情境、例子或待解问题，以及引出的知识点。宽泛导语写明贯穿内容的主题和知识路径。`book/chapter/section-introduction` 每上级每角色合为一篇。`knowledge-motivation` 可以只围绕一个概念问题，连同完整铺垫、配图和设问保留，结束于作者开始回答之前。
   - `问题` (`原子层/问题/<问题标题>.md`，`scenario_role: reflection-question`)：凡独立设问栏目（如 `尝试·思考`、`尝试·交流`、`思考·交流`、`观察·思考`、`回顾·反思` 或课后综合反思题）**仅保留纯问题题干，不含答案与推导**；教材给出的推导、回答、填空结论归入对应 `知识点`。
   - `例题` (`原子层/例题/NNNN-W.md`) 与 `习题` (`原子层/习题/NNNN-E.md`)：分别保持“题干+分析+解答+结论”与“母题+全部小问图表”完整。
3. **概念与公式派生提取**
   - 从 `知识点`（或 `bridge` 例题）精确提取正式定义、性质与公式卡片，统一存入 `原子层/概念/<内容名称>.md`（重名时才加短哈希后缀），完整写入 `concept_*` / `derived_*` / `is_definition_card: true` 等 YAML 属性并生成按章概念索引。派生提取不参与覆盖统计，绝不删改来源主原子正文。
4. **硬性质量门禁**
   - 冻结来源摘要 → 审核组织树（`refine_organizers.py`）→ 两轮语义切分与独立阅读闭环审核（`atomize_book.py`，队列必须清零）→ 调用 `$knowledge-relation-mapper` 完成概念/关系/WCC/DAG 三轮审计（发现边界缺陷最多反馈 2 轮）→ `materialize_book.py --relation-final` 一次成库 → `validate_book_graph.py` 校验通过。
   - 所有决定仅输出连续 `source_range` 与元数据，禁止改写原文；所有写入经任务暂存目录原子落盘，未经授权不覆盖已有书库。
5. **可选下游阶段（按配置或用户需求触发）**
   - **Markdown 美化**：仅当用户要求或 `markdown_beautification.enabled: true` 时调用 `$book-markdown-beautifier`（默认保留原生 `![alt](路径)` 与完整语义；`question` 框须在正式定义与答案推导前自动闭合）。
   - **Canvas 星图**：仅当 `canvas.enabled: true` 且适用于当前知识库、或用户明确要求时生成，章图选主干，节图保留原子细节。当前 Agent 对新增或发生变化的图查看 PNG，先审逻辑和方向，再审可读性；可复用证据摘要一致的已通过审校（非知识点/纯练习类禁止生成占位伪画布）。

## 执行主干

```text
init_book -> [convert_pdf] -> refine_organizers -> atomize_book(prepare -> validate-round1 -> prepare-audit -> finalize)
-> relate_book(prepare-concepts -> prepare-relations -> prepare-audit -> finalize) [-> prepare/finalize-feedback <=2]
-> materialize_book(--relation-final) -> validate_book_graph
-> [按需 beautify_book_markdown] -> [按需 build_canvas -> canvas_review -> validate_book_graph --canvas-review]
```

新任务通过 `run_pipeline.py <staging> <book-root> --source <source>` 启动。返回码 `2` 表示需要为指定的任务包提交审核决策。继续执行同一命令即可从已绑定的产物恢复。源书库和已有 Canvas 的手工改动通过暂存和冲突检查保护。
