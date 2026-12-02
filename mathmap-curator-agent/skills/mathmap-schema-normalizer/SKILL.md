---
name: mathmap-schema-normalizer
description: >-
  审计并事务性规范化 Mathmap 的文件命名与静态元数据 YAML 属性：将解析重命名为「A+学科码+题号-2位解析号」、为六类原子（知识点、小提示、概念或公式、约定与规定、问题袋、canvas）统一「类型-名称」前缀（问题袋按来源活动栏目确定前缀）、保护题型与知识串联树状目录命名，并规范静态 YAML 属性键序与必填项（与 mathmap-link-optimizer 管理的反向引用属性严格隔离）。
---

# Mathmap 文件命名与元数据属性规范化

本技能是 `mathmap-curator-agent` 的**第四模块**，专职治理文件命名规范与静态固有 YAML 属性，与第三模块 `mathmap-link-optimizer` 严格解耦、互不重复优化：

| 技能 | 独占职责与受管属性（严禁越界） |
| :--- | :--- |
| **模块四 · `mathmap-schema-normalizer`（本技能）** | 1. 文件命名规范化（`Q`/`A` 编号 + 六类原子 `类型-名称` 前缀 + 全库引用/Canvas/台账同步）；<br>2. **静态固有属性**：`id`、`kind`、`title`、`subject_code`、`knowledge_number`、`learning_objective`、`类别`、`tags`、`来源`、`来源知识点`、`引出知识点`、`answer_ids`、`question_id`、`solution_status`、`knowledge_ids`、清理 v1 遗留精确追溯键（`source_id`/`source_files`/`source_node_keys` 等）及键序统一。 |
| **模块三 · `mathmap-link-optimizer`** | 1. 断链与锚点修复；<br>2. **派生反向引用属性**：`被引用`、`被题型引用`、`被画布引用`。本技能**绝不修改或删除**上述反向引用键（仅在文件改名时随全库引用重写同步更新路径，改名完成后再跑一次 `backlink_sync.py` 刷新）。 |

详细命名表、前缀判定规则、标准属性键序及边界见 [命名与属性规范参考](references/naming-and-schema-spec.md)。

## 执行流程

### 1. 只读审计与冲突排查
先运行只读审计，查看全库或指定目录的命名偏差、前缀分类预览、重名冲突、重复错名解析与静态属性缺漏：

```bash
python3 scripts/schema_audit.py /Users/oven/Documents/ovenmathmap \
  --report /tmp/schema-audit.json
```

重点复核审计报告中的三类人工/LLM 决策项：
1. **`概念或公式/` 前缀分类**：脚本依据标题与正文初步区分为 `概念-` 与 `公式-`，对定理/判定/性质/步骤等边界条目须由 LLM 复核并在 `--prefix-overrides <json>` 中确认最终前缀；
2. **`问题袋/` 来源前缀**：优先保留文件已有活动前缀或从正文 `> [!question] <栏目>` / 首行提取来源栏目名（如 `思考·交流-`、`尝试·思考-`、`观察·思考-`、`回顾·反思-`、`思考-`、`探究-`、`情境引入-`、`观察-`、`问题-`）；无明确来源栏目的由 LLM 审定；
3. **冲突与异常文件**：如重名目标、重复错名解析（如 `A07000000136.md`）、跨容器 `kind` 错配（如 `概念或公式/` 中残留 `kind: "knowledge"`）必须先显式决策，严禁静默覆盖或删除。

### 2. 干跑预检与分阶段事务执行
支持按颗粒度分批执行（`--only-properties`、`--only-answers`、`--only-atoms` 或 `--all`），默认只读 `--dry-run`：

```bash
# 只读预检（输出完整 rename-map、受影响引用数与属性改动摘要，不写磁盘、不消耗编号）
python3 scripts/schema_normalizer.py /Users/oven/Documents/ovenmathmap \
  --all --dry-run --report /tmp/schema-plan.json

# 经审核确认后带备份事务应用（支持 --prefix-overrides 传入 LLM 复核表）
python3 scripts/schema_normalizer.py /Users/oven/Documents/ovenmathmap \
  --all --prefix-overrides /tmp/prefix-overrides.json \
  --apply --backup /Users/oven/Documents/ovenmathmap/Mathmap/.mathmap-linker/repairs/schema-norm-YYYYMMDD/backup \
  --sync-registry --report /tmp/schema-result.json
```

### 3. 联动验收门禁
改名与静态属性规范化完成后，必须依次执行：
1. 复跑 `scripts/schema_audit.py` 确认目标范围内零违规、重跑 `schema_normalizer.py --dry-run` 零变更；
2. 运行模块三 `scripts/link_audit.py` 确认零新增断链；
3. 运行模块三 `scripts/backlink_sync.py --apply --backup ... --sync-registry` 刷新所有新文件名的 `被引用`/`被题型引用`/`被画布引用` 并验证重跑零变更；
4. 检查 `git status --porcelain`，确认除本次有计划改名的旧路径外无任何意外删除。
