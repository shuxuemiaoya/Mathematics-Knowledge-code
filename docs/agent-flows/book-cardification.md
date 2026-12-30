# PDF 卡片化与正式教材单源 Canvas（v1.3 · 唯一默认书籍/教辅上游）

[返回总图](README.md) · `book-cardification`（`book-cardification-agent`）

```mermaid
flowchart TB
    A["输入原书 PDF + 总控 processing-plan.json（或 --book-type）\n可选加载 .mathmap-series/ 系列模板"] --> P0["S0 profile_adapter.py + load_series_template\n按书型匹配策略：summary-checklist / textbook / workbook-hybrid / exercise-exam / monograph"]
    P0 --> B["S1 渲染高清裁剪源图与小幅复核图"]
    P0 -.-> DIRECT_SUMMARY["本库停用重点卡，保留概念与公式。画布只嵌入经审核的直接总结"]
    B --> M{"prepare 选用哪种块来源？"}
    M -->|默认 MinerU Cloud v4 · 纯标准库直传（整本<=50页免本地切片）或离线 JSON/ZIP| SOURCE["按页编号 · XYXY 转 YXYX · 保留原文与公式\n正式教材扫描 recall_signals（公式/定义/约定/脚注/练习闭合候选）"]
    SOURCE --> GROUP["cardification-grouper 按 ID 输出分组、类别、配对与属性\n（lesson_title / placement / motivates_block_ids / inline_anchors / whole-source）"]
    GROUP --> CHECK{"决策匹配当前窗口且源 ID 逐页覆盖一次？"}
    CHECK -->|遗漏、重复、过期| GROUP
    CHECK -->|通过| RESTORE["按 ID 还原正文、图表占位与审计坐标"]
    RESTORE --> S3
    M -->|显式 prepare --mode visual| P["vision_driver.py prepare_windows\n注入书型 vlm_guidance，生成窗口任务包 jobs/window-XXXX-job.json"]
    P --> H["sharded_workflow.py / 宿主多模态分片并行（波次限流 + 429 退避 + 断点续跑 + previous_page_ref）"]
    M -->|外部云端 VLM API · run-api（自动读 .env）| API["vision_driver.py run_api_windows\n纯标准库调用 Gemini / OpenAI / DashScope / Anthropic（429 退避 + --resume）"]
    H --> WC{"窗口身份及有序页码与任务一致？"}
    WC -->|错窗或缺页，不复用| H
    WC -->|一致| S3["S3 stitch_and_crop.py + profile_adapter.apply_adaptive_classification\n跨页缝合（KaTeX 自动愈合）+ 知识图谱/ + 同义栏目升格 二次理解/ + 裁剪配图入 SHA-256 哈希池"]
    API --> WC
    S3 --> S4["S4 render_audit_overlays.py + emit_cards.py\n审计图 + 原子分流（教材清 D3 裸标签 / 清 所属小节 / 解析 [!faq]- 来源名）\n正式教材产出 知识串联/（标准分区 + learning_objective + 阅读整篇重写图径 + D11 颗粒度下限审核）\n单文件 组织层/<体系名>.md + 根目录整书通读入口（去重复随堂练习）+ 题型/ source-exercise-page（无 H1 + 相关知识组织）+ article_reviews"]
    S4 --> CV{"正式教材且 allow_canvas=true？"}
    CV -->|是（仅正课 lesson-unit）| BUILD_CV["book-canvas-builder · canvas_updater.py\n切分包内构建 L4→L3→L2→L1 与索引，保留课时归属供 Linker 发布到 BSBSRJA\n（拓展/阅读/小结单元禁建三/四层）"]
    CV -->|否（清单/教辅/题库/专著）| S5
    BUILD_CV --> S5{"S5 validate_cards.py 确定性门禁\n目录合规 / YAML / KaTeX / 断链 / 哈希池 / 题解双向 ID\n教材 D1/D4/D5/D7/D9 + canvas_audit.py / 非教材严格零 Canvas"}
    S5 -->|发现缺陷或越界 .canvas| FIX["按审计报告修订源块、窗口决策或 layout-spec"]
    FIX --> S3
    S5 -->|通过| G1["交付总控 Gate 1 验收 → Stage 2.5 pre_ingest_audit.py → Linker import_cardification.py v3（教材接 migrate_source_canvases + fuse_master_canvas）"]
```

| 阶段 / 约束 | 对应脚本或契约 | 说明 |
| --- | --- | --- |
| 默认子 Agent 与统一入口 | [book-cardification-agent.md](../../plugins/mathmap/book-cardification/agents/book-cardification-agent.md) · [run_cardification.py](../../plugins/mathmap/book-cardification/scripts/run_cardification.py) · [mineru_client.py](../../plugins/mathmap/book-cardification/scripts/mineru_client.py) | 已接替并归档 `book-llmwiki-chunks-agent` 与 `question-type-graph` 至 `plugins/弃用/`；内置独立 MinerU 客户端、`canvas` 子命令与 `plan-workflow` 限流波次并行脚本 |
| 书型自适应与高频升格 | [profile_adapter.py](../../plugins/mathmap/book-cardification/scripts/profile_adapter.py) · [semantic_windows.py](../../plugins/mathmap/book-cardification/scripts/semantic_windows.py) | `textbook` 开启 `allow_canvas`、`extract_derived` 与 `recall_signals`（公式/定义/约定/练习闭合候选）；其余书型关闭衍生拆卡并严格零 Canvas |
| 缝合、出卡与单源 Canvas | [emit_cards.py](../../plugins/mathmap/book-cardification/scripts/emit_cards.py) · [canvas_updater.py](../../plugins/mathmap/book-cardification/scripts/canvas_updater.py) · [book-canvas-builder](../../plugins/mathmap/book-cardification/skills/book-canvas-builder/SKILL.md) | 对齐 `KnowledgeGraph`：单文件 `组织层/<体系名>.md` + 根目录整书通读入口、标准分区 `知识串联/`、无 H1 练习页 `题型/`、`whole-source` 跨目录图径重写、D3/YAML 洁净、D11 课时颗粒度下限审核（下限=随堂练习数，上限不限），以及单源 L1–L4 Canvas |
| 审计图与门禁 | [validate_cards.py](../../plugins/mathmap/book-cardification/scripts/validate_cards.py) · [canvas_audit.py](../../plugins/mathmap/book-cardification/scripts/canvas_audit.py) | 核验窗口覆盖、题解双向 ID、哈希图片池、教材 D1/D4/D5/D7/D9 与 `canvas_audit.py`；非教材与拓展单元发现 `.canvas` 立即阻断 |
