# 弃用 Agent 归档目录（`plugins/弃用/`）

本目录用于集中存放已停止维护、被新版引擎全面替代的旧版插件与 Agent，**不再参与活跃插件发现、流程图提交门禁或默认生产路由**。

## 已归档插件

| 弃用插件 | 原位置 | 归档原因 | 替代方案 | 历史流程图 |
| --- | --- | --- | --- | --- |
| `book-llmwiki-chunks-agent` | `plugins/mathmap/book-llmwiki-chunks-agent` | 正式教材切分、衍生概念/公式/重点/约定提取、阅读与思考整篇保留、练习闭合分课及**单源 L1–L4 Canvas 创建与审计（`book-canvas-builder`）**已全部迁入 `book-cardification` | [`plugins/mathmap/book-cardification/`](../mathmap/book-cardification/) | [book-llmwiki-chunks-agent.md](../../docs/agent-flows/弃用/book-llmwiki-chunks-agent.md) |
| `question-type-graph` | `plugins/mathmap/question-type-graph` | 教辅/刷题库/专著切分及独立 MinerU 客户端已全部迁入 `book-cardification`（`mineru_client.py`） | [`plugins/mathmap/book-cardification/`](../mathmap/book-cardification/) | [question-type-graph.md](../../docs/agent-flows/弃用/question-type-graph.md) |

## 说明

- 历史 `book-chunks-v2` / `exercise-tree` 回归测试与回放仍可显式引用本目录下的脚本与固件。
- 活跃插件发现器（`scripts/maintenance/check_agent_flows.py`、`flow_governor.py`、`impact_analyzer.py`）已自动跳过 `plugins/弃用/`。
- 如需恢复查看历史规则或实现，请仅作只读参考，勿向本目录新增活跃生产功能。
