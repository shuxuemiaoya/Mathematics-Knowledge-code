# [DEPRECATED / LEGACY] 教材切分 · 从冻结原文到课时、原子与单源画布

> **已停用默认入口**：新任务已统一切换至 [PDF 视觉直切卡片化（book-cardification）](book-cardification.md)。本插件仅在 `--engine legacy` 历史回放时保留。

[返回总图](README.md) · `book-llmwiki-chunks-agent`

```mermaid
flowchart TB
    A{"[DEPRECATED · 仅 --engine legacy 历史回放] 输入和处理模式"}
    A -->|教材或专著 PDF、Markdown| B["冻结原文，保留原图页码与行范围"]
    B --> C["结构审核：章、节、课时及整篇阅读"]
    C --> W["按结构边界划窗，避开跨窗切断公式与表格"]
    W --> D["切分决定：逐段归属，保留引入、原题和解答边界"]
    D --> E["语义审核：概念、公式、问题、脚注及其与知识点的关系"]
    E --> F{"召回候选、未覆盖区间与终审意见已处理？"}
    E -.总控启动的 API 请求.-> U["每次响应保存服务商用量回执，由总控按请求去重"]
    F -->|召回未处置内容| DELTA["提交增量证据，合并补充审核再复查"]
    DELTA --> F
    F -->|切分边界错误| D
    F -->|通过| G["物化原子、组织页和全书通读入口"]
    G --> H{"已审资料与课时适合建图？"}
    H -->|是| I["按版式与教学关系构建单源 L1–L4，canvas_audit 审计节点、跨层导航、\n讲解性知识点/、逆向边、L4 三栏、总图分组与 先修知识 一致性"]
    H -->|否| J["生成切分报告与交接包"]
    I --> J
    J --> K["交总控 Gate 1，经审核后由 Linker 导入"]
    A -->|混合教辅的版面交接包| L["cooperative_ingest 接收复原的知识栏与原文证据"]
    L --> M["按教材栏目约定产出知识部分，与题型线联合验收"]
```

- **语义边界**由来源与审核决定。召回器提出可能遗漏的定义、量词、脚注等信号。练习闭合后出现新教学目标时重审课时划分；一道完整例题保留题干与独立解答。例题实际引出后继知识点时才登记该关系。
- **课时与图**以知识串联为依据。正式正课可以由例题与后续思考组织；不同教学目标对应的课时分别核对 L4 与 L3 入口。整篇阅读、拓展及教辅遵循各自产物边界。
- **移交**包含来源命名目录、通读入口、适用的十一类目录、可选单源画布以及 `chunking-report.json/.md`。Linker 据此导入和迁移。物理或化学的专用原子与审查由学科配置补充。

[Agent 定义](../../plugins/mathmap/book-llmwiki-chunks-agent/agents/book-llmwiki-chunks-agent.md) · [切分执行与审核脚本](../../plugins/mathmap/book-llmwiki-chunks-agent/scripts/) · [单源建图技能](../../plugins/mathmap/book-llmwiki-chunks-agent/skills/book-canvas-builder/SKILL.md)
