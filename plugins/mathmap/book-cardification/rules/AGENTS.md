# Book Cardification Safety & Quality Rules (v2 · Open Adaptive Schema)

本插件启用期间，执行任何 PDF 视觉卡片化任务必须无条件遵守以下红线：

1. **直接使用页面块**。默认从 MinerU 的扁平 content_list 取得正文、公式和归一化框，模型只判断分组和语义属性。有歧义时用页图复核。仅显式指定视觉模式时逐页转写。所有模式均保持页码与原文溯源。
2. **外部 API 优先、零本地模型部署与独立 MinerU 客户端**。内置独立纯标准库 `scripts/mineru_client.py`（零依赖已弃用的 `question-type-graph`）。PDF 转 Markdown 默认直连 **MinerU Cloud v4 API**（整本 `<=50` 页且 `<=200 MB` 时直接上传原 PDF 免本地重序列化切片），外部视觉多模态 API 模式（`vision_driver.py`）自动发现祖先 `.env` 中的 Gemini/OpenAI/Anthropic/DashScope/DeepSeek 等云端密钥，并优先使用宿主多模态 Agent。页面渲染、坐标换算、原文回填、配图裁剪、审计图、缝合、单源 Canvas 构建、落盘与门禁由本地轻量脚本完成。
3. **类型目录 + 正式教材组织层 + 开放内容驱动分类与属性**：
   - 教辅/知识清单/题库/专著（`allow_lesson_chain: false`、`allow_canvas: false`）保持严格扁平类型目录，严禁创建 `知识串联/`、`题型/`、`组织层/` 与任何 `.canvas`；
   - 正式教材（`textbook`，`allow_lesson_chain: true`、`allow_canvas: true`）同时生成 `知识串联/<体系名>/<章>/<节>/<课时>.md`、`组织层/<体系名>.md`（单文件展开目录，根目录 `<完整书名>.md` 为整书通读入口）、`题型/按章节分类/<体系名>/<章>/<练习/习题>.md` 与**单源 L1–L4 Canvas**（`canvas/{一层,二层,三层,四层}/` + `canvas/索引.md`，由 `book-canvas-builder` 创建并经 `canvas_audit.py` 验收；拓展/小结/阅读单元禁建三/四层 Canvas），并强制执行 **D11 课时颗粒度下限审核**：每组随堂练习/本节练习至少对应 1 个独立 `知识串联` 课时（严禁单课时吞并 `>=2` 组练习），上限不限（允许拆分为更多知识点与无练习的 `知识串联`）；并在原子层保留 `讲解性知识点/`、`二次理解/`、`问题袋/`（严格按原书活动前缀，禁叠加 `问题-` 双前缀）、`小提示/`、`约定与规定/`、`趣味知识/`、`概念或公式/`、`习题/`；
   - 可通过 `--series-template` 或 `.mathmap-series/<subject>/<book_type>/*.json` 复用同系列教材/教辅模板；
   - 输出根目录必须生成单一总 Markdown 文件 `<完整书名>.md`，按原始书籍页码与阅读顺序保留章/节标题骨架，并以标准嵌入链接 `![](相对路径.md)`（或用户显式指定的链接形式）串联全部物理卡片块。
4. **按书籍类别自适应微调（对接 `mathmap-pipeline-orchestrator`）**：
   - 优先读取 `mathmap-pipeline-orchestrator` 产出的 `processing-plan.json`（或 `--book-type`）自动应用书型策略；
   - 例如**总结性知识清单类（`summary-checklist`）**：严禁生成知识串联、严禁强拆衍生 `概念`/`公式`/`重点`、严禁生成 Canvas，新包使用 `总结性知识点/`（兼容旧包 `知识点/`），并保留 `小提示/`、`知识图谱/`，并自动将高频特色深度栏目（如大量出现的「深度剖析」）升格为独立类别 `二次理解/`。
5. **纯净正文、哈希图片池与视觉审计图**：
   - 单来源原子正文禁止残留 `# 标题`、`## <来源名>` 壳、游离活动标签与 HTML `<img>`/`<div>` 标签；
   - 配图必须存入各自类型容器的 `attachments/<SHA256前2位>/<完整SHA256>.<ext>`；
   - 视觉坐标溯源统一保存在 `_cardification/cardification-manifest.json`，每次视觉分块必须生成 `_cardification/audit-pages/page-XXXX-annotated.png` 彩色框线审计图。
   - 续跑验证窗口身份和页码序列。按 pages-index 中已选页验收，不能以窗口数、审计图存在或旧报告代替覆盖检查。错窗、重页、缺页、题解双向 ID 不一致时退回受影响窗口及相邻跨页块复核，严禁按顺序猜配孤立解析。
6. **按书型严格管控 Canvas 资产边界（`book-canvas-builder`）**：
   - **仅正式教材（`textbook`、`allow_canvas: true`）**允许在 `<book_dir>/canvas/{一层,二层,三层,四层}/` 生成单源 L1–L4 Canvas（拓展/小结/阅读单元严禁建三/四层 Canvas，且必须同步记录 `canvas_files`、`canvas_file_hashes` 并通过 `canvas_audit.py` 验收，遵循前向传递约简、重心消交叉、L2 纯白极简等美学与拓扑规范）；
   - **`summary-checklist`、`workbook-hybrid`、`exercise-exam`、`monograph` 严格零 Canvas**：`validate_cards.py` 发现任何 `.canvas` 文件或 YAML `canvas` 键即刻阻断失败。
   - **切分包内保留原始路径与课时归属。数学 KnowledgeGraph 的 `canvas/BSBSRJA/` 发布及串联总图归属 `mathmap-linker-agent`**，本插件不修改生产金库。
7. **严格作用域隔离**：仅写入任务显式指定的输出目录（以来源书名命名，禁止泛用名 `out/`/`chunks/`），严禁静默修改生产金库 `/Users/oven/Documents/miaomathmap/Mathmap` 中的存量笔记。
