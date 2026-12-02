# Mathmap 文件命名与静态元数据属性规范

## 一、文件命名规范总表

| 目录 | 命名规则 | 示例 | 说明 |
| :--- | :--- | :--- | :--- |
| `习题/` | `Q<3位学科码><9位流水号>.md` | `Q070000001120.md` | 数学默认学科码 `070`；YAML `id` 严格等于文件名主干 |
| `习题/解析/` | `A<3位学科码><9位题号>-<2位解析序号>.md` | `A070000001120-01.md`<br>`A070000001120-02.md` | 将所属习题的 `Q` 改为 `A`，后接连字符与 2 位解析号（`01`、`02`……按对应 `Q.answer_ids` 顺序递增）；同步更新解析 YAML `id`、题目 `answer_ids`、正文 `![](解析/A....md)` 嵌入与 `exercise-number-ledger.json` |
| `题型/` | **保持来源树状目录与既有命名** | `按章节分类/人教A-选择性必修第一册/.../习题2.1.md` | 严禁强加类型前缀 |
| `知识串联/` | **保持来源树状目录，课时用具体内容名** | `人教A-选择性必修第一册/第二章.../直线的点斜式与斜截式方程.md` | 严禁强加类型前缀 |
| `组织层/`、`公式总结/`、`问题归类/` | 保持既有体系命名 | `人教A-选择性必修第一册.md` | 保持不变 |
| `知识点/` | **`知识点-<名称>.md`** | `知识点-直线的点斜式方程.md` | 已有 `知识点-` 前缀不重复添加；YAML `title` 保留纯净 `<名称>` |
| `小提示/` | **`小提示-<名称>.md`** | `小提示-坡度与锐角直线斜率的生活类比.md` | 已有 `小提示-` 前缀不重复添加；YAML `title` 保留纯净 `<名称>` |
| `约定与规定/` | **`约定-<名称>.md`** | `约定-两条直线默认不重合.md` | 兼容既有 `约定-` 或 `约定与规定-` 前缀；新建统一采用 `约定-` |
| `概念或公式/` | **`概念-<名称>.md`** / **`公式-<名称>.md`**（及定稿 `重点-<名称>.md`） | `概念-直线的斜率.md`<br>`公式-过两点的直线斜率公式.md`<br>`重点/重点-一点和一个方向确定一条直线.md` | 按数学内容区分「概念」与「公式」；不强制迁移既有平铺目录以免扩大断链面，兼容 `概念/`、`公式/`、`重点/` 子目录；YAML `title` 保留纯净 `<名称>` |
| `问题袋/` | **`<来源活动前缀>-<名称>.md`** | `思考-截距是距离吗.md`<br>`探究-直线倾斜角与两点坐标的关系.md`<br>`情境引入-确定直线位置的几何要素.md`<br>`思考·交流-三角形内角和定理.md`<br>`尝试·思考-一次函数与不等式.md` | **前缀严格依据来源确定**：① 优先保留文件已有 `<来源活动前缀>-`；② 若文件已带 `<来源活动前缀>：` 或 `<来源活动前缀>:`（如北师大 `思考·交流：`、`尝试·思考：`、`回顾·反思：`、`观察·思考：`、`操作·思考：`、`综合与实践：` 等），仅将分隔符统一为 `-` 绝不重复叠加；③ 无文件名活动前缀时提取正文 `> [!question] <栏目>` 或首行栏目标签（如 `思考`、`探究`、`观察`、`问题`、`想一想`）；④ 无来源栏目名时按角色归为 `回顾与思考-`、`情境引入-` 或 `问题-` 并标为待 LLM 复核；严禁叠出 `问题-思考-` 等双前缀 |
| `canvas/` | **`canvas-<名称>.canvas`** | `canvas-直线的倾斜角与斜率.canvas` | 根总图 `Mathmap/mathmap.canvas` 保持原名；其余均统一 `canvas-` 前缀且不含章节编号/哈希 |

---

## 二、静态元数据属性规范（与模块三严格正交）

### 模块三 vs 模块四属性所有权边界

- **模块三（`mathmap-link-optimizer`）专属受管键**：`被引用`、`被题型引用`、`被画布引用`（以及历史兼容保留名 `反向链接`）。模块四在重写属性时**只原样保留在 YAML 末尾，绝不增删或改写其内容**。
- **模块四（`mathmap-schema-normalizer`）专属受管静态属性与标准键序**：

| 容器 | 必填标准键（按此标准顺序排列） | 可选合法键 | 需清理的 v1 遗留禁止键 |
| :--- | :--- | :--- | :--- |
| `知识点/` | `id`, `kind` (`"knowledge"`), `title`, `knowledge_number`, `learning_objective` | `先修知识`, `约定与规定`, `小提示`, `knowledge_refinement`, `verified_corrections` | `source_id`, `source`, `source_files`, `source_node_keys`, `所属组织`, `来源` |
| `概念或公式/`（`concept_formula`） | `id`, `kind` (`"concept_formula"`), `title`, `来源` | `小提示`, `verified_corrections`, `原文校核记录` | `source_id`, `source`, `source_files`, `source_node_keys`, `所属组织` |
| `概念或公式/重点/`（`focus`） | `id`, `kind` (`"focus"`), `title`, `knowledge_id`, `知识点` | — | `source_id`, `source`, `source_files`, `source_node_keys`, `所属组织` |
| `约定与规定/` | `id`, `kind` (`"convention"`), `title`, `类别`, `来源`, `来源知识点` | `tags` | `source_id`, `source`, `source_files`, `source_node_keys` |
| `小提示/` | `id`, `kind` (`"tip"`), `title`, `类别`, `来源`, `来源知识点` | `tags` | `source_id`, `source`, `source_files`, `source_node_keys` |
| `问题袋/` | `id`, `kind` (`"problem"`), `title`, `引出知识点`（缺失补 `[]`）, `来源` | `相关知识点`, `相关概念`, `公式`, `verified_corrections`, `原文校核记录` | `source_id`, `source`, `source_files`, `source_node_keys`, `所属组织`, `相关知识组织`, `canvas`（清理前须确保对应链接已保留在 `知识串联/` 或 `组织层/` 中） |
| `习题/` | `id`, `kind` (`"question"`), `subject_code`, `chapter_classifications`, `question_type_classifications`, `answer_ids`, `knowledge_points`, `knowledge_point_scopes`, `相关知识点`, `来源`, `solution_status` | `verified_corrections`, `原文校核记录` | — |
| `习题/解析/` | `id`, `kind` (`"answer"`), `subject_code`, `question_id`, `来源` | `verified_corrections`, `原文校核记录` | — |
| `知识串联/`（`lesson-unit`） | `id`, `node_type`, `view`, `organizer_role`, `system_id`, `source_id`, `source`, `source_file`, `source_organizer_key`, `parent_source_key`, `knowledge_id`, `knowledge_ids`（补齐与正文嵌入一致）, `title`, `learning_objective`, `所属组织`, `相关练习组织`, `相关练习组织（范围关联）`, `canvas` | `先修知识` | — |

### 关键保护原则

1. **只保留真实校核记录**：`verified_corrections`、`原文校核记录`、`knowledge_refinement` 属于已核验历史追溯元数据，任何属性清理绝不删除。
2. **`title` 与文件名解耦**：文件加了类型前缀（如 `知识点-直线的斜率.md`、`思考-截距是距离吗.md`），YAML `title` 保留干净标题（知识点/概念/约定/小提示去类型前缀；问题袋保留带活动提示或纯净标题，避免二次叠加）。
3. **重命名必须全局原子同步**：改名同时更新全部 Markdown 相对链接/嵌入、Wikilink（含带/不带 `.md` 与 `|alias`）、Canvas `file`/`text`/`mathmap_file`、`.mathmap-linker/concept-ownership/*.json`、`exercise-number-ledger.json`、`import-registry.json`、`canvas-registry.json`、`knowledge-contributions.json`，并保存 `rename-map.json` 留档。
