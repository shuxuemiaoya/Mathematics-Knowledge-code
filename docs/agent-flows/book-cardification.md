# PDF 视觉直切卡片化 · 六阶段工作流

[返回总图](README.md) · `book-cardification`

```mermaid
flowchart TB
    A["输入原书 PDF + 输出根目录（禁止泛用目录名）"] --> B["S1 render_pdf_pages.py\n渲染高清裁剪源图 + 0-1000 标尺网格读图副本"]
    B --> M{"选择外部多模态 VLM 模式"}
    M -->|交互式宿主 Agent · prepare| P["vision_driver.py prepare_windows\n生成滑动窗口任务包 jobs/window-XXXX-job.json"]
    P --> H["宿主多模态 Agent 逐窗读图分块\n输出 windows/window-XXXX-blocks.json"]
    M -->|云端 VLM API · run-api| API["vision_driver.py run_api_windows\n调用 Gemini / OpenAI 兼容 API（支持 --resume 续跑）"]
    H --> S3["S3 render_audit_overlays.py\n绘制彩色语义 BBox 审计图 audit-pages/page-XXXX-annotated.png"]
    API --> S3
    S3 --> S4["S4 stitch_and_crop.py\n跨页连续块缝合 + 高清裁剪 figure_bboxes 入 SHA-256 哈希池"]
    S4 --> S5["S5 emit_cards.py\n扁平类型目录落盘卡片（可选伴生概念/公式/重点）+ 原书顺序总书页 <完整书名>.md"]
    S5 --> S6{"S6 validate_cards.py 确定性门禁\n扁平目录 / YAML / 命名 / KaTeX / 断链 / 哈希池 / 覆盖率 / 严禁 Canvas"}
    S6 -->|发现缺陷或含 .canvas| FIX["按视觉审计图与报告回修对应窗口 JSON"]
    FIX --> S3
    S6 -->|通过| OUT["交付输出目录、总书页 <完整书名>.md、视觉审计图与 cardification-report.md"]
```

| 阶段 / 约束 | 对应脚本或契约 | 说明 |
| --- | --- | --- |
| 统一 CLI 入口 | [run_cardification.py](../../plugins/mathmap/book-cardification/scripts/run_cardification.py) | 提供 `prepare`、`build`、`run-api` 三个子命令；严格校验输出目录必须以来源书名命名 |
| 渲染与多模态分块 | [render_pdf_pages.py](../../plugins/mathmap/book-cardification/scripts/render_pdf_pages.py) · [vision_driver.py](../../plugins/mathmap/book-cardification/scripts/vision_driver.py) | 零本地 ML 模型部署，直接看图识别知识块、栏目框、配图区域与跨页衔接 |
| 缝合、裁图与出卡 | [stitch_and_crop.py](../../plugins/mathmap/book-cardification/scripts/stitch_and_crop.py) · [emit_cards.py](../../plugins/mathmap/book-cardification/scripts/emit_cards.py) | 扁平放入 `知识点/`、`问题袋/`、`概念或公式/`、`约定与规定/`、`小提示/`、`趣味知识/`、`习题/`；视觉溯源仅记入 `_cardification/cardification-manifest.json` |
| 审计图与门禁 | [render_audit_overlays.py](../../plugins/mathmap/book-cardification/scripts/render_audit_overlays.py) · [validate_cards.py](../../plugins/mathmap/book-cardification/scripts/validate_cards.py) | 产出带块号与彩色框线的逐页审计图；发现任何 `.canvas` 立即阻断 |
