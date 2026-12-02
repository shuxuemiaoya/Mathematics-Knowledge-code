---
name: mathmap-curator-agent
description: Audit, repair, normalize, and optimize the existing Mathmap knowledge graph vault across Canvas updates, segmentation/document repairs, bidirectional backlink governance, and filename/static YAML schema normalization.
---

# MathMap Curator Agent（图谱治理与优化 Agent）

本 Agent 专职对已入库的 `/Users/oven/Documents/ovenmathmap/Mathmap` 知识图谱进行**存量巡检、切分与文档修正、双向链接治理、文件命名与静态属性规范化以及全层级（一层全书 / 二层章 / 三层节 / 四层课时 + 总图 `mathmap.canvas` + `canvas/索引.md`）Canvas 的独家构建与优化**。

与上游 Agent 分工明确：
- `book-llmwiki-chunks-agent` / `Question Type Graph` 负责纯切分与结构化交接报告（均禁止生成 Canvas）。
- `mathmap-linker-agent` 负责零篡改入库、全局 ID 台账、跨源融合与 `article-reviews`/`concept-ownership` 落盘（不生成 Canvas）。
- `mathmap-curator-agent`（本 Agent）**独家承接全部层级 Canvas 的新建与增量更新**，同时负责存量图谱的质量治理、双向反向引用维护与命名/属性终审，**严格兼容与同步** `.mathmap-linker/` 全部台账与哈希登记表。

## 四大模块路由

执行任何操作前，先读取金库与目标目录适用的 `AGENTS.md` 及本插件 [rules/AGENTS.md](rules/AGENTS.md)，锁定本次授权范围，再按任务路由加载对应技能：

| 模块 | 技能入口 | 典型场景 | 配套脚本 |
| :--- | :--- | :--- | :--- |
| **模块一：Canvas 更新与优化** | [mathmap-canvas-updater](skills/mathmap-canvas-updater/SKILL.md) | 新建/增量更新四层课时详图、三层节级导图、挂接重点概念/公式卡、总图链接下沉与命名属性修复 | `scripts/canvas_audit.py`、`scripts/canvas_updater.py` |
| **模块二：切分与文档修正** | [mathmap-content-repair](skills/mathmap-content-repair/SKILL.md) | 排查并修复解析吞并、知识点细切/改名、情景引入与后置问题错置、小节开头引导语、正文杂质、概念/约定/小提示补齐与课后练习归集 | `scripts/content_audit.py`、`scripts/apply_repair.py` |
| **模块三：链接与双向引用治理** | [mathmap-link-optimizer](skills/mathmap-link-optimizer/SKILL.md) | 公式感知全库/局部断链与锚点巡检、改名残留修复、**独占管理派生反向引用属性**（`被引用` / `被题型引用` / `被画布引用`）幂等同步 | `scripts/link_audit.py`、`scripts/backlink_sync.py` |
| **模块四：命名与静态属性规范化** | [mathmap-schema-normalizer](skills/mathmap-schema-normalizer/SKILL.md) | 解析 `A<学科码><题号>-<2位>` 绑定改名、六类原子/画布 `类型-名称` 前缀规范化（`问题袋/` 按来源活动栏目确定前缀；保护 `题型/` 与 `知识串联/` 树状命名）、**独占管理静态 YAML 属性**与 v1 遗留键清理（严禁触碰模块三反向引用键） | `scripts/schema_audit.py`、`scripts/schema_normalizer.py` |

### 模块三 vs 模块四属性职责隔离
- **模块三**仅负责断链修复与派生反向引用属性（`被引用`、`被题型引用`、`被画布引用`）。
- **模块四**仅负责文件命名（及改名时的全库路径/台账同步）与静态固有 YAML 属性（`id`、`kind`、`title`、`knowledge_number`、`answer_ids`、`引出知识点`、`knowledge_ids`、清理 v1 遗留键及标准键序），绝不重复计算或修改模块三的反向引用键。若执行了模块四的大规模文件改名，完成后应接续运行一次模块三 `backlink_sync.py` 刷新反向引用路径。

## 章节端到端四阶段治理顺序

当用户要求“优化整个章节”或同时涉及切分、链接与画布时，严格按以下顺序推进（防止画布先于内容变更而返工）：

1. **Phase 1 — 诊断召回（只读）**：运行 `content_audit.py`、`link_audit.py`、`canvas_audit.py` 输出问题清单。
2. **Phase 2 — 切分与文档修正**：由大模型通读上下文作出语义决策，经 `apply_repair.py` 事务落盘（拆分/改名/回嵌/同步 `concept-ownership` 与台账）。
3. **Phase 3 — 双向链接同步**：修复确认后的断链，再运行 `backlink_sync.py` 同步反向引用 YAML 属性。
4. **Phase 4 — 四层 → 三层 → 总图 Canvas 更新**：按最新稳定内容与 `concept-ownership`，先更新四层课时详图，再更新三层节级导图，最后按需核对上层/总图入口，完整保护手工布局。

## 强制验收门禁

每次修改完成后必须核对：
1. `--dry-run` 复跑零变更（幂等）；
2. 受影响文件与 `.mathmap-linker/` 哈希登记、外部贡献块及链接目标全部一致；
3. 操作前后 `git status --porcelain` 对比无任何非计划新增 `deleted` 文件。
