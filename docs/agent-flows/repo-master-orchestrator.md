# 仓库级总控指挥官 · 顶层调度、全局联动、流程图治理与自动复盘

[返回总图](README.md) · `repo-master-orchestrator`

### 顶层任务接管与跨总控调度

```mermaid
flowchart TB
    U["用户交付任意任务"] --> R["dispatch_router.py · 顶层意图识别与路由"]
    R --> HOLD{"明确暂缓执行并要求优化 agent？"}
    HOLD -->|是，路径只作只读证据| ENG
    HOLD -->|否| D{"任务域判定"}
    D -->|资料下载、网盘或外盘归档| ACQ["派发 materials-acquisition-orchestrator\n保留外盘守卫与三道归档验收"]
    D -->|教材、教辅、总结清单、刷题库、专著或试卷知识生产| MM["派发 mathmap-pipeline-orchestrator\n默认统一走 book-cardification-agent（试卷走 exam-paper-parser-agent）"]
    D -->|跨总控长链路：采集归档 + 知识入库| CHAIN["先 materials-acquisition-orchestrator 验收归档\n再交 mathmap-pipeline-orchestrator（book-cardification）入库"]
    D -->|扫描试卷重排印刷| SCAN["派发 exam-paper-organizer-agent"]
    D -->|仓库工程或明确仅优化 agent；后者跳过领域调度| ENG["本总控直接牵头实施局部改动"]
    ACQ --> POST["进入收尾治理与自动复盘"]
    MM --> POST
    CHAIN --> POST
    SCAN --> POST
    ENG --> POST
```

### 局部修改 → 全局联动同步、流程图门禁与任务后自动优化

```mermaid
flowchart TB
    L["任意局部代码、契约、规则或插件改动"] --> IMP["impact_analyzer.py\n扫描直接改动插件、共享模块、上下游交接边与跨插件符号引用"]
    IMP --> SYNC["联动同步所有受影响插件的代码、文档、契约与测试"]
    SYNC --> TEST{"全部受影响插件单元测试是否通过？"}
    TEST -->|失败| SYNC
    TEST -->|全部通过| FG["flow_governor.py audit\n体检全部插件分图覆盖率、索引入口、Mermaid 语法与可见差异"]
    FG --> FOK{"流程图是否齐全且同步？"}
    FOK -->|缺新插件分图| SCAF["flow_governor.py scaffold 新建分图并按源码补全\n同步更新 docs/agent-flows/README.md"]
    FOK -->|已有分图未同步| UPD["更新对应分图与总图的 Mermaid 节点/分支"]
    SCAF --> FG
    UPD --> FG
    FOK -->|通过| RETRO["post_task_retro.py analyze\n从契约、流程图、测试、执行摩擦 5 维度自动复盘"]
    RETRO --> TIER{"优化动作分级裁决"}
    TIER -->|Tier 1 自动闭环| AUTO["自动修复漂移、补齐回归测试与同步流程图\n重跑全量受影响测试 + flow_governor 验收"]
    TIER -->|Tier 2 核心架构/门禁变更| PROP["输出影响面矩阵、最小补丁与验证计划\n呈交用户确认后再落地"]
    AUTO --> DONE["核查 git status 零意外删除 → 向用户交付闭环报告"]
    PROP --> DONE
```

| 职责模块 | 核心脚本 / 契约 | 关键约束 |
| --- | --- | --- |
| 顶层路由与跨总控调度 | [dispatch_router.py](../../plugins/platform/repo-master-orchestrator/scripts/dispatch_router.py) · [repo-topology.json](../../plugins/platform/repo-master-orchestrator/contracts/repo-topology.json) | 严格保留下级总控的全部安全门禁与人工审批点，绝不越权代批 |
| 局部改动的全局联动 | [impact_analyzer.py](../../plugins/platform/repo-master-orchestrator/scripts/impact_analyzer.py) | 结合拓扑交接边与跨插件符号扫描，输出受影响插件、流程图与必跑单测清单 |
| 全仓库流程图治理 | [flow_governor.py](../../plugins/platform/repo-master-orchestrator/scripts/flow_governor.py) · [check_agent_flows.py](../../scripts/maintenance/check_agent_flows.py) | 动态发现全部 `plugins/*/*/plugin.json`，缺失可脚手架创建，提交前过门禁 |
| 任务后自动复盘优化 | [post_task_retro.py](../../plugins/platform/repo-master-orchestrator/scripts/post_task_retro.py) | Tier 1 自动落地并重验；Tier 2 涉及核心契约或审批边界时先报审再执行 |
