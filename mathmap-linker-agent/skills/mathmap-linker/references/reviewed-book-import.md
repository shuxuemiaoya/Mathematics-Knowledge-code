# 已审核教材导入八目录

正式入口是 `scripts/import_book_graph.py`。它接收原生 `book-graph.json` 来源和已审核 JSON；不自动扫描整个 `高中/`，也不把旧版 `integrate_sources.py` 的输出冒充八目录结果。

以习题为主、没有`book-graph.json`的已拆题专题，使用[习题树审核与知识融合](exercise-tree-import.md)。其生成目录图保存在隐藏入库记录，不补写或改写来源；默认教材流程保持兼容。

新来源默认遵循[独立原子契约 v2](atom-contract-v2.md)，其中规定命名、来源正文、Q/A排版及双维分类；已发布来源按记录的契约重放，普通重导不得直接升级。

原生教材导入采用 `preserve-source-atoms/v1`。以来源的 `book-graph.json` 和各原子 Markdown 为正文边界依据，每个有实质正文的来源文件完整映射到一个独立 `group`，沿用 `node_key` 追溯。`pieces` 的通常范围直接取 `[0, len(body)]`。通过组织、嵌入和语义关系串联知识、情景与问题。原始总 Markdown 和 PDF 用于核对疑点及 OCR。仅在用户要求边界修复时执行局部重切或拼接。

一个来源例题含一道题及其解答时，可投影为一份 Q 与多份 A，全部解析仍绑定同一题干。这项存储转换保留完整母题及其子问。派生概念卡与完整正文完全重复的摘录可以映射同一身份；额外表述须保留独立来源原子，或进入明确的修复审核。

导入计划的 `source_atom_reuse` 列出跨文件合并、文件内拆分和追加源文投影。默认发现这些操作会阻止 apply。用户请求局部修复后，在 `boundary_changes` 按每个受影响文件绑定当前文件摘要、原因和正文证据。现有已发布来源继续按其原审核与精修快照重放，计划会显示 `inherited_source_atom_boundary_change`；调整已发布身份使用专项迁移。

## 执行

```bash
python3 scripts/import_book_graph.py <vault> <selected-book> <review.json> --output Mathmap --plan-out plan.json
python3 scripts/import_book_graph.py <vault> <selected-book> <review.json> --output Mathmap --apply --plan-out result.json
```

默认只读规划。用户明确要求导入选定教材后，完成审核、检查和必要修复即可 apply，无须重复询问；授权不扩展到其他教材。不要清空目标。修改目标前检查适用 AGENTS.md，记录 Git 基线；写后检查新增的范围外删除。

## 审核文件

以当前文件字节生成 `inventory_sha256`，每个原子另绑定原始文件 `sha256`。`status: passed` 只在完成语义与边界复核后设置。历史来源审核只供对应来源追溯，不能作为新来源的默认判定或必读输入。

- 顶层：`source_id`、`source_label`、`system_name`、`inventory_sha256`、`nodes`、`derived_knowledge`、`relations`、可选 `corrections`、`source_atom_issues`、`boundary_changes`。
- v2增加 `atom_contract: source-independent/v2`（新来源缺省即此版本）、`subject_code: "070"`，以及分别审核的 `exercise_organization.chapter` 与 `.question_type`。提供的维度必须有来源依据、组织列表及逐题归属或空列表；缺失维度用 `status: not-in-source` 和原因，不省略、不推断补齐。详情见v2契约。
- `nodes` 的键恰好覆盖图中的原子文件。每项必须有 `sha256` 与 `reason`，并且选择 `pieces`、`marker` 或 `alias_to`。
- `pieces`：按剥离 YAML、去除两端空白后的正文字符位置列出连续、不交叠、无遗漏的 `[start,end)`，注明稳定 `group`、`kind`、`title`。`kind` 是 question、answer、knowledge、problem 或 guide；answer 必须以 `question` 指向真实题目 group。`owner` 可覆盖经核实错误的上游组织归属。
- `pieces[].learning_objective` 可保存已复核的知识学习目标，编译器写入笔记属性；同一身份的目标须一致。需要在题目中保留解析部分的题图时，可在 `derived_knowledge` 使用同一题目 group 与 `kind: question` 投影精确图片区间，不改变主覆盖或解析原文。
- `link_resolutions` 可按“来源文件 → 原链接文本”记录重名链接的审核消歧，每项提供 `target`、目标文件 `sha256`、`reason` 与 `evidence`。省略 `.md` 的链接优先解析明确相对路径，仅在 basename 唯一时自动匹配；概念卡与组织页同名时必须明确审核。转换后的 Wiki 链接不再按来源 Markdown 二次解析。
- `organization_orders` 可按“组织 key → 视图 kind”记录有来源证据的投影顺序修订，提供完整 `groups` 顺序、`reason` 和 `evidence`。只能重排既有入口，不能新增、遗漏、重复或替换成员；适用于派生卡片未列在原组织页、但属性中保留原文范围的情况。
- 同一 `group` 表达已确认的同一身份。普通教材导入中，每个主原子文件使用独立 `group`。跨文件正文共用 `group` 属于边界变更，须记录所有受影响文件的 `boundary_changes`。已发布身份按专项迁移更新。
- `marker` 仅用于真正的空正文或“思考/探究/练习”标题，映射回组织层，不创建空题或空知识。
- `alias_to` 用于已核实的派生摘录重复，映射到完整原文对应身份。若摘录不是目标原文子串，仍保留其额外表述并记录来源。
- `derived_knowledge` 用于明确请求的原文投影，必须注明 file 和准确区间；知识、问题或概念投影需要 `boundary_changes`。普通导入优先使用来源已经生成的完整主原子和概念卡。
- `relations` 使用 prerequisite、motivates、continuation，绑定端点及 evidence。先修关系只连接知识且不能成环。章节范围关联明确标注为范围关联，不能冒充精确考点或先修依据。
- `corrections` 对照原 PDF 或其他可核实材料修复 OCR，绑定 file、start/end、旧正文 sha256、replacement、reason、evidence；不可跨切分边界。显示页记录校核理由，原始字节完整归档。不得按数学猜测批量替换数字、符号或补造答案。

### 上游问题记录与局部边界修复

遇到只有铺垫的知识原子、题干混入作者讲解、题图脱离题干、解答断在相邻文件等情况，先读取相关来源原子，填写 `source_atom_issues`。每项包含 `file`、当前完整文件的 `sha256`、`issue`、`reason`，可附原文片段和 `recommendation`。这些发现出现在计划及隐藏来源记录中，交给上游切分 Agent 处理。自动召回信号仅提示复核，不能据此重分类或修改边界。

用户已要求局部修复时，`boundary_changes` 使用以下结构，`start/end` 为去掉 YAML 并去除首尾空白后的正文字符区间。合并涉及的每个文件都要记录。原有总覆盖、手工内容和事务保护继续生效。

```json
{
  "boundary_changes": {
    "原子层/知识点/说明.md": {
      "sha256": "<current full file digest>",
      "reason": "<requested local repair and its source evidence>",
      "evidence": [
        {"start": 0, "end": 36, "sha256": "<exact body slice digest>"}
      ]
    }
  }
}
```

### 第四类审核字段

`pieces[].kind` 新增 `concept_formula`，沿用 `start/end/group/title` 与来源哈希绑定。相同 `group` 得到稳定 `C` 前缀 ID；原子放在 `概念或公式/`，图片放在本容器的哈希池。属性仅记录身份与内容自身信息，不写 `source`、`source_id`、`source_files` 或 `source_node_keys`。正文按来源名称分节保存不同定义或公式表述，不生成“引用本原子”“所属组织”等导航。精确出处、原文范围与关系保留在隐藏入库记录。旧 `knowledge/question/answer/problem/guide` 审核保持兼容。

`公式总结` 只导入来源实际提供的概念或公式总结。`formula_organization` 缺省或 `status: not-in-source` 时导入0份，不创建来源子目录。确有总结时，审核为 `status: passed`、`origin: source`，通过 `organizers` 逐一指定真实总结节点；`source_evidence` 对每个节点绑定 `file/start/end/sha256`，必须证明总结本身存在，不能只证明有概念原子。概念或公式原子的章节归属不构成总结。

真实公式表或总结块位于讲解文件中时，可用 `formula_organization.summary_spans[组织key]` 指定有序的 `file/start/end/sha256` 列表，每段须与 `source_evidence` 中的准确范围一致。此时仅投影这些总结原文，不展开原组织页的导航或整节讲解；无此字段时兼容原有总结页全文模式。组织与原文对应关系仍须语义审核，不因存在概念卡而推断总结。

撤回错误生成的总结时，以 `withdraw_formula_projections` 记录用户明确请求、当前注册表哈希及每个指定来源文件的哈希。只允许撤回该来源独占、未手改、且不再生成的总结文件；先预览，备份后撤回，同时清理组织页和书章导航。重复导入不得恢复这些章节镜像。

审核关系允许 `references` 连接完整讲解与概念公式，关系与证据保存在隐藏记录，概念或公式页不显示生成的返回导航；`prerequisite` 的两端允许 `knowledge` 或 `concept_formula`，仍禁止成环。已有身份更改或目录迁移需要单独审核。

## 常见来源缺陷与处理

1. 上游 `passed` 可能过期，空标题、混合内容仍须检查当前文件。
2. 一个练习文件可能含多个完整例题及知识定义；一个例题文件也可能只有对前例的评论。记录问题与证据，优先在上游修复。用户请求本地修复后，审核准确边界；“例8的证明……”需要结合正文判断。
3. 解析可能从前一文件继续到下一文件，甚至跨越未闭合公式。记录上游断裂。已请求的局部续接需绑定所有涉及文件，再解析合并后的 Markdown/公式保护区，并按各片段的原文件解析图片相对路径。
4. 章节导语、小结、项目实施说明放在知识串联的教材说明；有实质问题的情境/探究进入问题袋；完整知识讲解、性质与方法进入知识点。独立的单个概念、定义或公式经审核使用 `concept_formula`，平铺至概念或公式，正文按来源分节记录；仅当来源实际提供独立总结时导入公式总结。既有知识点不自动重分类。
5. 派生概念、原文知识和改名标题不应产生三个重复入口。使用同一身份与多个来源记录。纠正无意义标题，并保留原标题证据。
6. 来源没附答案的练习标记 `not-in-source`；不要创建空解析文件。来源里的探究留白保持留白。
7. 图片使用各原子容器的 `attachments/<hash前2位>/<完整hash>.<ext>`，保持原图字节。教材原图、源报告、旧 Canvas 等全部存入隐藏原始来源 ZIP，原 Canvas 不作为新有效画布发布。

## 验收与保护

确认所有来源 Markdown 都有主覆盖去向；核实来源组织顺序、思想/方法/模型归属、修正归属、跨层双向链接、所有本地资源目标、原子平铺、无空标题原子。验证 ZIP 中每个原始文件字节，核对当前来源未变。apply 前再次检查输入、注册表、目标哈希；保留手工修改、拒绝未知覆盖及尚未审核的跨来源共享页覆盖。备份已改文件，保存变更计划和结果。

重复规划必须零变更；再次执行相同任务不能增加重复文件。源移除、身份变更、既有来源修改或跨来源共享页合并需要单独迁移审核，当前入口不自动删除旧页或覆盖其他来源贡献。

测试：`python3 -B -m unittest discover -s tests -v`。重点验证原文覆盖缺口、跨文件公式/图片、校核绑定、来源变化、手工冲突、规划后竞态与幂等性。保留精确语义关系的审核证据，不宣称整个教材的所有公式均已人工校对。

已发布内容可单独审计：

```bash
python3 scripts/audit_book_import.py <vault> <source_id> --source <selected-book> --report audit.json
```

审计核实注册表文件哈希、全部本地链接、原始归档字节、Markdown 主覆盖区间、原子平铺、题目解析双链和附件来源。幂等性应跨 Python 进程验证；同名链接必须以稳定身份作排序次键，不能依赖集合迭代顺序。

正式来源入库还须按 [canvas-layer.md](canvas-layer.md) 导入知识图谱，分别放入 `canvas/一层/`、`二层/`、`三层/`、`四层/` 及更深层（层数不限）。使用已登记原子和审核关系投影，核实链接和重复规划零变更；不直接复制仍指向原来源旧路径的 Canvas，也不为习题体系（`exercise-tree`）、练习、作业或空占位生成画布。

问题归类的审核字段和内容要求见 [problem-organization.md](problem-organization.md)。教材问题顺序与思想分类分别组织；旧版章节镜像仅在哈希和单一来源归属匹配时备份迁移，手工冲突阻止写入。

来源没有问题归类时应导入0份并记录 not-in-source，这不是遗漏。不得因存在问题原子而强制创建思想分类、归属或编辑解读；用户另行明确要求编辑时才执行。

笔记排版：知识点、概念或公式在正文按来源分节标记来源，原文范围和追溯放隐藏记录；概念或公式不追加关系和组织导航。习题、解析及问题袋原子层正文保持绝对干净（无任何 `#` 标题、无 `## 相关知识点`、无 `## 所属组织`、无 `对应题目：`、无 `> 来源：...`），题干后仅紧跟各份独立 A 解析嵌入；习题的相关知识点（`相关知识点`）与来源（`来源`）、问题袋的引出知识点（`引出知识点`）与来源（`来源`）均统一放入 YAML 属性。已有“情境引入与思考”置于知识讲解前，返回链接保持普通链接，禁止互相嵌入成环。保留手工内容的合并须绑定当前文件、注册表和生成基线哈希。

嵌入引入问题之后，用“知识讲解”分节，避免讲解正文在 Markdown 层级上落入情境部分。在 `知识串联/` 的完整课时/学习单元笔记中，`## 知识讲解` 通过链接/嵌入（`![](...)`）引入原子层 `知识点/` 中的纯粹知识点；推导或讲解之后的追问/延伸思考拆入 `问题袋/`，并在 `## 后置问题` 标题下通过链接/嵌入（`![](...)`）引入。
