# 公开资料采集 · 选版本、下载与校验

[返回总图](README.md) · 插件 `data-acquisition`，调度名 `data-acquisition-agent`

```mermaid
flowchart TB
    A{"请求要的是哪种资源？"}
    A -->|电子课本| B["列举来源，按学段、学科、版本和册次检索"]
    B --> C["选定候选或直接指定教材 URL"]
    C --> D["预览目标与下载计划"]
    D --> E{"教材资源是否分卷？"}
    E -->|是| F["下载各分片，按序合并"]
    E -->|否| G["下载完整 PDF"]
    F --> H["校验 PDF 完整性，记录大小与 SHA256"]
    G --> H
    H --> I["输出教材文件与 manifest.json"]
    A -->|同步练习或备课| J["识别智慧平台页面与资源类型"]
    J --> K{"选择页面适配器"}
    K -->|备课资料| L["prepare 读取备课目录与附件"]
    K -->|习题资源| M["exercise 读取题库条目"]
    L --> N["按册、章、节等来源层级输出资料"]
    M --> N
    I --> O["交资料总控 Gate 1 检查本次暂存目录"]
    N --> O
    H -->|校验异常| P["定位来源与失败文件，补齐后再验"]
```

电子教材 CLI 提供 `sources / list / search / download / verify`。可选择 ChinaTextbook、China-Textbook-New 或 SmartEdu，保留检索条件便于复核同名不同版教材。智慧平台的网址也可能是电子课本入口；总控依据页面类型和请求选择下载器。同步路径可读取 Safari 当前教材页，具体归档层级与文件名服从对应适配器。

[教材下载器](../../plugins/materials-acquisition/data-acquisition/skills/textbook-downloader/scripts/textbook_downloader.py) · [智慧平台分派](../../plugins/materials-acquisition/data-acquisition/skills/smartedu-downloader/scripts/dispatcher.py) · [使用示例与输出目录](../../plugins/materials-acquisition/data-acquisition/README.md)
