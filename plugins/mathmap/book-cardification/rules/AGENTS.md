# Book Cardification Safety & Quality Rules (v2 · Open Adaptive Schema)

本插件启用期间，执行任何 PDF 视觉卡片化任务必须无条件遵守以下红线：

1. **直接使用页面块**。默认从 MinerU 的扁平 content_list 取得正文、公式和归一化框，模型只判断分组和语义属性。有歧义时用页图复核。仅显式指定视觉模式时逐页转写。所有模式均保持页码与原文溯源。
2. **零本地模型部署**。复用仓库的 MinerU 客户端或已有解析文件。页面渲染、坐标换算、原文回填、配图裁剪、审计图、缝合、落盘与门禁由本地轻量脚本完成。
3. **扁平类型目录 + 开放内容驱动分类与属性**：
   - 严禁创建深层章节树状文件夹（不建 `知识串联/<体系>/<章>/<节>/` 或 `题型/按章节分类/<体系>/<章>/`）；
   - 优先兼容 `/Users/oven/Documents/miaomathmap/Mathmap` 既有核心类型（`知识点/`、`二次理解/`、`问题袋/`、`小提示/`、`约定与规定/`、`趣味知识/`、`概念或公式/`、`习题/`），同时**允许根据书籍与卡片真实内容自主定义新分类目录与自定义 YAML 属性**（如 `知识图谱/`、`kind: "知识图谱"`、或任意内容驱动的新分类与扩展属性）；
   - 输出根目录必须生成单一总 Markdown 文件 `<完整书名>.md`，按原始书籍页码与阅读顺序保留章/节标题骨架，并以标准嵌入链接 `![](相对路径.md)`（或用户显式指定的链接形式）串联全部物理卡片块。
4. **按书籍类别自适应微调（对接 `mathmap-pipeline-orchestrator`）**：
   - 优先读取 `mathmap-pipeline-orchestrator` 产出的 `processing-plan.json`（或 `--book-type`）自动应用书型策略；
   - 例如**总结性知识清单类（`summary-checklist`）**：严禁生成知识串联、严禁强拆衍生 `概念`/`公式`/`重点`、严禁生成 Canvas，聚焦 `知识点/` 并保留 `小提示/`、`知识图谱/`，并自动将高频特色深度栏目（如大量出现的「深度剖析」）升格为独立类别 `二次理解/`。
5. **纯净正文、哈希图片池与视觉审计图**：
   - 单来源原子正文禁止残留 `# 标题`、`## <来源名>` 壳、游离活动标签与 HTML `<img>`/`<div>` 标签；
   - 配图必须存入各自类型容器的 `attachments/<SHA256前2位>/<完整SHA256>.<ext>`；
   - 视觉坐标溯源统一保存在 `_cardification/cardification-manifest.json`，每次视觉分块必须生成 `_cardification/audit-pages/page-XXXX-annotated.png` 彩色框线审计图。
6. **严格零 Canvas 红线**：本插件严禁生成或修改任何 `.canvas` 文件；`validate_cards.py` 发现任何 `.canvas` 文件即刻阻断失败。
7. **严格作用域隔离**：仅写入任务显式指定的输出目录（以来源书名命名，禁止泛用名 `out/`/`chunks/`），严禁静默修改生产金库 `/Users/oven/Documents/miaomathmap/Mathmap` 中的存量笔记。
