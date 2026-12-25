# 标准试卷解析 · 从整卷到独立题库

[返回总图](README.md) · `exam-paper-parser`

```mermaid
flowchart TB
    A["卷解合订或分开提供的试卷"] --> B["清理文件名；匿名卷回读卷首标题"]
    B --> C["抽取年份、学校、地区、年级、学期、考试种类"]
    C --> D["取得冻结转写与图片，复用对应来源的 OCR 缓存"]
    D --> E["按大题和印刷题号分节，定位答案总标题"]
    E --> F["清除草稿纸、作答区；难度标记映射为属性"]
    F --> G["题干与答案配对，保护长推导与原图出处"]
    G --> H["分配稳定 QID，写主卷、题目、独立答案与 images"]
    H --> I{"逐卷 audit：元数据、题号、答案和解析完整？"}
    I -->|不合格| J["按问题定位原卷与对应题块，修正再审"]
    I -->|通过| K["交付 exam-paper-manifest 与 final-audit-report"]
```

主卷按原大题分节嵌入题目。每题保存原印刷号、稳定 ID 和来源位置；权威解析落在 `questions/answers/`。选择题须有明确选项，填空题须有数值或表达式等明确答案，实质推导要保留。该路线以独立清单和审计结束，交付目录不生成画布。

[执行入口](../../plugins/mathmap/exam-paper-parser/run.py) · [解析与审计定义](../../plugins/mathmap/exam-paper-parser/agents/exam-paper-parser-agent.md) · [题库目录与字段契约](../../plugins/mathmap/exam-paper-parser/skills/exam-paper-parser/references/output-contract.md)
