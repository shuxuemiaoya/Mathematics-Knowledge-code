# Data Acquisition (教学资料与题库获取系统)

专门用于从国家中小学智慧教育平台 (`basic.smartedu.cn`) 及各大教育资源平台，自动化批量获取教材同步习题、备课资料、试卷并进行标准化层级归档的智能工具与 Agent 系统。

---

## 目录结构

```text
data-acquisition/
├── plugin.json                              # Antigravity 插件配置
├── AGENTS.md                                # Agent 角色与规范
├── README.md                                # 本说明文档
├── agents/
│   └── data-acquisition-agent.md           # Data Acquisition 专职 Agent 定义
├── skills/
│   ├── smartedu-downloader/                # 智慧教育平台备课/习题下载技能
│   │   ├── SKILL.md
│   │   ├── references/
│   │   └── scripts/
│   └── textbook-downloader/                # 多源电子课本 PDF 检索与批量下载技能
│       ├── SKILL.md                         # 技能完整文档
│       ├── references/
│       │   └── sources_and_references.md   # 数据源协议与 GitHub 开源参考说明
│       └── scripts/
│           └── textbook_downloader.py       # 零外部依赖多源检索/下载/分卷合并/校验 CLI
└── tests/
    └── test_textbook_downloader.py         # 单元测试
```

---

## 快速使用

### 1. 多源电子课本 PDF 下载 (`textbook-downloader`)

```bash
# 预检并下载小学人教版 / 北师大版数学全套 12 册（自动合并分卷 + 校验 PDF + 生成 manifest.json）
python3 "skills/textbook-downloader/scripts/textbook_downloader.py" download \
  --source chinatextbook \
  --stage 小学 --subject 数学 --edition 北师大版 \
  --output "/path/to/output" --dry-run

python3 "skills/textbook-downloader/scripts/textbook_downloader.py" download \
  --source chinatextbook \
  --stage 小学 --subject 数学 --edition 北师大版 \
  --output "/path/to/output"

# 校验目录内全部 PDF 完整性
python3 "skills/textbook-downloader/scripts/textbook_downloader.py" verify \
  --dir "/path/to/output"
```

### 2. 智慧教育平台备课/同步习题抓取 (`smartedu-downloader`)

只要在 Safari 浏览器中打开任意教材备课页（如高中数学必修一、必修二等），在终端运行：

```bash
# 默认下载至 ~/Downloads/中小学智慧平台题，自动按三层结构归档
python3 "skills/smartedu-downloader/scripts/fetch_smartedu.py"

# 自定义保存到指定移动硬盘或目录
python3 "skills/smartedu-downloader/scripts/fetch_smartedu.py" \
  --output "/Volumes/Whw/数学妙呀资料/高中/课堂同步/教辅/中小学智慧平台题" \
  --book-prefix "必修一"
```

归档层级结构：
```text
[册名 (如 必修一)]/
└── [大章名称 (如 第一章 集合与常用逻辑用语)]/
    └── [小节名称 (如 1.1 集合的概念)]/
        └── [习题名称]（答案解析）.pdf
```
