# 电子课本数据源与 GitHub 开源参考架构

本参考文档总结了 `textbook-downloader` 技能在设计时重点调研与借鉴的四个主流 GitHub 开源项目、三大数据源接口协议，以及工程落地的边界规范。

---

## 1. GitHub 开源参考项目对照

| 项目 | 仓库地址 | 核心特色与本技能借鉴点 |
| :--- | :--- | :--- |
| **ChinaTextbook** | `https://github.com/TapXWorld/ChinaTextbook` | 覆盖最广的公益 PDF 教材仓（小初高、五•四学制、大学、多版本）。借鉴其**目录层级模型**及对超过单文件上限的 **`.pdf.1` / `.pdf.2` 二进制分卷自动识别与无缝合并**能力。 |
| **tchMaterial-parser** | `https://github.com/happycola233/tchMaterial-parser` | 国家中小学智慧教育平台电子课本标杆解析器。借鉴其 **`tch_material_tag.json` + `data_version.json` 公共目录树解析**、**`details/{id}.json` 资源解析**、按 `zxxxd/zxxxk/zxxbb` 分类落盘以及用户自备 `X-ND-AUTH` Access Token 机制。 |
| **China-Textbook-New** | `https://github.com/NBrangerF/China-Textbook-New` | 2022 课标修订版 1–9 年级电子教材库（与国家平台核对）。借鉴其**结构化 `catalog.json` 元数据索引**与 **`sha256` 强完整性校验**设计。 |
| **textbook-library** | `https://github.com/pengboyjak/textbook-library` | 面向 AI Agent 设计的 K12 教材库 Skill。借鉴其**五级标签维度（`zxxxd`/`zxxxk`/`zxxbb`/`zxxnj`/`zxxcc`）**、**渐进式披露（Progressive Disclosure）文档结构**与 CLI 子命令设计。 |

> **安全取舍说明**：我们刻意**不引入**任何依赖自动化滑块/验证码破解或反风控绕过的第三方抓取实现（如某些站点专属破解工具），以确保本技能 100% 遵守合法合规与访问控制边界。

---

## 2. 三大数据源协议与细节

### 2.1 `chinatextbook`（`TapXWorld/ChinaTextbook`）
- **目录探测接口**：
  - GitHub Contents API：`https://api.github.com/repos/TapXWorld/ChinaTextbook/contents/<path>?ref=master`
  - 顶层目录包括：`小学`、`小学（五•四学制）`、`初中`、`初中（五•四学制）`、`高中`、`大学`
  - 典型层级：`<学段>/<学科>/<版本>/<书名>.pdf`（部分学科如高中语文/某些特殊目录可能直接位于 `<学段>/<学科>/` 下，脚本已做自适应递归扫描）
- **分卷规则**：
  - 体积较大的 PDF 会被按顺序切分为 `<书名>.pdf.1`、`<书名>.pdf.2`、...
  - 合并方式为严格按序号二进制拼接，随后校验合并后总字节数等于各分卷字节之和，并验证 `%PDF-` 与 `%%EOF`。
- **限流与加速**：
  - 未登录 GitHub API 限制为 60 次/小时；设置环境变量 `GITHUB_TOKEN` 可提升至 5,000 次/小时。
  - 若 `raw.githubusercontent.com` 访问较慢，可通过 `--mirror` 或 `GITHUB_RAW_MIRROR` 传入加速前缀（例如 `https://gh-proxy.com/`）。

### 2.2 `chinatextbook-new`（`NBrangerF/China-Textbook-New`）
- **目录索引直链**：
  - `https://raw.githubusercontent.com/NBrangerF/China-Textbook-New/main/catalog.json`
- **关键字段**：
  - `path`：仓库内相对路径，如 `小学/数学/人教版/数学一年级上册·人教版.pdf`
  - `stage`（学段）、`subject`（学科）、`grade`（整数年级 `1`–`9`）、`volume`（`上册`/`下册`/`全一册`）、`edition`（版本）、`status`（如 `2022 课标修订版`）、`pages`（页数）、`bytes`（精确字节数）、`sha256`（精确哈希）
- **校验强度**：下载完成后同时验证字节数、SHA256 与 PDF 头尾标记。

### 2.3 `smartedu`（国家中小学智慧教育平台 `basic.smartedu.cn`）
- **公共目录元数据接口（免登录）**：
  - 标签层级：`https://s-file-1.ykt.cbern.com.cn/zxx/ndrs/tags/tch_material_tag.json`
  - 分片版本清单：`https://s-file-1.ykt.cbern.com.cn/zxx/ndrs/resources/tch_material/version/data_version.json`
  - 资源详情：`https://s-file-1.ykt.cbern.com.cn/zxx/ndrs/resources/tch_material/details/<contentId>.json`
- **五级标签维度 (`tag_list`)**：
  - `zxxxd`：学段（小学 / 初中 / 高中 / 特殊教育 等）
  - `zxxxk`：学科（语文 / 数学 / 英语 / 物理 / 化学 等）
  - `zxxbb`：版本（人教版 / 人教A版 / 北师大版 / 苏教版 / 统编版 等）
  - `zxxnj`：年级（一年级 ~ 九年级 / 必修 / 选择性必修 等）
  - `zxxcc`：册次（上册 / 下册 / 全一册 等）
- **缓存策略**：
  - 全量目录首次拉取后自动缓存至 `~/.cache/textbook-downloader/smartedu_catalog.json`（默认有效期 24 小时，可用 `--refresh-cache` 强制刷新）。
- **Access Token 说明（可选，合规鉴权）**：
  - 当下载 `r1-ndr-private.ykt.cbern.com.cn` 托管的 PDF 且平台返回 `401`/`403` 时，用户可在浏览器登录 `basic.smartedu.cn` 后从本地存储获取本人合法的 `Access Token`，通过 `--token` 或环境变量 `SMARTEDU_ACCESS_TOKEN` 传入，脚本会构造标准头：
    `X-ND-AUTH: MAC id="<token>",nonce="0",mac="0"`。
  - 若无 Token，建议直接使用 `chinatextbook` 或 `chinatextbook-new` 数据源获取公开 PDF。

---

## 3. 归档目录与 `manifest.json` 契约

### 目录布局
- `--layout structured`（默认）：
  ```text
  <output>/
  ├── manifest.json
  └── <学段>/
      └── <学科>/
          └── <版本>/
              ├── 义务教育教科书·数学一年级上册.pdf
              └── ...
  ```
- `--layout flat`：
  ```text
  <output>/
  ├── manifest.json
  ├── 义务教育教科书·数学一年级上册.pdf
  └── ...
  ```

### `manifest.json` 字段
```json
{
  "schema_version": "1.0",
  "generated_at": "2026-12-08T01:40:00Z",
  "source": "chinatextbook",
  "output_dir": "/path/to/output",
  "layout": "structured",
  "summary": {
    "total": 12,
    "downloaded": 12,
    "skipped": 0,
    "failed": 0,
    "total_bytes": 610583254
  },
  "books": [
    {
      "id": "chinatextbook:小学/数学/北师大版/义务教育教科书·数学二年级上册.pdf",
      "source": "chinatextbook",
      "title": "义务教育教科书·数学二年级上册",
      "stage": "小学",
      "subject": "数学",
      "edition": "北师大版",
      "grade": "二年级",
      "volume": "上册",
      "status": "downloaded",
      "merged_parts": 2,
      "relative_path": "小学/数学/北师大版/义务教育教科书·数学二年级上册.pdf",
      "bytes": 53246067,
      "sha256": "...",
      "verified": true
    }
  ]
}
```
