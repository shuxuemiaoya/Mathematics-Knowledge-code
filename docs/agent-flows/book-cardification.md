# PDF 视觉直切卡片化（v2 开放自适应 · 默认唯一书籍/教辅上游）

[返回总图](README.md) · `book-cardification`（`book-cardification-agent`）

```mermaid
flowchart TB
    A["输入原书 PDF + 总控 processing-plan.json（或 --book-type）"] --> P0["S0 profile_adapter.py\n按书型自动匹配策略：summary-checklist / textbook / workbook-hybrid / exercise-exam / monograph"]
    P0 --> B["S1 渲染高清裁剪源图与小幅复核图"]
    B --> M{"prepare 选用哪种块来源？"}
    M -->|默认 MinerU · 云端选页或离线 JSON / ZIP| SOURCE["按页编号 · XYXY 转 YXYX · 保留原文与公式"]
    SOURCE --> GROUP["cardification-grouper 按 ID 输出分组、类别、配对与属性；疑难页看预览"]
    GROUP --> CHECK{"决策匹配当前窗口且源 ID 逐页覆盖一次？"}
    CHECK -->|遗漏、重复、过期| GROUP
    CHECK -->|通过| RESTORE["按 ID 还原正文、图表占位与审计坐标"]
    RESTORE --> S3
    M -->|显式 prepare --mode visual| P["vision_driver.py prepare_windows\n注入书型 vlm_guidance，生成窗口任务包 jobs/window-XXXX-job.json"]
    P --> H["sharded_workflow.py / 宿主多模态分片并行（波次限流 + 429 退避 + 断点续跑 + previous_page_ref）\n输出 windows/window-XXXX-blocks.json（支持开放分类与 custom_properties）"]
    M -->|云端 VLM API · run-api| API["vision_driver.py run_api_windows\n调用 Gemini / OpenAI 兼容 API（含 HTTP 429 指数退避与 --resume 续跑）"]
    H --> WC{"窗口身份及有序页码与任务一致？"}
    WC -->|错窗或缺页，不复用| H
    WC -->|一致| S3["S3 stitch_and_crop.py + profile_adapter.apply_adaptive_classification\n跨页缝合（含跨页 KaTeX 自动愈合）+ 识别 知识图谱/ + 同义栏目语义组升格至 二次理解/ + 裁剪配图入 SHA-256 哈希池"]
    API --> WC
    S3 --> S4["S4 render_audit_overlays.py + emit_cards.py\n绘制彩色语义 BBox 审计图 + 按 knowledge_role 分流落盘（讲解性知识点/ vs 总结性知识点/）+ 归一化 所属小节 + 例题解析 pairing_audit + 原书顺序总书页（flat / details 折叠）+ cardification-manifest.json（含 category_inventory 与题干指纹）"]
    S4 --> S5{"S5 validate_cards.py 确定性门禁\n扁平目录 / 开放分类 / YAML / KaTeX / 断链 / 哈希池 / 选中页无漏无重 / Q 与 A 双向 ID 完整 / 严禁 Canvas"}
    S5 -->|发现缺陷或含 .canvas| FIX["按审计报告修订源块、窗口决策或视觉窗口 JSON"]
    FIX --> S3
    S5 -->|通过| G1["交付总控 Gate 1 验收 → Stage 2.5 pre_ingest_audit.py 入库前盘点与缺口审计 → Linker import_cardification.py v3 入库"]
```

| 阶段 / 约束 | 对应脚本或契约 | 说明 |
| --- | --- | --- |
| 默认子 Agent 与统一入口 | [book-cardification-agent.md](../../plugins/mathmap/book-cardification/agents/book-cardification-agent.md) · [run_cardification.py](../../plugins/mathmap/book-cardification/scripts/run_cardification.py) · [sharded_workflow.py](../../plugins/mathmap/book-cardification/scripts/sharded_workflow.py) | 已接替 `book-llmwiki-chunks-agent` 与 `question-type-graph` 成为所有书籍/总结清单/混合教辅/刷题库/专著的唯一默认 Stage 1 上游引擎；内置 `plan-workflow` 生成限流波次、429 退避、断点续跑与写权限对齐的分片工作流 |
| 书型自适应与高频升格 | [profile_adapter.py](../../plugins/mathmap/book-cardification/scripts/profile_adapter.py) | 对接 `mathmap-pipeline-orchestrator` 的 `processing-plan.json`；`summary-checklist` 关闭衍生概念/公式/重点拆分，自动识别 `知识图谱/`，同义栏目语义组（如「深度剖析」「剖析」「深度解读」）联合计数并自动升格为 `二次理解/` |
| 缝合、裁图与出卡 | [stitch_and_crop.py](../../plugins/mathmap/book-cardification/scripts/stitch_and_crop.py) · [emit_cards.py](../../plugins/mathmap/book-cardification/scripts/emit_cards.py) | 跨页缝合自动愈合截断的 KaTeX `$`/`$$`；扁平放入 `讲解性知识点/`、`总结性知识点/`、`使用方法/`、`二次理解/`、`知识图谱/`、`问题袋/`、`概念或公式/`、`约定与规定/`、`小提示/`、`趣味知识/`、`习题/` 及开放自定义目录；归一化匹配 `所属小节`；支持 `--book-index-mode flat \| details`；写入 `cardification-manifest.json`（含 `pairing_audit`、`source_pdf_sha256`、`canvas_included: false`） |
| 审计图与下游衔接 | [render_audit_overlays.py](../../plugins/mathmap/book-cardification/scripts/render_audit_overlays.py) · [validate_cards.py](../../plugins/mathmap/book-cardification/scripts/validate_cards.py) | 产出带块号与彩色框线的逐页审计图；发现任何 `.canvas` 立即阻断，按实际 YAML 验证题解引用。原书缺解例题告警，悬空引用、窗口错页或重页阻断；通过后由 `mathmap-linker-agent`（`import_cardification.py`）零篡改入库 |
