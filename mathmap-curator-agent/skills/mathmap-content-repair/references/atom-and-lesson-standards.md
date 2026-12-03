# Mathmap 七类原子与课时串联标准（`source-independent/v2`）

## 1. 七类原子容器与 YAML 契约

| 容器目录 | ID 前缀 | `kind` | 必备 YAML 字段 | 正文标准 |
| :--- | :--- | :--- | :--- | :--- |
| `知识点/` | `K` | `knowledge` | `id`, `kind`, `title`, `knowledge_number`, `learning_objective`；按需含 `先修知识`, `约定与规定`, `小提示` | 独立可读纯数学讲解；单来源无 `#` / `## <来源>` / `## 定义摘录` / 裸活动标签；严禁开头夹带独立情景引入或末尾吞并例题后的思考/自检问句块（`探究与发现`/`阅读与思考` 单元自有引导步骤除外）；保留必要推导示范与配图 |
| `概念或公式/` | `C` | `concept_formula` | `id`, `kind`, `title`, `来源`（非空去重列表） | 独立自洽，写全成立条件与定义域，彻底展开残缺指代，通过 KaTeX 校验（行内禁用 `\tag{}`）；单来源纯净，多来源按 `## <来源名>` 分节共享 CID |
| `问题袋/` | `P` | `problem` | `id`, `kind`, `title`, `来源`, `引出知识点`（无明确引出写 `[]`） | 纯净问题正文及必要配图，无 `#` / `## <来源>` / 裸 `思考` 标签 |
| `约定与规定/` | `R` | `convention` | `id`, `kind`, `title`, `类别`, `来源`, `来源知识点` | 默认前提、补充规定、方向范围约定、符号作图规范；单来源纯净，多来源按 `## <来源名>` 分节；对应知识点保留正文并在 YAML `约定与规定` 与正文首次安全处建链 |
| `小提示/` | `T` | `tip` | `id`, `kind`, `title`, `类别`, `来源`, `来源知识点`；可选 `tags` | 教材边注/旁白、方法提示、易错提醒、分类讨论要点、思考点拨、**生活类比**（`类别: "生活类比"`, `tags: ["生活类比", "教材边注"]`）；独立自洽并通过 KaTeX 校验；在 `知识串联/` 原位 `![](...)` 嵌入，在 `知识点/` YAML `小提示` 建立关联 |
| `习题/` | `Q` | `question` | `id`, `kind`, `subject_code`, `chapter_classifications`, `question_type_classifications`, `answer_ids`, `knowledge_points`, `knowledge_point_scopes`, `相关知识点`, `来源`, `solution_status` | 纯净题干、题图与按序排列的 `![](解析/A....md)` 嵌入；无 `#` 标题或导航分节 |
| `习题/解析/` | `A` | `answer` | `id`, `kind`, `subject_code`, `question_id`, `来源` | 整体以来源名为标题的折叠 callout（`> [!faq]- <来源名>`），严禁吞并后续知识点、思考题或下一道例题 |

## 2. `知识串联/` 课时学习单元标准

路径：`Mathmap/知识串联/<来源体系>/<章>/<节>/<课时名>.md`

- **YAML 属性**：`id`, `node_type: "organizer"`, `view: "knowledge"`, `organizer_role: "lesson-unit"`, `system_id`, `source_id`, `source`, `source_file`, `source_organizer_key`, `parent_source_key`, `knowledge_id`, `knowledge_ids`（包含本课时全部已嵌入知识点 ID）, `title`, `learning_objective`, `所属组织`, `相关练习组织`, `相关练习组织（范围关联）`, `canvas`（指向完整覆盖本课时的最细详图）。
- **正文顺序**（严格按教材主干原序）：
  1. `# <课时标题>`
  2. `## 情境引入与思考`（仅放前置引入，以 `![](...)` 嵌入问题袋；小节首课须先嵌入 `情境引入-*`；无前置则省略）
  3. `## 知识讲解`（以 `![](...)` 按原序穿插嵌入 `知识点/`、`小提示/`、`概念或公式/`、`### 后置问题` 与 `### 例题`）
  4. `## 本节练习`（单一 `![](...)` 嵌入 `题型/按章节分类/<教材>/<章>/<知识点>练习.md`）
  5. 完整保留文末外部贡献块 `<!-- BEGIN mathmap-knowledge-contribution:... --> ... <!-- END ... -->`。

## 3. 独立课后练习组织页标准

- 路径：`Mathmap/题型/按章节分类/<教材>/<章>/<知识点名称>练习.md`
- `organizer_role: "source-exercise-page"`，正文仅有序 `![](...)` 嵌入原子习题（无 `#` 标题），与课时页通过 `相关知识组织` ↔ `相关练习组织` 双向关联，**严禁生成 `.canvas`**。
