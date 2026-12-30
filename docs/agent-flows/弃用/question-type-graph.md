# [DEPRECATED / LEGACY] 题型切分 · 目录、题干、答案与混合教辅

> **已停用默认入口**：新任务已统一切换至 [PDF 视觉直切卡片化（book-cardification）](book-cardification.md)。本插件仅在 `--engine legacy` 历史回放时保留。

[返回总图](README.md) · `question-type-graph`

```mermaid
flowchart TB
    A["[DEPRECATED · 仅 --engine legacy 历史回放] init 定义分卷、合卷或仅题目来源"] --> B["preflight 核查来源与输出归属；冻结 Markdown 或 PDF OCR"]
    B --> C["记录物理页、行号、列与边界框；提取目录和栏目候选"]
    C --> D{"本册 format-adapter 与栏目边界已审定？"}
    D -->|未知版式或证据冲突| E["输出 inventory、草稿与审核表"]
    E -->|核对原图并确认| D
    D -->|已审| F["按目录台账定位章、节、题型和直接子项"]
    F --> G["切独立顶层题目，注册稳定 QID"]
    F -->|原图审定补回漏题| REC["逐行还原题体，依原行定位题干与解析边界"]
    REC --> G
    G --> H{"权威答案是否唯一且有来源证据？"}
    H -->|冲突、弱匹配或重复| I["进入审核队列，按原题号、作用域和页位复核"]
    I --> H
    H -->|确认原书确无答案| J["生成补解清单，审定实质补充解析"]
    H -->|匹配| K["绑定权威答案与独立解析"]
    J --> L["生成题型树、Markdown 和交接报告；运行审计"]
    K --> L
    L --> M["题型与知识点映射留待总控审核，后续交 Linker"]
```

### 混合教辅如何交接

```mermaid
flowchart LR
    A["共享 OCR 与版面证据"] --> B["按页与 BBox 复原非对称/对称横幅分带栏目，检查印刷页连续性"]
    B --> C["教材 agent 读取知识栏与来源片段"]
    B --> D["题型 agent 切题型与题干"]
    D --> E["按题号作用域匹配答案及辅助模块"]
    C --> F["联合 Gate 1：知识与题解都到齐"]
    E --> F
    F --> G{"审核哪类对应关系？"}
    G -->|常规题型| LINK["展示题型挂载与来源讲解，批准后导入"]
    G -->|编号总结| ATOM["清单标出原子知识点待回填，交 Linker 逐题终审"]
```

题解证据不足时，模糊相似度只用作核对线索。输入指纹变化使后继步骤失效；稳定题号登记表保留已分配 ID。独立题型树与混合教辅均交付零 Canvas。总结型教辅采用 `numbered-summary` 时，每条原编号知识点保留为整篇，定义、公式、表格和批注随原文；方法与考向组织题型、例题及变式。适配器开启题型继承时，可取上级知识条目标题作为来源题型。总结型清单为原子知识点预留入库后回填位置。本册映射保存核对过的印刷页、物理页、例号与归属。

[题型运行器与恢复约定](../../plugins/mathmap/question-type-graph/README.md) · [切分、答案匹配与补解技能](../../plugins/mathmap/question-type-graph/skills/) · [协作任务依赖](../../plugins/mathmap/mathmap-pipeline-orchestrator/scripts/plan_processing.py) · [总结型教辅契约](../../plugins/mathmap/mathmap-pipeline-orchestrator/skills/mathmap-pipeline-orchestration/references/new-book-workflow.md)
