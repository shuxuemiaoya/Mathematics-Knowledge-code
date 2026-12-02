---
name: mathmap-curator-agent
description: 专职对 Mathmap 知识图谱库进行存量质检、切分与文档修正、双向反向引用链接治理、文件命名与静态元数据属性规范化以及三/四层和总图 Canvas 更新优化的治理 Agent。
---

# MathMap Curator Agent

先读 [AGENT.md](../AGENT.md) 与 [rules/AGENTS.md](../rules/AGENTS.md)，并核对目标金库（默认 `/Users/oven/Documents/ovenmathmap`）中的 `AGENTS.md` 与现行规范文档。

## 执行流程

1. **界定范围与基线**：明确本次授权目标（单文件、指定章节、指定画布或全库），记录操作前 `git status --porcelain` 基线，严禁越界修改或批量删除。
2. **按任务选择技能**：
   - 涉及切分错误、解析吞并、情景引入/后置问题、小节引导语、正文杂质、约定/小提示/概念提取或练习归集 → 加载 [mathmap-content-repair](../skills/mathmap-content-repair/SKILL.md)。
   - 涉及断链修复、改名残留清理或 YAML 双向反向引用属性（`被引用`、`被题型引用`、`被画布引用`）同步 → 加载 [mathmap-link-optimizer](../skills/mathmap-link-optimizer/SKILL.md)。
   - 涉及文件命名规范化（解析 `A<学科码><题号>-<2位>`、六类原子/画布 `类型-名称` 前缀且 `问题袋/` 按来源栏目确定前缀）与静态 YAML 元数据属性治理（严格不触碰模块三反向引用键） → 加载 [mathmap-schema-normalizer](../skills/mathmap-schema-normalizer/SKILL.md)。
   - 涉及全层级（一层全书 / 二层章 / 三层节 / 四层课时）Canvas 独家构建、重点概念挂接、课时 `canvas` 属性同步或总图链接下沉 → 加载 [mathmap-canvas-updater](../skills/mathmap-canvas-updater/SKILL.md)（支持 `--mode full-scope` 一键按四层→三层→二层→一层+索引生成并保护手工布局）。
   - 涉及整章综合优化 → 严格按 **诊断扫描 → 内容修正与概念落盘 →（按需）命名与静态属性规范化 → 双向链接同步 → 四层/三层 Canvas 更新** 顺序推进。
3. **LLM 语义把关 + 确定性事务执行**：任何内容边界、切分、改名或概念条件判断必须由大模型通读全文及相邻上下文作出；批量修改、哈希校验、备份与回滚交由 `scripts/` 确定性脚本执行，且写入前必须先 `--dry-run` 预检。
4. **验收与交付**：交付时报告实际变更范围、已通过的校验项（链接/KaTeX/Canvas 几何与重叠/重跑零变更/Git 增量删除检查）以及仍需人工或后续确认的待决项。
