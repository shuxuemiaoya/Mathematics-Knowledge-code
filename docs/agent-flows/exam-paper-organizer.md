# 扫描试卷整理 · 从散页到可打印的试卷与解析

[返回总图](README.md) · `exam-paper-organizer`

```mermaid
flowchart TB
    A["确定目录、本批试卷和交付范围"] --> B{"本批有待排序的页图？"}
    B -->|有| C["一次盘点与语义排序，核页数、顺序和视觉结果"]
    C -->|通过| D["对已核对的有序 PDF 强制 MinerU OCR"]
    B -->|无且已有可用 Markdown| F["记录排序与对应转换阶段不适用"]
    D --> E["对照 PDF 复核题号、附件相对路径与哈希"]
    E --> G["冻结来源与附件清单"]
    F --> G
    G --> H{"逐卷是否有权威答案来源？"}
    H -->|有| I["绑定相应答案与来源"]
    H -->|无| J["按仅题目流程补建答案，保留生成来源"]
    I --> K["规范题号及 Markdown 排版，再补全详细解析"]
    J --> K
    G --> L["同一附件目录清洗一次，原相对路径备份与替换"]
    K --> M{"全批待发布试卷及引用图都已通过前置检查？"}
    L --> M
    M -->|缺件或失败| N["阻止渲染，保存已有成果与失败路径"]
    M -->|通过| O["读取同一 pipeline-state.json，按选定模板渲染"]
    O --> P{"逐页检查图像、公式、分页与答案排版"}
    P -->|通过| Q["交付试卷版和解析版 PDF"]
    P -->|失败| R["定位问题页面，修正后重验"]
```

排序与转换是整批共享前置工作，转换必须使用对应已排序 PDF。只要求 Markdown 时可以在相应阶段交付。要渲染整批时，每卷均需合格的排版稿、解析稿，所引用图片均须能在原路径解析且有原图备份；图片清洗可与文字处理并行。屏障通过时视觉状态可以待验，最终发布须由渲染器逐页核实。

[总控技能与输入分支](../../plugins/materials-acquisition/exam-paper-organizer/skills/exam-paper-organizer/SKILL.md) · [发布状态结构](../../plugins/materials-acquisition/exam-paper-organizer/skills/exam-paper-organizer/references/pipeline-state-schema.md) · [状态校验器](../../plugins/materials-acquisition/exam-paper-organizer/skills/exam-paper-organizer/scripts/validate_pipeline_state.py)
