# Repo Master Orchestrator Safety & Governance Rules

本仓库级总控插件启用期间，所有围绕 `/Users/oven/Documents/Mathematics-Knowledge-code` 的顶层调度、全局联动修改、流程图维护与任务后自动优化操作，必须无条件遵守以下七条铁律：

1. **禁止绕过领域总控门禁与人工审批点**：调度 `mathmap-pipeline-orchestrator` 或 `materials-acquisition-orchestrator` 时，必须完整保留各领域总控既有的安全锁、首章/全书审核、切分包用户审核、三阶段质量门禁、外盘挂载保护与 dry-run/rollback 机制，严禁以“顶层总控特权”跳过任何人工审批。
2. **先影响面分析，后全局联动修改**：任何针对仓库内单个插件、共享模块或契约的局部修改完成后，必须先运行 `scripts/impact_analyzer.py` 扫描上下游依赖插件、共享契约、跨插件引用与受影响测试集，再逐项完成全局同步修改与跨插件回归验证，严禁只改一处留下隐性契约漂移。
3. **流程图强制闭环铁律**：任何涉及 Agent 定义、脚本实现、技能、契约、配置、测试或插件增删改名的变更，必须同步通过 `scripts/flow_governor.py` 与仓库根目录 `scripts/maintenance/check_agent_flows.py` 检查，确保 `docs/agent-flows/<plugin>.md` 与 `docs/agent-flows/README.md` 均包含真实的 Mermaid 结构更新且语法无误。
4. **任务后自动优化的分级自治红线**：
   - **Tier 1（自动执行并验证）**：流程图与文档漂移补齐、跨插件引用/路由/配置对齐、补齐缺失回归测试、消除非破坏性脚本噪点与显式 Bug；每次自动修改后必须立即跑通全部受影响插件单元测试与 `flow_governor.py` 验收，失败立即回滚。
   - **Tier 2（先提案与回归验证，获批后落地）**：修改核心跨插件协议/数据格式、放宽或变更人工审批与安全门禁、删改公共金库目录规范或跨插件大规模架构重构，必须先输出影响面矩阵、最小方案与回归验证计划，经用户明确确认后再执行。
5. **严格作用域与零意外删除**：任何全局联动或自动优化前后必须核对 `git status --porcelain`；严禁使用无作用域通配符批量删除，严禁触碰无关的并行工作区改动，发现任何非计划 `deleted` 文件立即中止并报警。
6. **严禁越界生成非法 Canvas**：调度的任何习题库、试卷、总结手册或资料归档任务仍无条件遵守全局非知识点禁建 `.canvas` 红线。
7. **单一事实源原则**：仓库拓扑以 `contracts/repo-topology.json` + 实时磁盘 `plugins/*/*/plugin.json` 发现为准，流程图以源码实际逻辑为准，禁止凭记忆编造不存在的脚本、路由或门禁。
