# Mathematics-Knowledge-code

[查看 Agent 流程结构图与各插件详细分图](agent-flows/README.md)

本仓库是 **MathMap 初高中数学知识图谱自动化生产与治理系统** 的核心代码库（各目录通过软链接注册为 `~/.gemini/config/plugins/` 插件），覆盖从**资料采集、教材/教辅/试卷切分、零篡改入库与图谱融合、存量治理、可选排版美化**到**全自动质检与 GitHub 发布同步**的完整工具链。

插件分为 [`plugins/mathmap/`](../plugins/mathmap/) 与 [`plugins/materials-acquisition/`](../plugins/materials-acquisition/) 两组。每个插件用清单中的 `name` 命名，独立维护根目录的 `plugin.json`、`agents/` 中的 Agent 定义、`skills/<技能名>/SKILL.md` 和插件规则。目录布局依据 [Agent Plugins 开放规范](https://github.com/agentplugins/agent-plugins-spec/blob/main/spec/1.0.0.md#42-standard-layout) 和 [Google Antigravity 插件规范](https://antigravity.google/docs/build-plugins/#directory-structure)。

---

## 一、MathMap 知识生产与试卷解析

| 目录 | 插件名 | 核心定位与用途 |
| :--- | :--- | :--- |
| [`plugins/mathmap/mathmap-pipeline-orchestrator/`](../plugins/mathmap/mathmap-pipeline-orchestrator/) | `mathmap-pipeline-orchestrator` | **总控协调与质量总监**：负责新资料路由分流（`intake_triage.py`）、9 阶段状态机托管（`pipeline_state.py`）、Gate 1/2/3/4 独立质量门禁评分（`quality_gate.py`）、不合格定向打回（最多 3 轮）、Tier 1/Tier 2 分级自治升级（`adaptation_proposal.py`）、`知识点清单.md` 同步（`knowledge_catalog.py`）与交互式 GitHub 推送及 `工作记录.md` 同步（`github_worklog.py`）。 |
| [`plugins/mathmap/book-llmwiki-chunks-agent/`](../plugins/mathmap/book-llmwiki-chunks-agent/) | `book-llmwiki-chunks-agent` | **正式教材语义切分与单源 Canvas 创建引擎（v3）**：基于 LLM 原生多轮 Gleaning（`prompts/01–04` + `recall_scanner.py`），将教材 PDF/Markdown 切分为对齐 Mathmap 11 目录的纯净原子、层级课时串联页、根目录全书通读入口与 `chunking-report.json/.md`；同时通过 `skills/book-canvas-builder` 与 `scripts/canvas_updater.py` / `canvas_audit.py` 创建与审计**单源 L1–L4 Canvas**。 |
| [`plugins/mathmap/question-type-graph/`](../plugins/mathmap/question-type-graph/) | `question-type-graph` | **教辅 / 刷题库 / 数学专著切分引擎**：将同步教辅、教师版与多册系列丛书进行 MinerU OCR 转写、目录树建模、题型与原子题目切分、题目与权威答案精确匹配及 Markdown 标准化，产出 `handoff-report.json/.md`（默认严格零 Canvas）。 |
| [`plugins/mathmap/mathmap-linker-agent/`](../plugins/mathmap/mathmap-linker-agent/) | `mathmap-linker-agent` | **零篡改入库融合与全局图谱总图引擎**：遵守 `preserve-chunks-verbatim/v1` 将教材切分包（`import_book_chunks.py`）与教辅题型树（`prepare_exercise_tree.py` / `import_book_graph.py`）无损合入金库并维护 `.mathmap-linker/` 全局 ID 台账；通过 `skills/mathmap-canvas-fusion` 专职负责**单源 Canvas 迁移**（`migrate_source_canvases.py`）以及**全库 `知识串联/` 知识点融合进 `Mathmap/canvas/miaomathmap.canvas`**（`fuse_master_canvas.py`）；另含跨源去重（`mathmap-dedup`）与跨源 Wiki 编纂发布（`mathmap-wiki`）。 |
| [`plugins/mathmap/mathmap-curator-agent/`](../plugins/mathmap/mathmap-curator-agent/) | `mathmap-curator-agent` | **纯三模块存量治理与优化引擎**：① 内容与切分缺陷诊断修复（`content_audit.py` / `apply_repair.py`）；② 公式感知全库断链巡检与直接引用双向反向引用同步（`link_audit.py` / `backlink_sync.py`，含 `被引用`/`被题型引用`/`被画布引用`）；③ 文件命名与静态 YAML 元数据属性规范化（`schema_audit.py` / `schema_normalizer.py`，白名单保护 `canvas/miaomathmap.canvas`）。 |
| [`plugins/mathmap/mathmap-beautifier-agent/`](../plugins/mathmap/mathmap-beautifier-agent/) | `mathmap-beautifier-agent` | **可选 Markdown 排版美化引擎（默认关闭）**：仅在 Gate 3 验收通过并获用户确认后运行，提供 `minimal-callout`、`minimal-clean`、`rich-callout` 三套主题美化，严格保障词法、数学公式、图片路径、YAML 与台账哈希零破坏。 |
| [`plugins/mathmap/exam-paper-parser/`](../plugins/mathmap/exam-paper-parser/) | `exam-paper-parser` | **标准化试卷快速解析 Agent**：将合订版试卷与解析（PDF/Word）确定性解析为 Obsidian 章节笔记、稳定 QID 原子题目笔记、独立折叠解析 Callout 与图片资产（零 Canvas），支持 6 大属性提取与 1–5 级难度映射。 |

---

## 二、资料获取与试卷整理

| 目录 | 插件名 | 核心定位与用途 |
| :--- | :--- | :--- |
| [`plugins/materials-acquisition/materials-acquisition-orchestrator/`](../plugins/materials-acquisition/materials-acquisition-orchestrator/) | `materials-acquisition-orchestrator` | **资料获取与整理总控与验收 Agent**：统筹调度 `data-acquisition-agent` 与 `pan-materials-agent`，全面治理 `/Volumes/Whw`（核心教研库 `/Volumes/Whw/数学妙呀资料`），提供外置磁盘挂载与保护区围栏（`whw_guard.py`）、任务路由（`intake_router.py`）、盘内只读体检（`whw_inventory_audit.py`）、原子防拆分 Dry-Run 归档与回滚（`whw_organizer.py`）、Stage 0–5 状态机与三阶段 100 分独立验收门禁（`acceptance_gate.py`）。 |
| [`plugins/materials-acquisition/data-acquisition/`](../plugins/materials-acquisition/data-acquisition/) | `data-acquisition` | **公开教育资源采集 Agent**：包含 `textbook-downloader`（多源小初高/大学电子课本 PDF 检索、批量下载、分卷合并与 SHA256/PDF 完整性校验，支持 `ChinaTextbook`、`China-Textbook-New` 与 `basic.smartedu.cn` 官方目录）与 `smartedu-downloader`（国家中小学智慧教育平台同步练习、备课资料与高清课件 PDF 自动抓取与三层归档）。 |
| [`plugins/materials-acquisition/pan-materials-organizer/`](../plugins/materials-acquisition/pan-materials-organizer/) | `pan-materials-organizer` | **网盘教辅智能整理与高速下载 Agent**：支持百度网盘与夸克网盘分享链接解析、初高中教辅学段/版本智能分类、免风控定向转存、防拆分归集与多线程/Aria2 高速拉取。 |
| [`plugins/materials-acquisition/exam-paper-organizer/`](../plugins/materials-acquisition/exam-paper-organizer/) | `exam-paper-organizer` | **试卷扫描件全流程整理 Agent**：针对无序试卷图片/扫描 PDF，完成页面排序转 PDF、MinerU 强制 OCR 转 Markdown、排版重构、补充完整解析、图片降噪清理与 LaTeX 高质量 PDF 渲染。 |

---

## 三、辅助脚本、记录与配置文件

| 文件 / 目录 | 说明与用途 |
| :--- | :--- |
| [`scripts/cloud-video-sync/`](../scripts/cloud-video-sync/) | 云端视频同步辅助工具（含 `compress_videos.py` 视频压缩、`generate_video_manifest.py` 清单生成、`upload_to_cloud.py` 上传脚本及 `config.example.json` / `README.md`）。 |
| [`scripts/maintenance/sanitize_filenames.py`](../scripts/maintenance/sanitize_filenames.py) | 跨平台文件名清理工具，递归将目录和文件名中的特殊字符与保留字规范化，确保仓库可在 Windows/macOS/GitHub 正常检出。 |
| [`scripts/maintenance/update_sanitized_links.py`](../scripts/maintenance/update_sanitized_links.py) | 配套 `sanitize_filenames.py` 使用，自动修复因文件名清理而受影响的 Markdown / Obsidian 本地链接与 Wikilink。 |
| [`docs/reports/`](reports/) | 仓库清理操作的[审计报告](reports/cleanup-report-2026-11-19.json)。 |
| [`docs/工作日志.md`](工作日志.md) | 本代码仓库的架构演进、模块迁移与自动化测试验收工作日志。 |
| `.gitignore` / `.codex/` / `.env` | Git 忽略规则、Codex 插件配置目录与本地环境变量配置（`.env` 不入库）。 |
| `.work/mathmap/runs/` | 本机历史运行、临时产物和待续跑记录，由 Git 忽略。 |

---

## 四、常用测试入口

从仓库根目录执行。

```bash
python3 -m unittest discover -s plugins/mathmap/book-llmwiki-chunks-agent/tests
python3 -m unittest discover -s plugins/mathmap/mathmap-curator-agent/tests
python3 -m unittest discover -s plugins/mathmap/mathmap-linker-agent/tests
python3 -m unittest discover -s plugins/mathmap/mathmap-pipeline-orchestrator/tests
python3 -m unittest discover -s plugins/materials-acquisition/data-acquisition/tests
python3 -m unittest discover -s plugins/materials-acquisition/materials-acquisition-orchestrator/tests
```
