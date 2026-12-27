---
name: mathmap-linker
description: Import, repair, or link selected mathematics materials in MathMap. Use for source boundaries, atoms, lesson and exercise organization, provenance, or Canvas navigation.
---

# MathMap Linker

将数学内容整理成可复用的原子，并保留各来源的实际教学组织、阅读顺序和证据。先确定用户授权的来源、任务和写入范围，读取适用的金库规则，再选择下表对应流程。

## 按任务加载

| 任务 | 规则与现有入口 |
| --- | --- |
| 总结清单，含旧版知识点目录 | [逐卡对齐、缺口处置与验收](../../rules/linking-rules.md#总结清单卡片包)。先由总控组织 Stage 2.5 预检和用户批准，再以同一份 `--alignment-review` 导入独立 S 卡。 |
| 默认视觉卡片包导入（`book-cardification-v2`，首选） | `scripts/import_cardification.py`（读取 `_cardification/cardification-manifest.json`，严格 `preserve-chunks-verbatim/v1` 零篡改 + 零 Canvas，支持 `二次理解/`、`知识图谱/` 与开放自定义分类，原书总书页入 `组织层/`） |
| 历史课本切分包导入（`book-chunks-v2`，兼容） | [课本切分包零篡改导入](references/book-chunks-import.md)，`scripts/import_book_chunks.py`（严格遵守 `preserve-chunks-verbatim/v1`；记录上游单源 `canvas/` 交由迁移步骤） |
| 单源 Canvas 迁移与全库 `miaomathmap.canvas` 融合 | [mathmap-canvas-fusion](../mathmap-canvas-fusion/SKILL.md) / [Canvas 迁移与融合流程](references/canvas-layer.md)，`scripts/migrate_source_canvases.py` 与 `scripts/fuse_master_canvas.py`（仅负责迁移单源画布 + 融合全部知识串联知识点入 `Mathmap/canvas/miaomathmap.canvas`，不自行新建单源 L1–L4 画布） |
| 历史旧版教材导入与重导 | [已审核教材导入](references/reviewed-book-import.md)，`scripts/import_book_graph.py` |
| 习题树、题型投影与知识挂载 | [习题树导入](references/exercise-tree-import.md)，`scripts/prepare_exercise_tree.py`（支持 `--handoff handoff-report.json`） |
| 核对或修复知识切分、标题、课时呈现 | [知识修复与课时排版](references/knowledge-refinement.md)，按需使用 `scripts/refine_knowledge.py` 或 `scripts/repair_lesson_presentation.py` |
| 原子名称、来源、Q/A、约定、小提示和概念定义 | [独立原子契约](references/atom-contract-v2.md)，按需使用 `scripts/update_atom_titles.py`、`scripts/plan_atom_contract_migration.py` 或 `scripts/concept_extraction.py` |
| 定稿正文的直接提取与每篇唯一重点 | [知识点收尾与重点](references/atom-contract-v2.md#知识点收尾与重点)，`scripts/finalize_knowledge.py` |
| 目录与源习题页 | [布局规范](references/six-folder-layout.md)、[来源组织](references/source-organization.md)，`scripts/repair_source_organization.py` |
| 合并全书导航，保留实质课时 | [全书组织](references/book-organization.md)，`scripts/generate_organization_layer.py` 或 `scripts/consolidate_book_organization.py` |
| 问题归类或图片资源 | [问题归类](references/problem-organization.md) 或 [图片与附件](references/atom-media.md) |
| 旧版导入或 QID/Tier 布局 | [旧版多来源整合](references/multi-source.md) 或 [旧版操作](references/operations.md)，以已发布契约为准 |

跨来源 Wiki 编纂或发布任务使用 `mathmap-wiki`。正式导入成功后可按请求通过 `--change-set-out` 交接。

## 判断和执行

1. **先看任务和当前资料。** 正式导入冻结选定来源并覆盖全部相关文件，默认沿用已有原子边界。局部修复只读取目标内容及证明角色、身份和链接所需的上下文。审核切分、改名和重分类时，记录原文范围与哈希、学习目标、教学角色和理由；上游切分疑点在普通导入中记录到 `source_atom_issues`。
2. **按内容判断，按来源归位。** 核对数学对象、条件、推导与例题作用，再决定原子、课时、练习及导航各自的去向。教材顺序用于组织，有直接证据的关系另行记录。只投影实际存在的组织；缺失时按当前契约记录。
3. **用现有工具执行已审核的决定。** 脚本负责预览、校验、确定性迁移和复验。遇到工具未覆盖的编辑，按本次范围核对目标和引用后做可审计的局部修改；需要改变共用工具或规则时，以跨来源反复出现的需求为依据。正式导入与已发布迁移按对应流程同步登记并检查重放。
4. **验收实际交付。** 先检查范围、依赖与手工编辑，批量写入按现有预检和备份方式执行。执行后核对原文覆盖、内容顺序、身份、图片、链接及锚点、Canvas 布局与 Git 状态。对于可重复的流程，再跑一次规划并核对变化。把待核对的内容定位到具体文件、来源和证据。
5. **最后收尾知识正文。** 对本次定稿的每篇知识点，阅读全文，记录直接提取的概念和公式及其原句，再生成唯一一条短重点。使用 `finalize_knowledge.py` 核对正文哈希、写入三个分类目录并重跑。只有标题或导航的旧页记为待补正文。涉及 Canvas 时以审核结果的实际路径核验重点链接。

[人教 A 选择性必修第一册第二章案例](references/case-rja-selective-1-ch2.md)记录了该章的切分和画布做法。仅在处理该章、延续同一工作或用户明确要求对照时加载。

跨教材、教辅或教师对同一知识点的不同讲法，走[跨来源知识讲解入库](references/source-explanations.md)。进入已登记 K 的新讲法保留独立页，按来源应用专属课时和解析关系；原分节契约用于历史重放。
