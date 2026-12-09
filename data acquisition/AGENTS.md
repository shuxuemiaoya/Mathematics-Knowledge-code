# Data Acquisition Agent 架构与规范

## 1. Agent 角色定义
- **Agent Name**: `data-acquisition-agent`
- **定位**: 专注于 K12 与高等数学教学资源、试卷、课件、同步习题的自动化获取、嗅探与规范化目录归档。

## 2. 目录拓扑规范
所有获取的资料统一遵循三层标准教学结构：
```text
[学段/册名] (如 必修一 / 必修二 / 选修一)
└── [大章序号与名称] (如 第一章 集合与常用逻辑用语)
    └── [小节序号与标题] (如 1.1 集合的概念)
        └── [资料名称] (如 集合的概念（答案解析）.pdf)
```

## 3. 技能列表 (Skills)
- `smartedu-downloader`: 智慧教育平台 (`basic.smartedu.cn`) 教材同步习题、备课课件下载与归档引擎。
- `textbook-downloader`: 多源中小学与大学电子课本（PDF）检索、批量下载、分卷自动合并与完整性校验技能（支持 `TapXWorld/ChinaTextbook`、`NBrangerF/China-Textbook-New` 与 `basic.smartedu.cn` 官方目录）。

## 4. Canvas 生成与资产边界红线
- **非知识点类习题禁止生成 Canvas**：获取的同步练习、单课时测试、课件及配套试卷均属非知识点类文件，**严禁生成任何 `.canvas` 画布**。
- **禁止创建题型占位分组画布**：严禁创建仅包含“单选/填空/问答”等题型空框的占位伪 Canvas。所有抓取的练习资料统一以标准 Markdown 结构呈现。
