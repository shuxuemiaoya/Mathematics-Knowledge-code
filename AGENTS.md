# Agent 流程图维护约定

[仓库流程总图与分图索引](docs/agent-flows/README.md) 是本仓库 agent 流程的维护入口。修改插件前先读对应分图、插件内的规则与相关实现。

- 每次修改 agent 的定义、实现、提示词、技能、契约、配置或测试，在同一变更中更新 `docs/agent-flows/<插件目录名>.md` 的 Mermaid 图。可按修改内容补准节点、判断、交接产物、失败出口或验收条件。只改文字、日期或注释无法通过同步检查。
- 一个变更涉及多个 agent 时，逐个更新受影响分图。交接或职责变动同时修改上下游分图与总图。插件新增、改名或删除时，一并维护分图、总图和索引。插件身份从 `plugins/<组>/<插件>/plugin.json` 识别。
- 组内共享审核、提示及配置变更至少更新该组总控分图，再按行为影响补改子图。`scripts/qq_quark_inbox/`、`scripts/quark_intake/` 的逻辑属于网盘分图。历史 `reports/`、收件原文与样例可独立归档。
- 从仓库根目录运行 `python3 scripts/maintenance/check_agent_flows.py --staged`，检查实际准备提交的版本。检查器核对归属、入口和 Mermaid 图块差异；评审时还要对照源码确认方向、触发条件和交付对象。
- 本地 Git 提交钩子位于 `.githooks/pre-commit`。新克隆可执行 `git config --local core.hooksPath .githooks` 启用，已有自定义钩子的仓库可在原 pre-commit 中调用同一检查命令。GitHub Actions 对 push 与 pull request 的版本差异执行同一检查。
