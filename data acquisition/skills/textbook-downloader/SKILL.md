---
name: textbook-downloader
description: >-
  多源中小学与大学电子课本（PDF）检索、批量下载、分卷自动合并与完整性校验技能。
  参考 GitHub 开源项目 ChinaTextbook、tchMaterial-parser、China-Textbook-New 与 textbook-library 设计，
  支持按学段（小学/初中/高中/五•四学制/大学）、学科、出版社版本（人教版、北师大版、苏教版、统编版等）、
  年级与册次进行跨源检索与标准化归档，也支持国家中小学智慧教育平台（basic.smartedu.cn）目录查询与直链下载。
  当用户要求下载、搜索或整理各学段/各版本电子教材、电子课本 PDF 时使用此技能。
---

# Textbook Downloader（多源电子课本检索与批量下载技能）

本 Skill 为 **Data Acquisition** 插件提供标准化的多源电子课本（PDF）检索、批量下载、大文件分卷自动合并、SHA256/PDF 结构完整性校验与层级归档能力。

---

## 1. 支持的数据源（Strategy Pattern）

| 数据源 (`--source`) | 上游来源 | 覆盖范围 | 鉴权要求 | 特色能力 |
| :--- | :--- | :--- | :--- | :--- |
| `chinatextbook`（默认） | `TapXWorld/ChinaTextbook` | 小学、初中、高中、五•四学制、大学（含人教/北师大/苏教/沪教/冀教等数十个版本） | 无需登录（可选 `GITHUB_TOKEN` 提额） | 覆盖最全；自动识别并无缝合并 `.pdf.1` + `.pdf.2` 分卷 |
| `chinatextbook-new` | `NBrangerF/China-Textbook-New` | 义务教育 1–9 年级 2022 课标修订版（与国家平台核对，含 `catalog.json`） | 无需登录 | 自带每册 `sha256`、`pages`、`status` 精确校验 |
| `smartedu` | `basic.smartedu.cn` 官方接口 | 国家中小学智慧教育平台全量 2600+ 册电子教材 | 目录查询免登录；部分私有 CDN PDF 需用户自备 `SMARTEDU_ACCESS_TOKEN` | 官方五级标签（学段/学科/版本/年级/册次）检索、支持预览页 URL 与 `contentId` 下载 |
| `auto` | 智能路由 | 含 `basic.smartedu.cn` 链接走 `smartedu`；`--prefer-new` 优先 `chinatextbook-new`，否则默认 `chinatextbook` | 按实际命中源决定 | 一键路由，适合日常 Agent 调度 |

详细数据源架构、GitHub 参考项目与接口协议说明见 [sources_and_references.md](./references/sources_and_references.md)。

---

## 2. 标准执行流程（Agent Runbook）

1. **明确需求范围**：若用户未指定学段、学科、版本或年级范围，先简明确认（例如：小学/初中/高中、数学/语文/英语、人教版/北师大版/苏教版、全套或指定年级册次、保存目录）。
2. **目录探测或检索**：使用 `list` 或 `search` 确认目标版本与匹配书目。
3. **强制预检（`--dry-run`）**：批量下载前先运行 `--dry-run`，确认将下载的册数、预估总大小、是否含分卷及落盘路径。
4. **执行下载与归档**：运行 `download`（自动跳过已存在且通过校验的文件、原子写入、并发下载、分卷自动合并并清理临时分片，生成 `manifest.json`）。
5. **完整性校验与交付**：运行 `verify` 复核目录内全部 PDF 的 `%PDF-` 文件头、`%%EOF` 文件尾、字节大小及 SHA256，最后向用户提供可点击的文件/目录链接清单。

---

## 3. 核心命令速查

主脚本路径：[textbook_downloader.py](./scripts/textbook_downloader.py)

```bash
SCRIPT="skills/textbook-downloader/scripts/textbook_downloader.py"

# 1. 查看支持的数据源与环境状态
python3 "$SCRIPT" sources

# 2. 浏览可用学段 / 学科 / 出版社版本
python3 "$SCRIPT" list --source chinatextbook --stage 小学 --subject 数学

# 3. 检索教材（支持跨源 --source all 与 --json 机器输出）
python3 "$SCRIPT" search --source chinatextbook --stage 小学 --subject 数学 --edition 人教版
python3 "$SCRIPT" search --source chinatextbook-new --stage 小学 --subject 数学 --grade 一年级
python3 "$SCRIPT" search --source smartedu --stage 高中 --subject 数学 --edition 人教A版

# 4. 下载前预检（Dry-Run，不写入任何 PDF）
python3 "$SCRIPT" download \
  --source chinatextbook \
  --stage 小学 --subject 数学 --edition 北师大版 \
  --output "/path/to/output" \
  --dry-run

# 5. 正式批量下载（自动分卷合并 + 断点跳过 + 完整性校验 + 生成 manifest.json）
python3 "$SCRIPT" download \
  --source chinatextbook \
  --stage 小学 --subject 数学 --edition 北师大版 \
  --output "/path/to/output" \
  --layout structured \
  --workers 4

# 6. 按国家智慧教育平台链接或 contentId 下载（若遇 401/403，请通过环境变量或 --token 提供本人 Access Token）
SMARTEDU_ACCESS_TOKEN="<your-token>" python3 "$SCRIPT" download \
  --url "https://basic.smartedu.cn/tchMaterial/detail?contentId=bdc00134-465d-454b-a541-dcd0cec4d86e" \
  --output "/path/to/output"

# 7. 独立校验已下载目录内的全部 PDF（支持配合 manifest.json 做大小与 SHA256 复核）
python3 "$SCRIPT" verify --dir "/path/to/output"
```

### 常用可选参数
- `--layout structured|flat`：`structured`（默认）按 `<output>/<学段>/<学科>/<版本>/<书名>.pdf` 三层归档；`flat` 直接平铺到 `<output>/<书名>.pdf`。
- `--grade <年级>` / `--volume <上册|下册|全一册>` / `--keyword <关键词>`：精准过滤目标册次（自动兼容 `1` 与 `一年级`、`上` 与 `上册`）。
- `--prefer-new`：在 `--source auto` 下优先检索 2022 课标修订版（`chinatextbook-new`），未命中再回退 `chinatextbook`。
- `--mirror <URL前缀>` 或环境变量 `GITHUB_RAW_MIRROR`：为 GitHub raw 下载指定镜像加速前缀。
- `--force`：忽略本地已存在的同名完好 PDF，强制重新下载。
- `--json`：输出结构化 JSON，便于 Agent 或上游流水线解析。

---

## 4. 安全、合规与质量红线

1. **严禁绕过鉴权与验证码**：本技能绝不包含任何验证码破解、账号伪造或未授权绕过逻辑。访问国家智慧教育平台私有存储时，仅接受用户本人合法提供的 `SMARTEDU_ACCESS_TOKEN` / `--token`；未提供时自动提示或引导使用公开镜像源。
2. **严格作用域与原子写入**：仅写入用户显式指定的 `--output` 目录；下载先写入 `.part` 临时文件，经大小、`%PDF-`/`%%EOF` 与 SHA256 校验通过后再原子重命名为 `.pdf`，绝不留存半截损坏文件。
3. **禁止生成 Canvas**：本技能仅产出电子教材 PDF 与 `manifest.json` 审计清单，**严禁生成任何 `.canvas` 文件**。
4. **版权声明**：所有电子教材版权均归原出版社、教育部及国家教材委员会所有，本技能仅限个人学习、教研备课与非营利教育用途。
