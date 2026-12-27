# MathMap 总控 · 新书审核、九阶段状态与恢复

[返回总图](README.md) · `mathmap-pipeline-orchestrator`

### 从一本新书确定执行范围

```mermaid
flowchart TB
    A["多点抽样封面、目录与中段代表页\n三通道取证：学科 / 知识点 / 题目与辅助点拨"] --> B{"有可提取正文，且学科、知识点类型\n与题目组织均高置信无冲突？"}
    B -->|无文本层、学科冲突或体裁模糊| C["挂起 review-required（空任务图）\n总控 LLM 读封面/目录/代表页并落盘 triage-decision.json"]
    C --> D["start 绑定来源、目标、学科、细分体裁与工具版本"]
    B -->|高置信自动直判| D
    D --> E["prepare-pilot 截首个完整章或首份完整试卷"]
    E --> F["按已审系列模板或通用原型试切；核对栏目、边界与题解归属"]
    D -.显式选用 book-cardification 并传入 processing-plan.-> BC["MinerU 云端选页或离线结果 → 按书型对块 ID 分组 → 本地校验卡片包"]
    F --> G["prepare-adapter 记录本册覆盖与差异"]
    G --> V["先看分类计数和代表位置，按组 ID 读取局部证据"]
    V -->|同类栏目| R["一个角色判断，回放组内所有成员并检查组外影响"]
    R -->|仍有差异| V
    V -->|吞题、漏题或错归属| F
    R -->|通过| H{"submit-review pilot · 用户批准首章？"}
    V -->|已核对| H
    H -->|需修订| F
    H -->|批准| I["使用本册 adapter 切全书，保留试切包"]
    I --> J{"submit-review full · 用户批准全书产物及入库？"}
    J -->|需修订| I
    J -->|批准| K["登记全书批准，按书型交付或进入后续入库"]
    K --> L["提炼可移植系列规则，保存到目标库 .mathmap-series"]
```

PDF 试切按物理页，Markdown 按行，DOCX 按段落。已审模板命中也要展示本册试切证据。本册页码、忽略范围和批准状态保留在本册。已有预切包沿用包审核入口。[新书执行协议](../../plugins/mathmap/mathmap-pipeline-orchestrator/skills/mathmap-pipeline-orchestration/references/new-book-workflow.md)

### 完整入库与独立交付路径

```mermaid
flowchart TB
    S0["S0 三维分流（5学科 × 知识点总结/讲解/无 × 例题与按题型/按章节/整卷）\n冲突或无正文挂起 review-required 待 triage-decision.json 绑定"] --> route{"交付路线"}
    route -->|教材、专著、纯总结手册、题型/章节习题库或4类混合教辅| S1["S1 派给对应切分 agent（按总结/讲解与题型/章节策略），收齐分片和报告"]
    route -->|试卷| EX["解析试卷 → 独立试卷审计 → 交付原子题库"]
    S1 --> G1{"S2 · Gate 1 切分、来源边界与可选单源画布"}
    G1 -->|不合格| R["指定责任、缺陷、范围与重验条件"]
    R -->|上游缺陷| S1
    G1 -->|题型或要求映射| MAP["题型清单对知识点清单，呈交映射并等待批准"]
    G1 -->|合格且无需映射| S3["S3 Linker 预检、入库、复跑"]
    MAP -->|已批准| S3
    S3 --> G2{"S4 · Gate 2 正文保真、台账、幂等与适用的总图"}
    G2 -->|发现上游切分缺陷| R
    G2 -->|入库缺陷| S3
    G2 -->|通过| S5["S5 Curator 修正文档、规范属性并同步反链"]
    S5 --> G3{"S6 · Gate 3 终审当前金库"}
    G3 -->|治理缺陷| S5
    G3 -->|通过| CAT["同步知识点清单，交付评分与溯源"]
    CAT -->|local_only| LOCAL["本地完成"]
    CAT -->|适用| S7{"S7 用户启用排版？"}
    S7 -->|是| B["美化、备份及 Gate 4 回验"]
    S7 -->|跳过| S8{"S8 用户选择记录并上传？"}
    B -->|通过| S8
    S8 -->|是| PUB["成果与工作记录一次提交推送，核验远程"]
    S8 -->|暂不上传| LOCAL
```

| 执行点 | 证据与行为 |
| --- | --- |
| 学科与体裁 | 5 学科（数学/物理/化学/生物/综合）分离核心专属词与数学工具词防污染，按词种多样性防单题跨学科干扰；体裁按「知识点（讲解性/总结性/无；辅助点拨不升格）× 题目（例题 + 按题型/按章节/整卷/无）」细分为教材、专著、纯总结手册（禁画布与知识串联）、4 类混合教辅、2 类习题库与单份试卷。冲突或无正文挂起 `review-required` 交总控 LLM 读代表页后写入绑定 `source_sha256` 的 `triage-decision.json` |
| 门禁与打回 | Gate 1 抽查切分和上游报告；Gate 2、3 恢复时重新读目标金库。终审评分线为 95/100，同时处理阻塞项。单书配置或局部切分错误可定向返工，默认上限三轮；公共能力缺口按 Tier 2 提交带回归结果的适配提案 |
| 作用范围 | full-import 与 reimport-migration 使用 S0–S6 核心阶段。chapter-repair 与 canvas-refresh 状态模式只激活 S5、S6 核心阶段。画布创建、迁移与治理的职责仍按插件契约分配 |
| 交付 | 教材知识清单包含体系、正课、拓展小结、题型挂载和 KID 反查。标准试卷任务图在独立审计处终止。数学发布选择绑定目标和范围；远程核验失败保留本地提交供重试 |

### 中断、审核等待与工具更新

```mermaid
flowchart LR
    A["resume 读取运行锁与步骤证据"] --> B{"当前步骤状态"}
    B -->|证据有效| C["复用可缓存的机械产物"]
    B -->|缺审核或授权| D["返回所需文件或批准范围"]
    B -->|待执行| E["执行登记的 argv，写日志、产物和结果"]
    E -->|失败或超时| F["检查日志及部分写入，再显式 retry"]
    E -->|通过| G["推进适用的任务与阶段"]
    E -.教材切分 API 回执.-> U["usage 按请求去重，汇总各阶段输入、缓存和输出"]
    C --> G
    D -->|补齐后恢复| A
    B -->|工具版本已变| H["审核影响后 rebase-tools，从受影响阶段重验"]
    H --> A
```

阶段或单个任务可按已核对的影响范围失效。来源或目标变化需建立新的绑定。耗时和日志在运行目录，模型用量以登记的实际 usage 为准。[任务图与路由实现](../../plugins/mathmap/mathmap-pipeline-orchestrator/scripts/plan_processing.py) · [运行器](../../plugins/mathmap/mathmap-pipeline-orchestrator/scripts/pipeline_runner.py) · [状态与返工](../../plugins/mathmap/mathmap-pipeline-orchestrator/scripts/pipeline_state.py) · [质量门禁](../../plugins/mathmap/mathmap-pipeline-orchestrator/scripts/quality_gate.py)
