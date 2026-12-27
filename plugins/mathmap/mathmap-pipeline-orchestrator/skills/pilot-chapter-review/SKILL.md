---
name: pilot-chapter-review
description: Independently evaluate a pilot-chapter (Chapter 1) book-cardification output from mathematical rigor, category/schema design, flat-vault navigation, exercise usability, and visual-cropping fidelity, then emit structured revision feedback and a machine-readable revision ticket before full-book cardification.
---

# Pilot Chapter Review（第一章试切成果独立评价与反馈修改）

在每本新书完成**第一章试切**（`book-cardification` 产出第一章扁平卡片包、总书页与视觉审计图）之后、**启动全书切分之前**，执行独立的成品质量评价与修改意见闭环——把问题消灭在第一章，并把有共性的结构/属性/提示词经验反哺到切分规则后再切全书。

## 核心原则

1. **只评成品、站在真实读者与知识图谱大库视角**：不只看格式校验 `passed`，更要审查单卡脱离原书后的数学严谨性、检索导航体验、分类边界与自测体验。
2. **评价与生产解耦**：由总控或独立评审角色执行，对照 [五维评审细则](references/review-rubric.md) 逐项取证，产出带精确文件路径与行号的修改意见，再交回 `book-cardification-agent` 定向修订。
3. **区分两类修改去向**：
   - **`pilot_fix`（局部修本章）**：仅单卡漏条件、单处裁剪误差或个别标题修复；
   - **`rule_upgrade`（反哺全书规则）**：书型策略、高频栏目升格、YAML 属性规范、导航模板或 VLM 提示词的共性改进——必须先升级规则并重建第一章复验通过，再放行全书切分。

## 标准四步闭环

### Step 1 · 确定性预检与高风险候选抽样
对第一章试切输出目录运行预检脚本，自动生成送审底稿 `pilot-review-dossier.json` / `.md`：

```bash
python3 scripts/pilot_review.py scan \
  --book-dir "<第一章试切输出目录>" \
  --out "<run_dir>/pilot-review-dossier.json"
```

脚本自动扫描：
- 各类卡片统计与高频 `原栏目`（发现尚未升格的高频特色栏目，如「深度剖析」）；
- `知识图谱/` 是否仅有图片而缺少可点击文字导航链；
- `知识点/` 是否笼统使用单一 `知识属性`、是否缺失 `所属小节` 上下文回链；
- `习题/` 是否缺失可读 `title`、`习题/解析/` 折叠栏标题是否只写书名；
- 文件名/标题符号丢失风险（如星号被剥离导致 `N` 与 `N*` 区分丢失、`%20` 空格）；
- **高风险数学前提候选卡清单**（命中 `最值`/`最小值`/`最大值`/`否定`/`子集个数`/`正难则反`/`等价于`/`充要` 等关键词的卡片路径），精准指导下一步深度审读。

### Step 2 · 深度语义评价与视觉审计图抽检（LLM 独立审读）
依据 `pilot-review-dossier.md` 与 [review-rubric.md](references/review-rubric.md)，逐项人工/LLM 复核：
1. **数学前提与边界自洽（高优先级）**：通读高风险候选卡正文，核查单卡脱离原书上下文是否丢失成立条件（如最值可达性、$B \subseteq A$、分母非零、命题否定范围精确性）。
2. **分类边界与属性设计**：核对 `知识点` 的 `知识属性`（概念/性质/公式/方法）、`二次理解`（解释“为什么”）vs `小提示`（做题时“检查哪一步”）边界、`原栏目` 与用途字段是否分离、是否需要为本书特色内容新增开放分类。
3. **扁平目录后的导航体验**：核对章首页复习入口、`知识图谱` 图下可点击导航链、`所属小节` 与 `关联卡片` 挂接。
4. **习题/解析自测体验**：核对可读 `title`、折叠栏清晰引导、题干防剧透提示、多小问对比结构。
5. **视觉裁剪与跨页缝合**：抽检 `_cardification/audit-pages/` 代表页审计图，确认零漏切、零吞并、插图无截断。

### Step 3 · 生成结构化反馈报告与返修工单
将审定的评价结论写成 `pilot-review-feedback.json`（schema `pilot-review-feedback/v1`），调用脚本校验并生成面向用户的可读评审报告与面向 `book-cardification-agent` 的可执行返修单：

```bash
python3 scripts/pilot_review.py emit-feedback \
  --dossier "<run_dir>/pilot-review-dossier.json" \
  --feedback "<run_dir>/pilot-review-feedback.json" \
  --out-dir "<run_dir>/pilot-review"
```

输出产物：
- `<run_dir>/pilot-review/pilot-review-report.md`：按高/中/低优先级呈报问题、精确文件定位、修改方案与规则反哺建议，交用户确认。
- `<run_dir>/pilot-review/pilot-revision-ticket.json`：含 `verdict`（`approve_for_full_book` / `revise_pilot_only` / `upgrade_rules_and_rebuild_pilot`）、每条缺陷的 `action_scope`（`pilot_fix` / `rule_upgrade`）、具体修改动作与验收条件。

### Step 4 · 闭环修订与全书放行门禁
- `verdict == "revise_pilot_only"`：派回 `book-cardification-agent` 定向修本章并重跑 `validate_cards.py` + 本技能复评；
- `verdict == "upgrade_rules_and_rebuild_pilot"`：获用户确认后先同步更新 `book-cardification`（及必要时 `Mathmap` 规范，由 `repo-master-orchestrator` 联动检查），重建第一章复验通过；
- `verdict == "approve_for_full_book"`（且无未关闭高优先级缺陷）：经用户明确批准后，正式放行全书其余章节切分！
