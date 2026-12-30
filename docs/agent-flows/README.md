# Agent 流程结构图

从手头的资料选入口。实线表示这一条路线的处理或交接，虚线表示可选使用或另起任务。菱形标出需要作判断的地方。每个分图都链接到本仓库实际使用的脚本、技能或契约。可用 GitHub 或 Obsidian 阅读视图查看 Mermaid 图。

```mermaid
flowchart TB
    master["仓库级总控 · repo-master-orchestrator\n统一接管、跨总控调度、全局联动与任务后复盘优化"] --> hold{"要求先不执行、仅优化 agent？"}
    hold -->|是，只读资料、隔离测试| eng
    hold -->|否| request{"手头有什么，想得到什么？"}
    request -->|局部修改、仅优化 agent 或维护流程图| eng["全局影响面扫描 → 联动同步插件/测试 → 流程图门禁 → 自动复盘优化"]
    request -->|教材下载、网盘或磁盘归档| acquisition["资料总控"]
    acquisition -->|公开教材与智慧平台| web["公开资源采集"]
    acquisition -->|百度或夸克| pan["网盘资料整理"]
    acquisition -->|已有文件| local["本地暂存或盘内体检"]
    web --> archive["获取验收 → 可续跑的逐项归档 → 分类验收 → 核对终审报告"]
    pan -->|需要本地交付| archive
    local --> archive
    pan -->|仅整理网盘| cloud["盘内分类、教辅书名核验与清单"]
    archive -.选取归档资料另起知识生产任务.-> plan["MathMap 总控 · 学科与书型"]
    request -->|已有教材、教辅、知识清单、刷题库、专著或试卷| plan
    request -->|扫描页要重排或要印刷版| layout["扫描试卷整理 → Markdown 与印刷 PDF"]
    plan -->|教材、总结清单、混合教辅、刷题库或专著（默认）| cardify["book-cardification v1.3（唯一默认上游）\n内置独立 MinerU 客户端 → recall_signals 召回 → 按 ID 分组试切第一章\n→ pilot-chapter-review 评价 → 批准后切全书（D1–D10 门禁/审计图/开放分类）"]
    cardify --> cv_branch{"book_type == textbook？"}
    cv_branch -->|是（正式教材）| tb_cv["book-canvas-builder 构建单源 L1–L4 Canvas\n（拓展/阅读/小结单元直链 .md 禁建三/四层）"]
    cv_branch -->|否（清单/教辅/题库/专著）| zero_cv["严格扁平卡片 + 严禁 Canvas"]
    plan -->|单份标准试卷（外部 API 优先）| exam["试卷解析 · MinerU Cloud v4 + LLM API（纯标准库 / 零 Canvas）\n→ 独立题库与审计"]
    plan -.已归档 plugins/弃用/（仅历史回放）.-> legacy["plugins/弃用/（旧教材切分 / 题型切分）"]
    plan -->|已有 v2 总结清单目录或清单文件| prepared["绑定 manifest，复核现有全书卡片包和用户审核证据"]
    prepared --> review
    tb_cv --> review["Gate 1 只读复核窗口覆盖、题解双向 ID、D1–D10、视觉审计图\n正式教材同步运行 canvas_audit.py，非教材核验严格零 Canvas"]
    zero_cv --> review
    legacy --> review
    review --> preingest["Stage 2.5 pre_ingest_audit.py 入库前预检\n目录比对 / 习题指纹去重 / 辅助消歧 / 讲解与总结对齐 / 缺失讲解缺口清单 / 虚拟可达性零孤岛预检"]
    preingest --> hold_ingest{"明确要求停留在入库前？"}
    hold_ingest -->|是，交付切分包与入库前预检报告| delivery
    hold_ingest -->|否| confirmed{"对齐与缺口已审、无孤岛，方案和包指纹一致？"}
    confirmed -->|否，修订对齐或重验原包| review
    confirmed -->|是，用户批准最终方案| linker["Linker · import_cardification.py v3 多源共存零篡改入库\n讲解性知识点（含多源讲解） / 总结性知识点 / concept-ownership + article-reviews"]
    linker -->|正式教材含单源 Canvas| fuse["迁移 L1–L4，数学 KnowledgeGraph 写入 canvas/BSBSRJA/\n按组织页顺序生成知识串联总图，逐课核验覆盖"]
    linker -.-> DIRECT_SUMMARY["按库策略校验直接总结与待补清单，不派生重点"]
    fuse --> curator["Gate 2 验收 → Curator 治理（含 使用方法/二次理解/知识图谱 + reachability_audit 零孤岛）→ S6 终审 & 全库比对总清单"]
    linker -->|非教材零 Canvas| curator
    curator -->|Gate 3 通过且适用| choose{"S7 是否启用笔记排版美化？"}
    choose -->|确认范围与主题| beauty["Beautifier · 预检、备份并美化笔记"]
    beauty -->|Gate 4 美化回验通过| release{"S8 是否记录并上传？"}
    choose -->|跳过美化| release
    curator -->|Gate 3 通过 · 仅本地学科| delivery["本地交付"]
    release -->|暂不上传| delivery
    release -->|确认上传| publish["工作记录与成果一次推送"]
    delivery -.任务收尾自动复盘.-> master
    publish -.任务收尾自动复盘.-> master
    eng -.优化闭环与流程图同步.-> master
```

## 按任务找分图

| 手头的任务 | 流程图 | 读完可以定位 |
| --- | --- | --- |
| 统一交付任意任务、局部改动全局联动、维护流程图或全仓自动优化 | [仓库级总控指挥官](repo-master-orchestrator.md) | 顶层路由、跨总控编排、影响面分析、流程图治理与自动复盘 |
| 下载、网盘转存、本地入库或磁盘盘点 | [资料获取总控](materials-acquisition-orchestrator.md) | 五类来源、Stage 0–5、三道验收、回滚和打回 |
| 找某一版课本或下载平台习题 | [公开资源采集](data-acquisition.md) | 两个下载器、分卷合并、清单和本地暂存 |
| 归位百度或夸克资料 | [网盘资料整理](pan-materials-organizer.md) | 分享转存、盘内整理、本地下载、QQ 收件与预检 |
| 从无序扫描件制作可打印的卷面 | [扫描试卷整理](exam-paper-organizer.md) | 排序、强制 OCR、缺答案、图片备份、逐页视觉验收 |
| 默认处理教材、总结清单、混合教辅、刷题库或专著 PDF（v1.3 唯一默认上游） | [PDF 卡片化与教材单源画布](book-cardification.md) | 独立 MinerU、`recall_signals`、D1–D10 门禁、正式教材单源 L1–L4 Canvas、非教材严格零 Canvas |
| 接手新书、续跑、质检或发布 | [MathMap 总控](mathmap-pipeline-orchestrator.md) | 三维分类、首章试切评价（`pilot-chapter-review`）、默认派发 book-cardification、Stage 0–8、独立交付 |
| 已弃用归档（`plugins/弃用/`） | [旧教材切分（已弃用）](弃用/book-llmwiki-chunks-agent.md) · [旧题型切分（已弃用）](弃用/question-type-graph.md) | 仅作历史回放与参考，见 [`plugins/弃用/README.md`](../../plugins/弃用/README.md) |
| 将标准试卷做成可检索题库 | [标准试卷解析](exam-paper-parser.md) | 原卷题号、元数据、独立答案与终点 |
| 将审核后的包写入知识库 | [Linker 入库融合](mathmap-linker-agent.md) | 两类交接包、题型映射、全局编号、单源与总图 |
| 修复库内笔记或链接 | [Curator 存量治理](mathmap-curator-agent.md) | 内容、静态属性、反链三个模块与复验 |
| 对通过终审的一批笔记美化 | [S7 笔记排版美化（Beautifier）](mathmap-beautifier-agent.md) | 启用条件、范围、主题、备份与幂等回验 |

## 资料在哪一层落盘

| 位置 | 写入者与内容 | 后续读者 |
| --- | --- | --- |
| 下载暂存目录 | 下载器保存 PDF、附件及可用的来源清单 | 资料总控 Gate 1 |
| 外盘教研库及文件清单目录 | 资料总控按学段、模块归档并同步目录 | 盘点、检索，或从中指定资料开始新任务 |
| 运行目录与切分暂存区 | MathMap 总控保存状态、批准与门禁证据；切分 agent 保存冻结原文、原子、题目及交接报告 | 审核者、恢复执行器与 Linker |
| 学科目标库与其台账 | Linker 写知识组织、笔记、对应画布与来源登记；Curator 同步规范和引用 | 终审、可选排版与后续增量导入 |
| 试卷输出目录 | 试卷整理器写排版成果；试卷解析器写主笔记、题解与清单 | 分别面向印刷交付和独立题库 |

### 学科配置与仓库外围

数学默认指向 `miaomathmap`。物理、化学、生物、综合学科各有独立目标；锁定为 `local_only` 的任务以本地验收结束。物理可产生实验与模型，化学可产生实验与反应；特有审核与提示由学科配置载入。[学科契约](../../plugins/mathmap/mathmap-pipeline-orchestrator/contracts/subjects.json) · [多学科来源规则](../../plugins/mathmap/MULTI-SUBJECT.md)

网盘收件与入库脚本接到网盘分图。视频的压缩、清单生成与上传可单独运行；文件名清理和链接修复属于仓库维护工具。历史报告、工作日志和 `output/` 用于查证既有交付。[视频同步](../../scripts/cloud-video-sync/README.md) · [维护脚本](../../scripts/maintenance/) · [工作日志](../工作日志.md)

## 随 agent 修改一起维护

修改哪个 agent，就在同一提交更新上表对应分图的 Mermaid 节点、连线、判断或验收条件。改变跨 agent 交接时，同时更新上下游分图和本页总图。新增、改名、删除插件时，同步维护入口与目录。提交检查读取 Git 暂存内容，多插件变更逐个检查；图意与实际代码的对应关系由修改者核对。[仓库维护约定](../../AGENTS.md)
