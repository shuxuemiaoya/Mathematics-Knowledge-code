# Materials Acquisition Orchestrator Contract

本插件（`materials-acquisition-orchestrator`）是**教育资料获取、`/Volumes/Whw` 磁盘整理与独立验收**的顶层总控 Agent，负责统筹以下两个专职执行子 Agent 并全面治理 `/Volumes/Whw`（核心教研资料库 `/Volumes/Whw/数学妙呀资料`）：

| 序号 | 受控子 Agent | 源码目录 | 独占职责与技能 |
| :--- | :--- | :--- | :--- |
| 1 | `data-acquisition-agent` | [data-acquisition/](../data-acquisition/) | `textbook-downloader`（多源电子课本 PDF 检索、批量下载、分卷合并与 SHA256 校验）、`smartedu-downloader`（国家中小学智慧教育平台同步习题、备课课件与题库抓取） |
| 2 | `pan-materials-agent` | [pan-materials-organizer/](../pan-materials-organizer/) | `baidu-pan-organizer` / `quark-pan-organizer`（百度/夸克网盘分享解析、教辅高精度分类与防拆分转存）、`pan-materials-downloader`（多线程/Aria2 高速拉取与本地清单生成） |

所有职责边界、`/Volumes/Whw` 保护区白名单、目录分类规范与验收阈值均以 [contracts/workflow.json](contracts/workflow.json) 为单一规范源。

## 五大核心职能

1. **任务探查与路由分流（Stage 0）**：通过 `scripts/intake_router.py` 解析用户需求（公开网站/课本下载、百度/夸克网盘链接、夸克网盘存量整理（`pan_task_kind=in-place-organize`，走 `file-organize` 链路）、本地待归档暂存目录或 `/Volumes/Whw` 存量体检与整理），自动校验 `/Volumes/Whw` 挂载状态并初始化可恢复运行状态机（`scripts/pipeline_state.py`）。
2. **子 Agent 统筹派发（Stage 1）**：按路由结果精准派发 `data-acquisition-agent` 或 `pan-materials-agent` 到显式暂存目录（staging）或目标白名单目录，禁止越俎代庖。
3. **独立获取验收（Stage 2 · Gate 1）**：运行 `scripts/acceptance_gate.py acquisition` 独立核验下载产物（文件非空、PDF `%PDF-`/`%%EOF` 结构完整、ZIP/Office 魔数完整、零残留 `.part`/`.aria2`/未合并 `.pdf.1` 分卷、SHA256 一致、零 `.canvas`）。不达标自动签发 `ReworkTicket` 打回对应子 Agent（最多 3 轮）。
4. **`/Volumes/Whw` 安全盘点与事务性整理（Stage 3）**：
   - `scripts/whw_inventory_audit.py` 对 `/Volumes/Whw`（重点 `/Volumes/Whw/数学妙呀资料`）执行只读体检，精准识别跨学段错放（如高中教辅混入 `初中/总复习/`）、跨学科污染、重复子目录（如 `二轮`/`二轮复习`）、品牌拼写漂移（如 `万维`/`万唯`）、重复文件（SHA256）、损坏 PDF 与未合并分卷；
   - `scripts/whw_organizer.py` 遵循原子套系防拆分铁律，默认 `--dry-run` 生成审阅计划，获准后 `--apply` 执行事务性迁移并落盘可一键 `--rollback` 的 `move-journal.json`。
5. **独立归档与终审交付验收（Stage 4–5 · Gate 2 & Gate 3）**：运行 `scripts/acceptance_gate.py archive` 与 `scripts/acceptance_gate.py final`，输出 100 分量化验收评分卡与 Markdown/JSON 验收报告，确认零保护区误伤、零损坏文件与零 `.canvas` 后正式交付。
