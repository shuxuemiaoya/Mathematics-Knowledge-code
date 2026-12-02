# 打回重做（Rework）与子 Agent 适配升级（Adaptation）协议

## 1. 缺陷归因分类

当任意门禁（Gate 1 / Gate 2 / Gate 3）失败时，总控必须先判断根因类型：

| 根因类别 | 典型表现 | 处理路径 |
| :--- | :--- | :--- |
| **A. 执行失误 (`execution-error`)** | LLM 漏审某道例题尾界（D1）、某知识点漏提重点（D9）、未跑 `backlink_sync` 或未运行 `--mode full-scope` | **Tier 1 全自动**：签发 `ReworkTicket`，打回对应子 Agent 仅重做失败范围 |
| **B. 单书版式配置缺口 (`per-book-config-gap`)** | 新教材/教辅使用特殊题号前缀、多栏印刷目录或新活动栏目名，通过修改单书 `chunks-profile.json` / `format-adapter.json` 即可解决 | **Tier 1 全自动**：更新该书专属配置并重新调度子 Agent 验证 |
| **C. 子 Agent 公共核心代码缺口 (`subagent-core-gap`)** | 现有子 Agent 脚本/校验器/解析器从机制上无法支持该类新文档（例如新型跨页表格题干、新型多模态图文排版、新型嵌套组织层级） | **Tier 2 分级自治**：生成最小补丁 + 回归测试 + 全量单测报告 → `adaptation_proposal.py` 建单 → **暂停并向用户请示确认** |

## 2. 有界打回机制

- 每次打回生成唯一 `rework-ticket-<seq>.json`，包含：`ticket_id`、`stage`、`target_agent`、`root_cause_type`、`failed_scope`、`failing_checks`、`acceptance_criteria`、`round`。
- 同一阶段最多自动打回 **3 轮**（`max_rework_rounds = 3`）；第 4 次失败自动置运行状态为 `escalated_to_user` 并输出完整诊断日志，杜绝无限循环。

## 3. Tier 2 审批生效闭环

1. 总控在目标子 Agent 仓库内编写最小化改动及针对该新文档的回归单测；
2. 运行目标子 Agent 全量单元测试，确认 0 回归失败；
3. 调用 `adaptation_proposal.py create --tier tier-2-core-code ...` 生成待审提案（`approval_status: "pending_user_confirmation"`）；
4. 向用户简明呈现：① 新文档不兼容根因；② 修改的子 Agent 与文件 diff 摘要；③ 全量测试通过证明；④ 确认是否生效；
5. 获得用户明确批准后，调用 `adaptation_proposal.py approve` 记录批准并从断点自动恢复流水线。
