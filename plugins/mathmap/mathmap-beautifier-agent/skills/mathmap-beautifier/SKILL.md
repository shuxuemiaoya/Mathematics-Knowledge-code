---
name: mathmap-beautifier
description: Optional Markdown typography, side-by-side layouts for consecutive images, and Callout themes for Mathmap vaults (disabled by default; run only upon user confirmation after Gate 3 passes). Supports minimal-callout, minimal-clean, and rich-callout themes with strict token, link, image, YAML, KaTeX, and registry-sync safeguards.
---

# MathMap Beautifier

为已完成入库与治理的 `Mathmap` 知识图谱原子笔记提供**可选的**排版优化与视觉美化能力（默认关闭，仅在 Gate 3 验收通过并经用户确认后执行）。

## 参考契约
- [Mathmap 排版美化与不变量契约](references/mathmap-beautification-contract.md)

## 三套可选主题 (`--theme`)
1. **`minimal-callout`（默认推荐 · 轻量 Callout 主题）**：
   - 修复 MinerU OCR 公式空格数字（如 `$1 0 < x < 2 0$` → `$10 < x < 20$`）、`\tag{n}` 小问、挤行 `(1)(2)` 分段、`A/B/C/D` 选项、真脚注与 Obsidian 原生图片/图注间距；
   - `知识点/`、`问题袋/` 等正文中的思考/提示/归纳块采用单层轻量 Callout，且在正式定义前自动闭合；
   - `习题/Q*.md` 保持纯文本顶层题干 + 末尾 `![](解析/A*.md)` 嵌入；`习题/解析/A*.md` 保留外层 `> [!faq]- <来源名>` 折叠块并优化内部推理空行与 `**分析：**`/`**解：**` 排版；
   - `概念或公式/重点/重点-*.md` 严格保持单行精炼结论或单条公式（不包 Callout）。
2. **`minimal-clean`（极简纯净主题 · 无新增 Callout）**：
   - 全部 OCR 公式/小问/选项/图片/脚注排版优化，正文使用粗体标签（`**分析：**`、`**解：**`、`**证明：**`、`**结论：**`），不新增任何 Callout 框（仅保留 `习题/解析/` 既有的 `> [!faq]-` 契约框）。
3. **`rich-callout`（经典双层主题）**：
   - 保留完整 OCR 与题干排版优化，思考/探究块使用双层嵌套 Callout 呈现。

## 连续多图并排（按需）

当用户需要并排展示，且能从原图、题干或解析确认两张及以上的连续图片属于同一图组时，按下列方法整理已授权的笔记。三套主题均可采用此手工排版，完成后用美化脚本复检。遇到正文段落、公式或另一组图时，结束当前图组。

1. 按原图顺序排列，核对每条图注指向哪张图。无单独图注的图片在对应格留空，已有总图号或总图注保留在最后一行图片下方。
2. 每行使用一个 Obsidian 原生 Markdown 表格，图片占第一行，图注占下一行，分隔符用 `:---:` 让各列居中。根据图片和阅读区宽度安排列数，一般每行两到三张。多行表格用空行隔开，末行按实际张数写列，落单的图片可保留独立图片块。
3. 用 `![替代文本\|宽度](原相对路径)` 设置宽度，表格内的竖线须转义。以同一目标高度计算各图宽度（`宽度 = round(原图宽度 × 目标高度 / 原图高度)`），可从约 200 px 试排，再根据图中文字的可读性调整。
4. 检查图注与图片的配对、附件目标和原有解析嵌入。核对正文词法及数学 Token 时，可将每个表格按列展开为图片及其图注，再依照原有契约比较。对目标笔记复跑 dry-run，确认再次执行时产生 0 项改动。

五张图分成三列和两列的示例，首图只有替代文本，整组共用一个总图号。

```markdown
| ![实物照\|145](attachments/photo.jpg) | ![示意图一\|174](attachments/diagram-1.jpg) | ![示意图二\|110](attachments/diagram-2.jpg) |
| :---: | :---: | :---: |
|  | **(1)** | **(2)** |

| ![示意图三\|150](attachments/diagram-3.jpg) | ![示意图四\|160](attachments/diagram-4.jpg) |
| :---: | :---: |
| **(3)** | **(4)** |

**图3.3-3**
```

## 标准命令

```bash
# 1. 只读预检（默认 dry-run）
python3 scripts/beautify_mathmap.py <vault> \
  --system "人教A-必修第一册" \
  --theme minimal-callout \
  --report <run_dir>/beautify-dryrun.json

# 2. 事务落盘 + 备份回滚 + 台账哈希同步
python3 scripts/beautify_mathmap.py <vault> \
  --system "人教A-必修第一册" \
  --theme minimal-callout \
  --apply \
  --backup <run_dir>/beautify-backup \
  --sync-registry \
  --report <run_dir>/beautify-apply.json

# 3. 幂等复检（应返回 changed_files: 0）
python3 scripts/beautify_mathmap.py <vault> \
  --system "人教A-必修第一册" \
  --theme minimal-callout

# 4. 仅审计不修改
python3 scripts/beautify_mathmap.py <vault> --system "人教A-必修第一册" --audit-only
```
