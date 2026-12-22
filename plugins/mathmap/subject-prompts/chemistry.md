# 化学学科审阅扩展（`chemistry` / `090`）

1. **化学概念与物质分类**：明确定义域、条件（常温常压/标准状况/溶液浓度/催化剂等）及适用范围。
2. **化学方程式与反应规律**：保留完整的反应物、生成物、条件（加热/高温/电解/催化剂）、配平系数、气体/沉淀符号与可逆符号；区分普通化学方程式、离子方程式、热化学方程式、电极反应式与可逆反应方程式。
3. **化学实验与探究活动**：实验步骤、装置要点、现象与结论均保留来源证据边界，不将提问伪造为教材直接结论；严格区分 `问题袋/` 与正式实验原子。
4. **`subject_review` 审核契约**：
   - `formulas`：以公式局部 ID 为键，记录 `nature`（`定义式`、`化学定律`、`化学方程式`、`离子方程式`、`热化学方程式`、`电极反应式`、`换算关系`、`化学常量`）、`conditions` 和 `quantities`。
   - `cards`：
     - `reaction`（局部编号 `LC_*`，输出目录 `化学反应/`）：须提供 `local_id`、`kind`、`title`、`knowledge_local_id`、`page`、`excerpt`（逐字摘自所属知识点）、`body`、`equation`、`equation_type`、`reactants`、`products`、`conditions`、`phenomenon`、`scope`。
     - `experiment`（局部编号 `LE_*`，输出目录 `实验/`）：须提供 `local_id`、`kind`、`title`、`knowledge_local_id`、`page`、`excerpt`（逐字摘自所属知识点）、`body`、`purpose`、`reagents_and_apparatus`、`procedure`、`phenomenon`、`conclusion`、`safety_and_conditions`、`data_origin`（`textbook` / `measured` / `simulated` / `blank`，非 `blank` 时须带 `data_reference`）。
   - 关系扩展：`involves_reaction`（`knowledge`/`question` → `reaction`）、`supports`（`experiment` → `reaction`/`knowledge`）、`explores`（`experiment` → `concept`）。
5. **双栏教辅协同**：如处理含知识点、辨析比较、易错提醒与典例/变式的同步教辅，采用 `question-type-graph-agent` + `book-llmwiki-chunks-agent` 协同模式并严守零 Canvas 红线。
