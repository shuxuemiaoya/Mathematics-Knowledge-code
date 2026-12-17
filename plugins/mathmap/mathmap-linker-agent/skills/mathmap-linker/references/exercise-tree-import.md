# 习题型资料：题型进入知识，原子题保持有序

适用于已有目录入口、Q题目和独立解析文件，同时仍含混合正文的专题资料。使用正式 `import_book_graph.py`，审核中的 `source_format: exercise-tree` 启用适配；不修改来源、不向来源补写 `book-graph.json`。原生 `book-graph` 默认行为保持兼容。

## 准备、审核与应用

```bash
# 入 Mathmap 库前必须先完成题型组织层清单 ↔ Mathmap/知识点清单.md 预匹配并经用户审核批准：
# type-knowledge-mapping.json (user_approved: true)
python3.11 -B scripts/prepare_exercise_tree.py <vault> <source> \
  --source-id <stable-id> --label <source-label> --system <system-name> \
  --handoff <handoff-report.json> --mapping-review <type-knowledge-mapping.json> --out pending.json
python3.11 -B scripts/import_book_graph.py <vault> <source> reviewed.json --plan-out plan.json
python3.11 -B scripts/import_book_graph.py <vault> <source> reviewed.json --apply --plan-out result.json
python3.11 -B scripts/audit_book_import.py <vault> <stable-id> --source <source> --report audit.json
```

准备器只生成 `pending` 草稿，不执行语义审批。它要求每个组织目录有唯一入口，优先读取明确嵌入顺序，并列出未嵌入子项；存在后者须对照原文审核排序。Q/A文件名用于召回分类候选，不证明题干与解析已正确分离。章、节、题型页中的残留例题、内联解析、跨页续文和独立讲解都必须逐段审核。

## 审核接口

- `source_structure`：`status/reason/graph.nodes`。真实文件使用 atom 节点；组织入口另有 organizer 节点，可引用同一文件，拥有独立key、有序children、`role`及绑定来源文件哈希的`order_evidence`。原始字节与生成结构分开归档。
- `nodes[].pieces`：沿用正文连续区间审核。新增 `kind: navigation` 只接受标题、注释、空白和笔记嵌入；有实质正文就拒绝跳过。每份真实Markdown仍须完整覆盖。目录页和正文页不能二选一导致丢失正文。
- `knowledge_bindings[group]`：审核本次讲解与已有知识的相同身份；提供`id/destination/sha256/reason/evidence`。保留原ID、号码和路径，追加完整来源表述。不同对象、条件或目标不合并。
- `external_knowledge[group]`：同样的绑定字段，只引用既有知识作为关系端点，不假造本书提供的知识正文。
- `question_type_review[organizer]`：逐项覆盖`review_candidate`，记录`type/navigation/knowledge`、理由与正文范围证据。最小独立解题目标作为题型；章、节可只汇总导航。
- `question_type_links[]`：每个确认题型恰好一项`organizer/primary/related/content_groups/reason/evidence`。主要知识唯一、关联知识有依据；讲解投影只能引用实际knowledge/guide来源组。与逐题考点清单分别保存，不自动向题目继承。
- 新题目在分配 Q 前按完整题干和图像字节计算严格指纹；只忽略题号、空白与展示标点。已有同指纹题目时，默认阻断新增 Q。审核复用时填写 `question_bindings[question_group]`：`id`、`destination`、当前页 `sha256`、`reason` 和来源 `evidence`。导入器核对题干与图片，把新的独立 A 解析、知识链接、分类和来源并入共享 Q；原解析仍单独保存。不能仅因题名、相似分数或同章而复用。
- `derived_knowledge[].context_role: context`：用准确原文区间补齐局部符号、图、题设与推导背景。主覆盖不变，展示标明“上下文补充（来源原文）”。

范围证据使用去YAML并strip后的`file/start/end/sha256`。新增方法必须通过审核的知识关系接入已有网络；同章归属和题型挂载本身不证明知识关联或先修关系。没有原文讲解时可以挂到真实的基础知识，不生成空知识点。

## 阅读组织

知识点 → 按数学主题、题型分组 → 默认折叠的`[!example]-`题型嵌入 → 原书有序例题 → 独立解析。只有主要归属处嵌入；关联归属采用普通链接。题型返回知识用普通链接，禁止递归嵌入环。引入或挂载新题型时，先查金库 `Mathmap/知识点清单.md`（**四维五表结构：表 2 正课课时、表 3 建模/拓展/小结、表 4 挂载状态与缺口、表 5 覆盖 KID 反查；不按章节拆表、不列原子层**），据此将 `题型/` 通过 `相关知识组织` 等关联链接进匹配的 `[[Mathmap/知识串联/...]]` 中，再由 `mathmap-curator-agent` 双向同步 `被题型引用`。题型讲解是知识原文范围的展示投影，不复制知识身份。

题型公开路径按数学内容命名，例如`题型/按题型分类/圆锥曲线/`；书名、教师、版本、年份、上下册仅作来源元数据及原书顺序证据。`题型/`直属目录只能是`按章节分类/`和`按题型分类/`。题型、刷题库与习题来源属于习题/题型体系，禁止在`知识串联/`生成任何目录或文件。组织视图严格限制在`题型/按题型分类/`与`组织层/<体系名>.md`，来源说明和整理概览置于`题型/按题型分类/<数学主题>/来源说明/<体系名>/`。`question_type_projection`可审核主题名、折叠`volume`节点与去除原书“第XX章”显示前缀；身份键、题序与归档不变。题型书的原书章节不是教材章节：`exercise_organization.chapter`设为`not-in-source`，逐题章节列表为`[]`，不在`按章节分类`新建章节。若要提供章节检索入口，须逐题审核并链接已有教材章节目录。`组织层`每本书保留来源入口和原书册章顺序；Canvas 仅包含知识点层级，习题树来源（`exercise-tree`）、纯练习和没有知识的来源均不生成画布。

`question_type_projection.collapse_single_file_leaves: true`将没有子分类、仅含一个 Markdown 页的叶子目录折叠为上级目录内的该文件，文件名无需与目录名相同。例如`…/一_两点对合式/一_两点对合式.md`变为`…/一_两点对合式.md`，`…/刷易错/刷易错_b5.md`变为`…/刷易错_b5.md`。有子分类或多个同级页的目录继续保留；来源节点键、题型审核与原书顺序不变。迁移旧路径前检查目标碰撞、已登记哈希和单一来源所有权。

已发布来源改动公开分类路径或撤回误建章节时，审核`classification_migration`并在只读计划中逐页列出旧新路径。只有当前哈希与注册表一致、且仅由该来源拥有的旧视图可迁移；目标、共享知识、索引和手工内容冲突必须先解决。迁移后检查旧路径撤回、导航更新、全部双向链接、题目分类和零变更重导。

## 共享知识保护与验收

`.mathmap-linker/knowledge-contributions.json`分别保存原审核正文、各来源新增贡献及其哈希。导入注册表仍验证完整呈现字节；旧知识专项审核验证原正文，同时验证受管贡献没有手改。任何一层变化都不会通过简单剥离区块绕过检查。

普通重导重放贡献。涉及共享知识的改名、拆分和正文修订必须迁移全部贡献，现有知识修订入口会阻止未经迁移的覆盖。新增写入前冻结依赖、备份；写入失败回滚，注册表最后提交。不要修改旧审核哈希来掩盖变化。

验收包含：候选逐项判定、题型主要归属100%、新知识接入已有网络、来源完整覆盖、题序与Q/A双链、图片、无嵌入环、受影响旧资料审计以及跨进程零变更重导。基线已有手改冲突单独记录并保留，导入后不能新增旧资料错误；不能声称冲突已修复或重导已通过。

正式导入还须生成单文件书目（习题树来源不生成 Canvas）。先在隔离副本演练，并核对正式规划输出与演练字节一致；保留原始资料与其他来源的手工内容。
