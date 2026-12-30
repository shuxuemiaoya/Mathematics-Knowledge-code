# 物理教材切分与语义审核

本文为旧路径兼容说明。当前物理契约以共享插件的 [物理审核规范](../../subject-prompts/physics.md) 为准，包括无问号现象可归问题袋、`problem_role: phenomenon`、带源证据的 `motivates: P → K` 及 `subject_review` 协议。不得以本页的旧字段说明覆盖共享规范。

沿用结构、源文边界、例题尾界和概念召回审核。区分定义、物理定律、模型推导和近似。把实际操作、观察或测量、数据处理和结论分别核实。数学变形使用 `derives`，实验观测使用 `supports`。单次实验只支持所测条件及区间内的结论。

在语义审核中加入 `physics_review`。`formulas` 以公式局部 ID 为键，记录 `nature`（定义式、物理定律、模型推导式、近似式或单位换算）、`conditions` 和 `quantities`（符号的物理含义与单位）。同一表达式在不同适用范围内分开审核。

`cards` 记录可复用的模型与实验。每张卡包含 `local_id`（`LM_` 或 `LE_` 前缀）、`kind`（`model` 或 `experiment`）、`title`、`knowledge_local_id`、可在该知识点正文中逐字定位的 `excerpt`、教材印刷 `page` 和独立表述的 `body`。原有课时保留教材阅读顺序，派生卡引用一条主要来源知识点。

- 模型增加 `system`、`reference_frame`、`assumptions` 与 `limits`。
- 实验增加 `purpose`、`apparatus`、`measurement`、`processing`、`uncertainty`、`conclusion`、`data_origin`（`textbook`、`measured`、`simulated`、`blank`）和适用时的 `data_reference`。每张图记录 `graphs` 中的 `x`、`x_unit`、`y`、`y_unit` 和 `meaning`。空白记录表使用 `blank`，保留原来的空格。
- `relations` 中，`uses_model` 从知识点或题目指向模型，`supports` 从实验指向模型或知识点，`measures` 从实验指向物理量概念。每条边的 `evidence` 写明印刷 `page` 和 `rationale`。
