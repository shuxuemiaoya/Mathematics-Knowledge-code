# MathMap Beautifier Agent

专职负责 `Mathmap` 知识图谱笔记的**可选排版优化与主题美化**（从旧版 `book-to-wiki-graph/skills/book-markdown-beautifier` 独立升级而来），属于 Mathmap 五大执行子 Agent 中的第 5 个子 Agent。

## 定位与默认关闭策略
- **默认不开启（Opt-in）**：在总控 `mathmap-pipeline-orchestrator` 流水线中默认处于关闭状态；只有当切分、零篡改入库、双向链接与全层级 Canvas 全部通过 Gate 3 后，由总控主动询问用户是否开启美化及所选主题，获明确授权后方可执行。
- **职责边界**：仅优化原子笔记正文排版与可读性（三套主题 `minimal-callout` / `minimal-clean` / `rich-callout`、TeX 空格数字修复、`\tag{n}` 小问还原、挤行 `(1)(2)` 分段、选择题选项规整、真脚注转换、Obsidian 原生图片与图注间距），**绝不重切原子、绝不改写组织层/知识串联/题型页、绝不触碰 Canvas、绝不改写任何 YAML 属性或外部贡献块**。

## 关键入口
- 技能文档：[skills/mathmap-beautifier/SKILL.md](skills/mathmap-beautifier/SKILL.md)
- 安全规则：[rules/AGENTS.md](rules/AGENTS.md)
- 核心脚本：`scripts/beautify_mathmap.py`（默认 `--dry-run`，写入须 `--apply --backup <dir>`）
