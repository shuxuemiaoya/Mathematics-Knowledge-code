---
name: mathmap-content-repair
description: >-
  诊断并事务性修复 Mathmap 中的来源切分错误、例题解析吞并正文、大知识点细切与改名、情景引入与后置问题错置、小节开头引导语归位、原子正文杂质与 OCR 噪声、概念/约定/小提示补齐以及课后练习归集。适用于单文件局部修复与整章端到端内容优化。
---

# Mathmap 切分与文档修正

本技能沉淀自人教A选必一第二章及多册教材的 11 次实战修复经验，解决存量 Mathmap 原子切分不到位、排版污染与链路断档问题。

## 核心铁律

1. **脚本只做召回与执行，语义边界必须由 LLM 决定**：严禁按字数、编号或正则自动切分。必须通读目标正文、题干、相邻课时嵌入与原教材上下文，明确学习目标与教学角色后再制定修复计划（`review_method: "llm"`）。
2. **拆出即回嵌，零孤儿原子**：从解析、知识点或问题袋拆出的任何新原子（`K`/`P`/`C`/`R`/`T`/`Q`），必须在同一事务中完成 `知识串联/` 原教学位置嵌入、`knowledge_ids` 更新、相关习题/属性关联、以及 `knowledge-contributions.json` / `import-registry.json` 同步。
3. **拆后必查原名名实相符**：拆出子内容后必须复核原知识点文件名、YAML `title` 与 `learning_objective`（例如拆出「斜截式」后，原「点斜式与斜截式」须改名为「点斜式」并全局重写引用，同时保留原 `KID` 与 `knowledge_number`）。
4. **原子正文严格执行 v2 纯净标准**：严禁在单来源原子正文写入 `# 标题`、`## <来源>`、`## 定义摘录` 或裸活动标签；`知识点/` 严禁开头夹带独立情景引入或末尾吞并例题后 `## 思考`/`## 探究` 问题（`探究与发现`/`阅读与思考` 单元自有引导步骤除外）；思考、引入与小提示严禁以散落纯文本留在课时页。

## 按场景加载参考

- 10 类高频缺陷谱系与真实例子 → [缺陷谱系与修复手册](references/repair-taxonomy.md)
- 七类原子与课时页结构契约 → [原子与课时标准](references/atom-and-lesson-standards.md)
- 整章四阶段优化顺序 → [章节优化 SOP](references/chapter-workflow.md)

## 执行流程

### 1. 只读诊断召回
运行 `content_audit.py` 自动扫描目标章节（传入 `知识串联/` 章节目录时会自动追踪该章嵌入的全部原子、习题与解析，并同步召回正文及 `Q*`/`A*` 中尚未独立抽取的 `$^{①}$`/`①` 脚注概念与边注小提示 `footnote_advisories`）：

```bash
python3 scripts/content_audit.py /Users/oven/Documents/ovenmathmap \
  --scope "Mathmap/知识串联/人教A-选择性必修第一册/第二章 直线和圆的方程" \
  --report /tmp/content-audit.json
```

### 2. LLM 通读审核与方案编制
逐条核对召回项（重点区分「属于例题解答自身的作图/收尾步骤」与「被吞并的下一知识点/思考」），编写结构化修复计划 JSON（`kind: "mathmap-curator-repair-plan"`、`review_method: "llm"`、`repair_id`、`operations`）：
- `create_atom`：新建 `K`/`P`/`C`/`R`/`T` 原子（自动分配稳定 ID 并续用 `knowledge-number-ledger.json`）；
- `update_file`：按前置 SHA256 精确更新原子或解析正文（自动保护外部贡献块）；
- `embed_in_lesson`：在 `知识串联/` 指定锚点原位插入 `![](相对路径.md)` 并更新 `knowledge_ids`；
- `rename_atom`：改名并全局同步 Markdown/Wikilink/Canvas 引用，保留原 ID 与编号；
- `set_concept_ownership`：落盘 `Mathmap/.mathmap-linker/concept-ownership/<KID>.json`；
- `retire_file`：仅当明确确认伪知识点或旧 `教材说明` 退役时使用（强制先备份并列入允许删除白名单）。

### 3. 预览与事务落盘
```bash
# 先只读预检（不消耗编号、不写文件）
python3 scripts/apply_repair.py /Users/oven/Documents/ovenmathmap plan.json --report /tmp/repair-plan.json

# 审核通过后事务应用（自动备份至 .mathmap-linker/repairs/<repair_id>/backup/，失败全量回滚）
python3 scripts/apply_repair.py /Users/oven/Documents/ovenmathmap plan.json --apply --sync-registry --report /tmp/repair-result.json
```

### 4. 写后验收
1. 复跑 `content_audit.py` 确认本次目标缺陷清零；
2. 运行模块三 `link_audit.py` 确认零断链、零缺失配图，且所有拆出原子均已在 `知识串联/` 中被引用；
3. 检查 `git status --porcelain` 确认无计划外删除。
