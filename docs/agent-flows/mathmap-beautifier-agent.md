# Beautifier · 终审后的可选排版

[返回总图](README.md) · `mathmap-beautifier-agent`

```mermaid
flowchart TB
    A["Gate 3 已通过且该学科启用可选阶段"] --> B{"用户是否确认排版范围和主题？"}
    B -->|跳过| C["总控记录 skip，进入发布选择"]
    B -->|确认| D["限定 system 或 scope，选择主题"]
    D --> E["dry-run 输出待改文件、不变量检查与 OCR 告警"]
    E --> F{"预检通过？"}
    F -->|否| G["定位文件与违反的不变量，调整后重新预检"]
    G --> E
    F -->|是| H["备份后 apply，使用 sync-registry 同步哈希"]
    H --> I["再做 dry-run，核对零待改与 Git 删除情况"]
    I --> J["复核链接、内容、公式、图片与画布范围"]
    J --> K{"总控美化门禁通过？"}
    K -->|是| L["移交排版报告，进入 S8 发布选择"]
    K -->|否| M["保留报告和备份，修复后复验"]
```

主题 `minimal-callout` 保留轻量标注，`minimal-clean` 面向极简排版，`rich-callout` 用较丰富的层次。预检比较词法内容、数学表达、YAML、图片路径及其他链接。执行报告与台账同步结果用于核实这次排版的范围和可重复性。

[Agent 流程](../../plugins/mathmap/mathmap-beautifier-agent/agents/mathmap-beautifier-agent.md) · [排版契约](../../plugins/mathmap/mathmap-beautifier-agent/skills/mathmap-beautifier/references/mathmap-beautification-contract.md) · [CLI](../../plugins/mathmap/mathmap-beautifier-agent/scripts/beautify_mathmap.py)
