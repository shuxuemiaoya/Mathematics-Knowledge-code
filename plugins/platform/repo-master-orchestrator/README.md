# Repo Master Orchestrator（仓库级总控指挥官）

`repo-master-orchestrator` 是 `/Users/oven/Documents/Mathematics-Knowledge-code` 的顶层总控插件（Meta-Orchestrator），位于所有领域总控（`mathmap-pipeline-orchestrator`、`materials-acquisition-orchestrator`）及独立工作流 Agent 之上，负责四大核心职责：

1. **流程图全生命周期治理**：创建、更新并门禁核验 `docs/agent-flows/README.md` 与全部插件分图（`docs/agent-flows/<plugin>.md`）。
2. **局部修改 → 全局联动同步**：当仓库中任意局部脚本、契约、路由或规范变更后，自动分析跨插件上下游依赖与符号引用，联动修改全部受影响插件、共享模块、文档、测试与流程图。
3. **顶层任务接管与跨总控调度**：作为用户任务的统一入口，将任务拆解并调度给 `materials-acquisition-orchestrator`、`mathmap-pipeline-orchestrator`、`exam-paper-organizer-agent` 等领域总控或专职 Agent，支持跨总控长链路编排。
4. **任务后自动复盘与持续优化**：每次任务结束后自动审视执行摩擦、契约漂移、流程图同步与测试健康度，自动落实 Tier-1 局部/同步优化，对涉及核心架构或人工门禁的 Tier-2 优化产出带回归验证的提案。

## 核心脚本

- `scripts/dispatch_router.py`：顶层任务路由与跨总控编排计划生成
- `scripts/impact_analyzer.py`：局部改动的全局影响面与跨插件联动清单分析
- `scripts/flow_governor.py`：全仓库 Mermaid 流程图体检、脚手架创建与同步检查
- `scripts/post_task_retro.py`：任务后自动复盘、跨 Agent 优化动作生成与验证追踪
