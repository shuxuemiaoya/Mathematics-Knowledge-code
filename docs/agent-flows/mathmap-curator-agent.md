# Curator · 治理已入库的内容、属性与引用

[返回总图](README.md) · `mathmap-curator-agent`

```mermaid
flowchart TB
    A["Gate 2 已通过，或指定现库章节修复"] --> B["确定来源、作用域和当前登记"]
    B --> C["content_audit 召回切分、组织、解答或边界缺陷"]
    C --> D{"审读原文后是否需要修复？"}
    D -->|是| E["形成已审修复方案，备份并 apply_repair"]
    D -->|否| F["schema_audit 审计文件名与静态 YAML"]
    E --> F
    F --> G["预检规范化：编号、属性、改名引用与台账"]
    G --> H["应用已核对的变更，再执行 link_audit"]
    H --> I["区分正文、公式、代码、附件与标题锚点"]
    I --> J["backlink_sync 预览及同步直接引用关系"]
    J --> K{"按同一范围复验：断链、内容与台账是否达标？"}
    K -->|仍有缺陷| B
    K -->|通过| L["交治理与链接报告，供总控 Gate 3 核验"]
```

| 模块 | 可定位的缺陷 | 交接时核对 |
| --- | --- | --- |
| 内容修复 | 题解尾界、笔记遗漏、组织层嵌入与原文不一致 | 修复依据、改动范围、备份与引用回填 |
| 命名与属性 | 解析编号、原子命名、静态键与登记不一致 | 改名后的链接、登记表、受保护的总图路径 |
| 直接引用与反链 | 目标文件、标题锚点、附件或反向引用有误 | `被引用`、`被题型引用`、`被画布引用` 与实有直接关系一致 |

现行契约将 Curator 的画布职责限定在审计与反链。涉及新增单源画布或迁移融合时，分别查阅教材与 Linker 分图。[职责契约](../../plugins/mathmap/mathmap-pipeline-orchestrator/contracts/pipeline.json) · [治理定义](../../plugins/mathmap/mathmap-curator-agent/agents/mathmap-curator-agent.md) · [治理脚本](../../plugins/mathmap/mathmap-curator-agent/scripts/)
