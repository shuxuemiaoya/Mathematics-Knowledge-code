# Linker · 将单源交接包写入目标知识库

[返回总图](README.md) · `mathmap-linker-agent`

```mermaid
flowchart TB
    A{"哪种上游证据？"}
    A -->|教材 chunking-report| B["import_book_chunks 读取分片与组织关系"]
    A -->|教辅 handoff-report| C{"题型清单与知识点清单映射已获批准？"}
    C -->|待批准| D["展示 type-knowledge-mapping，等待审核"]
    D --> C
    C -->|常规题型已批准| E["prepare_exercise_tree 准备题型树与精确挂载关系"]
    C -->|总结型教辅已批准| SUM["依该册交接清单逐题审核原子知识点对应"]
    SUM --> G
    A -->|历史 book-graph| F["import_book_graph 兼容回放"]
    B --> G["dry-run 核对来源、目标、编号与写入范围"]
    E --> G
    F --> G
    G -->|原切分缺陷| R["输出 upstream-defect-report，退回总控"]
    G -->|通过| H["apply 写入笔记、来源登记、全局编号及哈希"]
    H --> I{"有已审教材单源画布？"}
    I -->|有| J["迁移单源画布，重写路径并保留布局"]
    J --> K["融合知识串联到学科总图，执行 audit-only"]
    I -->|无| L["再次 dry-run 验证零变更"]
    K --> L
    L --> M["交 linker 报告并接受总控 Gate 2 现库验收"]
```

| 核对面 | 依据与处理 |
| --- | --- |
| 正文与溯源 | 教材走 `preserve-chunks-verbatim/v1`，正文缺陷连同证据退回切分阶段。写入时维护组织链接、习题与解析编号、来源及审查台账 |
| 教辅映射 | 以已审映射将题型指向知识串联；涉及教材外来源讲解时传递相应的审核证据。题型树交付保持零 Canvas |
| 画布 | Book 产生单源图；Linker 迁移单源图并融合全部适用知识串联，数学总图为 `Mathmap/canvas/miaomathmap.canvas` |
| 可单独发起的能力 | `mathmap-dedup` 处理跨源去重，按语义与来源审核复用；`mathmap-wiki` 编纂跨源 Wiki。是否运行由本次任务决定 |

[入库定义与前置条件](../../plugins/mathmap/mathmap-linker-agent/agents/mathmap-linker-agent.md) · [导入、兼容与融合脚本](../../plugins/mathmap/mathmap-linker-agent/scripts/) · [画布、去重及 Wiki 技能](../../plugins/mathmap/mathmap-linker-agent/skills/)
