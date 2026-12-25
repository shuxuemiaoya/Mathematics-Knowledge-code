# 网盘资料整理 · 分享转存、盘内归位与本地交付

[返回总图](README.md) · 插件 `pan-materials-organizer`，调度名 `pan-materials-agent`

```mermaid
flowchart TB
    A{"输入来源"}
    A -->|群聊文本或邮件导出| B["QQ 收件脚本提取链接与提取码"]
    B --> C["按分享 ID 去重，转存夸克未分类并登记结果"]
    A -->|百度或夸克分享| D["识别平台，读取分享条目，确定整套资料"]
    D --> E["按请求转存到目标目录"]
    A -->|盘内已有资料| F["列出原路径与目录树"]
    C --> F
    E -.需要归位.-> F
    F --> G{"学段、学科、内容类型是否明确？"}
    G -->|不确定| H["保留原位，在待处理清单记录原因"]
    G -->|可分类| I["预检目标目录、文件名与整套归属"]
    I --> J["审核方案后按平台执行，回读目录核对"]
    J --> K["更新盘内树和归档清单"]
    E -.需要下载.-> L["选择直连或 Aria2 拉取到本地"]
    J -.需要下载.-> L
    L --> M["核对下载产物与暂存清单，交获取验收"]
```

| 场景 | 使用的入口 | 检查点 |
| --- | --- | --- |
| 夸克盘内整理 | `quark-pan-organizer` 配合 `quarkclouddrive` | 判断品牌、学段与模块，先看提案，核对整套文件的父子归属 |
| 百度盘整理 | `baidu-pan-organizer` | 按百度目录及命名规则处理分享、目录与目标位置 |
| 拉到本机 | `pan-materials-downloader` | 选择可用下载方式，确认预期文件完整，再交外盘流程 |
| 批量处理夸克「未分类」 | `scripts/quark_intake` | 扫描树 → 分类预检 → 审核 → apply → 重建清单。文档范围外、多学科或无法判定的条目保留在剩余明细 |
| 群聊链接收件 | `scripts/qq_quark_inbox` | 可先 scan 或 dry-run；成功记录、历史与报告落在本机工作目录 |

[网盘 agent 与技能](../../plugins/materials-acquisition/pan-materials-organizer/) · [QQ 收件流程](../../scripts/qq_quark_inbox/README.md) · [未分类入库流水线](../../scripts/quark_intake/README.md)
