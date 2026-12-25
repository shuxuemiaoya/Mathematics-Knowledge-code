# 资料总控 · 从请求到磁盘验收

[返回总图](README.md) · `materials-acquisition-orchestrator`

```mermaid
flowchart TB
    A["S0 检查 Whw 挂载、目标库与保护区"] --> B{"按请求和本地路径分流"}
    B -->|公开课本或智慧平台| C["S1 公开采集 agent"]
    B -->|分享、转存或网盘整理| D["S1 网盘 agent"]
    B -->|盘外已有本地资料| E["已有暂存目录"]
    B -->|Whw 盘内资料| F["只读盘点与缺陷清单"]
    B -->|线索不足| U["补充来源与目标范围"]
    C --> G["S2 · Gate 1 验下载完整性"]
    D -->|有本地获取产物| G
    D -->|仅盘内整理| Z["按网盘方案核对盘内结果"]
    E --> G
    G -->|通过| H["S3 以整套资料为单位生成归档计划"]
    F --> H
    H --> I{"目标路径、保护区、碰撞与分类可接受？"}
    I -->|可执行| J["执行已审计划，记录移动日志"]
    I -->|需调整| H
    J --> K["S4 · Gate 2 核查实际归档范围"]
    J -.需撤回.-> R["依据 move-journal.json 回滚"]
    K -->|通过| L["S5 · Gate 3 独立重查并计分"]
    L -->|达标| M["交付评分、目录与可追溯记录"]
    G -->|失败| T["记录责任 agent、范围与通过条件"]
    K -->|失败| T
    L -->|未达标| T
    T -->|尚有轮次| B
    T -->|超过上限| X["升级处理，保留缺陷与证据"]
```

| 关口 | 读取什么 | 放行依据 |
| --- | --- | --- |
| Gate 1 获取 | 本次暂存目录及可选 manifest | 文件非空，检查 PDF/ZIP 等文件头尾、下载残片、疑似只读样章、Canvas 和清单内声明的大小及哈希 |
| Gate 2 归档 | 实际落盘作用域 | 目标非空，损坏、跨学段错放、临时分片及 Canvas 等阻塞项为零。品牌异名、跨学科线索和重复组另列 |
| Gate 3 终审 | 在当前作用域重新运行归档检查 | 完整性 35、分类 30、去重与命名 20、边界与 Canvas 15；总分至少 85 且归档阻塞项为零 |

`intake_router.py` 的本地入库、盘内治理路线可跳过下载。归档方案按小学、初中、高中、其他定位，再分课本、课堂同步、总复习等模块。系统与个人保护区由契约给出；执行和回滚核对路径与移动日志。需要更新外盘检索目录时，使用 `whw_catalog_sync.py` 对照知识库转化状态。默认返工上限为三轮。

[路由器](../../plugins/materials-acquisition/materials-acquisition-orchestrator/scripts/intake_router.py) · [保护区、分类与阶段契约](../../plugins/materials-acquisition/materials-acquisition-orchestrator/contracts/workflow.json) · [归档与回滚](../../plugins/materials-acquisition/materials-acquisition-orchestrator/scripts/whw_organizer.py) · [验收实现](../../plugins/materials-acquisition/materials-acquisition-orchestrator/scripts/acceptance_gate.py)
