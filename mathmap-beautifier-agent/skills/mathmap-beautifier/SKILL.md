---
name: mathmap-beautifier
description: Optional Markdown typography standardization and Callout theme beautification for Mathmap vaults (disabled by default; run only upon user confirmation after Gate 3 passes). Supports minimal-callout, minimal-clean, and rich-callout themes with strict token, link, image, YAML, KaTeX, and registry-sync safeguards.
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
