# 物理教材切分与语义审核

沿用结构、源文边界、例题尾界和概念召回审核。区分定义、物理定律、模型推导和近似。把实际操作、观察或测量、数据处理和结论分别核实。数学变形使用 `derives`，实验观测使用 `supports`。单次实验只支持所测条件及区间内的结论。

## 物理现象与问题袋

问题袋不要求每段都有问号或显式提问。教材中的物理现象、生活观察、实验现象，若承担引入研究对象或激发后续知识目标的作用，可以作为 `kind: problem`、`problem_role: phenomenon`，源范围只含真实情境、现象和原有设问；无设问时不补造问题。role_spans 可声明 context／observation，原栏目标签保持。经逐段审读，用带具体源范围及理由的 `motivates: P → K` 记录现象引出的一个或多个真实知识点。

例如带电后头发竖起、摩擦过的琥珀吸引轻小物体可作为现象导入；其后的电荷／电场概念、定律及解释仍归K。不能将包含独立定义、物理定律或完整机理推导的讲解整体塞进P，也不能因出现现象词就自动分类。P描述现象并承担引入，E记录可复用实验方法与证据，M记录模型假设与边界；三者不互相冒名。

在语义审核中加入 `subject_review`（旧包的 `physics_review` 仅供兼容读取）。`formulas` 以公式局部 ID 为键，记录 `nature`（定义式、物理定律、模型推导式、近似式、单位换算或物理常量）、`conditions` 和 `quantities`（符号的物理含义与单位）。同一表达式在不同适用范围内分开审核。元电荷、静电力常量的数值属于物理常量，不误记为单位换算。

`cards` 记录可复用的模型与实验。每张卡包含 `local_id`（`LM_` 或 `LE_` 前缀）、`kind`（`model` 或 `experiment`）、`title`、`knowledge_local_id`、可在该知识点正文中逐字定位的 `excerpt`、教材印刷 `page` 和独立表述的 `body`。原有课时保留教材阅读顺序，派生卡引用一条主要来源知识点。

- 模型增加 `system`、`reference_frame`、`assumptions` 与 `limits`。
- 实验增加 `purpose`、`apparatus`、`measurement`、`processing`、`uncertainty`、`conclusion`、`data_origin`（`textbook`、`measured`、`simulated`、`blank`）和适用时的 `data_reference`。每张图记录 `graphs` 中的 `x`、`x_unit`、`y`、`y_unit` 和 `meaning`。空白记录表使用 `blank`，保留原来的空格。
- `relations` 中，`uses_model` 从知识点或题目指向模型，`supports` 从实验指向模型或知识点，`measures` 从实验指向物理量概念。每条边的 `evidence` 写明印刷 `page` 和 `rationale`。
