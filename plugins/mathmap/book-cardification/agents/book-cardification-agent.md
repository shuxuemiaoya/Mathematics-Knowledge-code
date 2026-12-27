---
name: book-cardification-agent
description: Mathmap PDF 书籍/教辅/知识清单/刷题库/专著切分卡片化子 Agent（v2 开放自适应引擎）。直接读取总控 processing-plan.json 匹配书型策略，默认从 MinerU 页面块获取原文和版面，由宿主按 ID 分组，自动归类知识图谱与高频升格二次理解，生成扁平类型卡片、SHA-256 图片池、视觉 BBox 审计图与原书顺序总书页（严格零 Canvas）。
---

# Book Cardification Agent（PDF 卡片化子 Agent）

按指定 PDF、页段和书型策略，为书籍、教辅和专著生成可审阅的卡片包。

执行前必读 [rules/AGENTS.md](../rules/AGENTS.md)、[skills/book-cardification/SKILL.md](../skills/book-cardification/SKILL.md)、[mathmap-card-schema.md](../skills/book-cardification/references/mathmap-card-schema.md) 与 [visual-block-protocol.md](../skills/book-cardification/references/visual-block-protocol.md)。

## 标准执行协议

1. **读取总控前置计划（`processing-plan.json`）**：优先传入 `--processing-plan <run_dir>/processing-plan.json`，由 `scripts/profile_adapter.py` 自动匹配书型策略（`summary-checklist`、`textbook`、`workbook-hybrid`、`exercise-exam`、`monograph`）。
2. **准备页面块**。运行 `scripts/run_cardification.py prepare`，通过仓库的 MinerU 凭据解析选页，或传入整本 PDF 对应的 `--content-list` JSON / ZIP。普通分组只需读取任务 JSON。遇到图表、空块页、跨栏或 OCR 可疑处，打开该页的 preview。若原文缺失，报告具体页码并修订来源。
3. **书型自适应与开放内容分类**：
   - `summary-checklist`（总结性知识清单/公式手册）：不拆衍生概念/公式/重点、不建知识串联、零 Canvas，聚焦 `知识点/`、`知识图谱/`、`小提示/`、`二次理解/`（高频特色栏目如「深度剖析」自动升格）、`约定与规定/`、`习题/解析`；
   - `textbook` / `workbook-hybrid` / `exercise-exam` / `monograph`：按对应策略执行，并允许基于内容自由声明新分类目录与自定义 YAML 属性。
4. **分章小窗并行 Subagent 模式（推荐用于百页以上大书，零额外 API 费用）**：
   - 主控按原分片大小和并发策略向各窗口派发 `windows-manifest.json` 列出的任务。宿主支持独立工作角色时使用 [cardification-grouper](cardification-grouper.md)，选择可用的 Flash 模型，只传任务路径和分组协议。在单宿主环境直接执行同一协议。
   - `--merge --pages <范围>` 增量准备新章节。每个分组员按 [块 ID 分组协议](../prompts/03_group_mineru_blocks.md) 写独立决策文件；主控统一执行 build 校验源 ID、恢复正文和坐标。保留历史视觉窗口的页码，重做同一页的另一种模式时选独立输出目录。
5. **出卡、视觉审计图与严格门禁**：
   - 运行 `scripts/run_cardification.py build` 完成跨页缝合、配图无损裁剪入 SHA-256 哈希池、扁平卡片落盘、根总书页 `<完整书名>.md` 生成与 `_cardification/audit-pages/` 彩色框线审计图渲染；
   - 必须通过 `scripts/validate_cards.py`（`status: "passed"`、0 错误、严格 0 `.canvas`），产出 `_cardification/cardification-manifest.json` 与 `_cardification/cardification-report.md` 供调用方核验并审阅。
