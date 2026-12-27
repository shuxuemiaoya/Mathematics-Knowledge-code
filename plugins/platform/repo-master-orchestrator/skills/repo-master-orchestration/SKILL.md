---
name: repo-master-orchestration
description: Top-level meta-orchestration for /Users/oven/Documents/Mathematics-Knowledge-code: routes user tasks across domain orchestrators, propagates local code/contract changes globally across affected plugins, creates and audits all Mermaid flowcharts, and runs post-task retrospectives to optimize all agents and workflows.
---

# Repo Master Orchestration（仓库级总控技能）

统筹管理 `/Users/oven/Documents/Mathematics-Knowledge-code` 内的全部插件、领域总控、跨插件契约与 Mermaid 流程图，形成 **接管调度 → 全局联动 → 流程图闭环 → 自动复盘优化** 的完整工程与生产闭环。

## 核心脚本入口

在仓库根目录 `/Users/oven/Documents/Mathematics-Knowledge-code`（或本插件目录）执行：

```bash
PLUGIN=plugins/platform/repo-master-orchestrator

# 1. 顶层任务路由：自动判定应调度的领域总控 / 专职 Agent 与串行链路
python3 $PLUGIN/scripts/dispatch_router.py --task "<用户任务描述>" [--source <路径>]

# 2. 局部改动 → 全局影响面分析：定位受影响的上下游插件、共享契约、流程图与必跑测试集
python3 $PLUGIN/scripts/impact_analyzer.py --repo /Users/oven/Documents/Mathematics-Knowledge-code --working-tree
python3 $PLUGIN/scripts/impact_analyzer.py --repo /Users/oven/Documents/Mathematics-Knowledge-code --files <file1> <file2>

# 3. 流程图全仓体检、新建脚手架与同步检查
python3 $PLUGIN/scripts/flow_governor.py audit --repo /Users/oven/Documents/Mathematics-Knowledge-code
python3 $PLUGIN/scripts/flow_governor.py scaffold --repo /Users/oven/Documents/Mathematics-Knowledge-code --plugin <plugin_dir_name>
python3 scripts/maintenance/check_agent_flows.py --staged

# 4. 任务后自动复盘与全仓 Agent/流程优化清单生成
python3 $PLUGIN/scripts/post_task_retro.py analyze \
  --repo /Users/oven/Documents/Mathematics-Knowledge-code \
  --task "<本次任务摘要>" \
  [--run-log <run_dir>] \
  --out <run_dir>/retro-report.json
```

## 执行协议

### 1. 接管并调度其他总控 Agent
- 用户明确暂缓执行并要求优化时，只用资料路径核对既有证据，测试使用临时样本。不得启动真实切分、入库预检、迁移或写库。
- 收到用户任务后，先运行 `dispatch_router.py` 确定主执行路由，再通过 `invoke_subagent` 派发对应领域总控（如 `mathmap-pipeline-orchestrator`、`materials-acquisition-orchestrator`）或专项 Agent（如 `exam-paper-organizer-agent`）。
- 若任务跨越多个领域（例如“网盘下载并整理后，直接切分入库 Mathmap”），按依赖顺序先执行上游总控、核验其交付清单与质量报告，再将验收通过的产物路径交给下游总控。
- 严禁绕过下级总控的既有审批点（如首章/全书审核、切分包审核、Gate 1–3、外盘 dry-run）。

### 2. 局部修改后的全局联动同步
- 每当任何插件脚本、契约（`contracts/*.json`）、共享模块（`plugins/mathmap/*.py`）或路由发生改动：
  1. 运行 `impact_analyzer.py` 产出直接受影响插件、上下游联动插件、跨插件符号引用位置、需更新流程图与必跑测试命令；
  2. 逐项联动更新受影响的上下游插件代码、文档（`agents/*.md`、`SKILL.md`）与测试，消除契约/字段/路由漂移；
  3. 跑通所有受影响插件的单元测试。

### 3. 流程图创建与同步门禁
- 运行 `flow_governor.py audit` 检查全仓库每个 `plugins/*/*/plugin.json` 是否都具备 `docs/agent-flows/<plugin>.md`、是否在 `docs/agent-flows/README.md` 有入口链接、Mermaid 语法是否完整、修改过的插件是否有可见 Mermaid 图变更。
- 缺失分图时先用 `flow_governor.py scaffold` 生成脚手架，再结合真实代码补全输入、分支、判断条件、产物与失败出口，并同步更新总图 `docs/agent-flows/README.md`。

### 4. 任务后自动复盘与持续优化
- 每次任务收尾时运行 `post_task_retro.py analyze`，输出结构化优化清单（区分 `tier-1-auto` 与 `tier-2-proposal`）：
  - **Tier 1**：流程图/文档同步、跨插件小幅对齐、回归测试补齐、明确非破坏性缺陷修复 → 自动执行并重跑测试与 `flow_governor.py` 验证；
  - **Tier 2**：核心契约变更、审批门禁调整、大规模重构 → 生成带影响面和验证计划的提案，请用户确认后再实施。
- 每次写操作结束必查 `git status --porcelain`，确保零意外删除、未污染并行工作区改动。
