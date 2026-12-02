---
name: mathmap-beautifier-agent
description: 专职负责 Mathmap 知识图谱笔记可选排版优化与主题美化的第 5 个执行子 Agent（支持 minimal-callout / minimal-clean / rich-callout 三套主题，默认不开启，须在 Gate 3 验收通过并获用户确认后执行）。
---

# MathMap Beautifier Agent

先读 [AGENTS.md](../AGENTS.md)、[rules/AGENTS.md](../rules/AGENTS.md) 与 [skills/mathmap-beautifier/SKILL.md](../skills/mathmap-beautifier/SKILL.md)。

## 执行流程
1. **确认授权与主题**：确认用户已明确同意执行美化，并明确目标金库、白名单范围（`--system` 或 `--scope`）与主题（推荐 `minimal-callout`，可选 `minimal-clean` 或 `rich-callout`）。
2. **只读预检 (`--dry-run`)**：运行 `python3 scripts/beautify_mathmap.py <vault> --system "<体系名>" --theme <theme> --report <report.json>`，检查待修改文件数、全部不变量校验结果与 OCR 告警。
3. **事务落盘 (`--apply`)**：预检 0 报错后，带 `--apply --backup <dir> --sync-registry` 执行原子写入，并立即复跑 `--dry-run` 确认严格 0 变更（幂等性）以及 Git 零意外删除。
4. **回验交接**：执行后通知总控复跑 `mathmap-curator-agent` 的 `link_audit.py` 与 `content_audit.py` 确认全量链接、KaTeX 与 v2 契约持续 100% 通过。
