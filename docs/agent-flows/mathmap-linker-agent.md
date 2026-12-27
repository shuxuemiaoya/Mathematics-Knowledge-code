# Linker · 将单源交接包写入目标知识库

[返回总图](README.md) · `mathmap-linker-agent`

```mermaid
flowchart TB
    A{"哪种上游证据？"}
    A -->|默认 v2 卡片包，已核对选页和题解绑定| PRE["Stage 2.5 pre_ingest_audit.py\n对比 vault-inventory.json：目录盘点 / 习题指纹去重 / 辅助消歧 / 总结→讲解对齐 / 缺失讲解缺口清单 / 虚拟可达性预检"]
    PRE --> SUMCHECK{"总结清单含旧版知识点目录？"}
    SUMCHECK -->|是| MAP["按 local_id 完整复核，对应规范 K 或挂上位 K、建占位、暂缓"]
    MAP --> RECHECK{"重算方案，目标合法、无暂缓依赖且零孤岛？"}
    RECHECK -->|否| PAUSE["暂停，退回总控复核缺口及关联卡"]
    RECHECK -->|是| APPROVE["用户批准最终方案，总控核验包及审核文件指纹"]
    SUMCHECK -->|其他卡片包经预检| APPROVE
    APPROVE -->|通过| BC["import_cardification.py v3 读取 cardification-manifest.json\n讲解性知识点/多源讲解 (E) 与 总结性知识点 (S) 独立共存，投影至规范 K；支持 CREATE_STUB_K / DEFER_HOLD_OUT / 迟绑定回填"]
    A -.独立窗口全库根迁移.-> MIG["migrate_vault_root.py\n原子完成 Mathmap→KnowledgeGraph & 知识点→讲解性知识点 + 重写链接/Canvas/台账"]
    A -.Legacy chunking-report.-> B["import_book_chunks 读取历史分片与组织关系"]
    A -.Legacy handoff-report.-> C{"题型清单与知识点清单映射已获批准？"}
    C -->|待批准| D["展示 type-knowledge-mapping，等待审核"]
    D --> C
    C -->|常规题型已批准| E["prepare_exercise_tree 准备题型树与精确挂载关系"]
    C -->|总结型教辅已批准| SUM["依该册交接清单逐题审核原子知识点对应"]
    SUM --> G
    A -.Legacy book-graph.-> F["import_book_graph 兼容回放"]
    BC --> REL["重映射知识引用与题解 ID，暂缓项保留阅读位置，阻断同路径冲突和手改覆盖"]
    REL --> G["dry-run 核对来源、目标、零跨源覆写、全局编号、哈希图池与正文零篡改"]
    B --> G
    E --> G
    F --> G
    G -->|原切分缺陷| R["输出 upstream-defect-report，退回总控"]
    G -->|通过| H["apply 写入扁平卡片、组织层总书页、来源登记、全局编号及哈希"]
    H --> I{"历史教材包有已审单源画布？"}
    I -->|有（Legacy）| J["迁移单源画布，重写路径并保留布局"]
    J --> K["融合知识串联到学科总图，执行 audit-only"]
    I -->|无（默认 cardification 零 Canvas）| L["再次 dry-run 验证严格零变更幂等"]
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
