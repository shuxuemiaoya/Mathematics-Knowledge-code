---
name: mathmap-link-optimizer
description: >-
  审计并修复 Mathmap 全库或指定范围的断链、失效标题锚点、缺失图片附件与改名残留引用，并按分层精简契约为知识点、概念或公式、知识串联、问题袋、约定与规定、小提示、公式总结与题型等笔记幂等同步 YAML 双向反向引用属性（被引用、被题型引用、被画布引用），实现真正的双向链接。
---

# Mathmap 链接与双向引用治理

本技能解决两类链接治理问题：
1. **断链与改名残留治理**：精准识别真正的 Markdown 断链、失效 Wikilink、失效 `#heading` 锚点与缺失图片（严格跳过数学公式与代码块，杜绝 `$[a,b](k\in\mathbf{Z})$` 类误报），并结合迁移台账生成修复候选。
2. **YAML 双向反向引用同步**：为被引用节点自动维护受管反向引用属性，让每个知识点、概念/公式、问题袋、小提示、约定与知识串联一眼看清「自己被谁引用」，实现真正可查询、可导航、防环自愈的双向链接。

详细属性契约与排序规则见 [双向链接属性规范](references/bidirectional-link-spec.md)。

> **与模块四（`mathmap-schema-normalizer`）职责边界**：本技能**仅**管理断链修复与派生反向引用属性（`被引用`、`被题型引用`、`被画布引用`），**不负责**文件重命名、原子前缀统一、静态 YAML 必填键补齐、v1 遗留键清理或标准键序调整（上述任务归属 [mathmap-schema-normalizer](../mathmap-schema-normalizer/SKILL.md)）。当模块四执行批量文件改名后，应接续运行一次本技能 `backlink_sync.py` 刷新反向引用路径。

## 执行流程

### 1. 断链与改名残留只读巡检
先排查断链、失效锚点与改名残留（避免把断链带入反向索引）：

```bash
python3 scripts/link_audit.py /Users/oven/Documents/ovenmathmap \
  --report /tmp/link-audit.json
```

也可传入 `--scope "<目录或文件路径>"` 限定范围。对报告中给出的修复建议：
- 唯一确定的旧改名目标经核对后整理为映射 JSON；
- 指向已拆分旧知识点的链接（如旧 `直线的倾斜角与斜率.md`）必须由大模型通读上下文决定精确指向哪个拆分后的新知识点，**严禁机械瞎猜**；
- 核对完毕后可用 `--apply-mapping <mapping.json> --apply --backup <dir> --sync-registry` 事务修复。

### 2. 双向反向引用属性同步（默认只读 `--dry-run`，仅收录直接引用）
全库只读扫描正向**直接引用**图（含 `.md` 正文嵌入/直接行内引用/直接结构 YAML 及 `.canvas` 节点；默认严格跳过受管反向字段本身、`## 相关原子`、`关联知识：`、`范围关联`、`## 后续知识`、`## 定义与公式索引`、外部贡献块及未在正文显式链接的隐式 `concept-ownership` JSON），按分层精简模式预览变更（当 `题型/` 参照 `Mathmap/知识点清单.md` 中的 `知识串联/` 目录链接 `相关知识组织` 到 `知识串联/` 时，本步骤会自动在对应 `知识串联/` 页面幂等同步 `被题型引用`）：

```bash
# 全库只读预检
python3 scripts/backlink_sync.py /Users/oven/Documents/ovenmathmap \
  --dry-run --report /tmp/backlink-plan.json

# 或仅同步指定范围（仍基于全库建图，确保外部引用不漏算）
python3 scripts/backlink_sync.py /Users/oven/Documents/ovenmathmap \
  --scope "Mathmap/概念或公式" --dry-run --report /tmp/concept-backlinks.json
```

审阅报告确认受影响文件数、示例 diff 与高频节点扇入无异常后，经用户授权执行写入：

```bash
python3 scripts/backlink_sync.py /Users/oven/Documents/ovenmathmap \
  --apply --backup /Users/oven/Documents/ovenmathmap/Mathmap/.mathmap-linker/repairs/backlinks-YYYYMMDD/backup \
  --sync-registry --report /tmp/backlink-result.json
```

### 3. 验收门禁
1. 立即再跑一次 `--dry-run`，验证 `files_to_update == 0`（严格幂等）；
2. 验证未触碰任何 `<!-- BEGIN mathmap-knowledge-contribution:... -->` 贡献块及正文内容；
3. 验证 `git status --porcelain` 无任何意外删除。
