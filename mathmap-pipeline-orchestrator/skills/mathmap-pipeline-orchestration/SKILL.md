---
name: mathmap-pipeline-orchestration
description: Orchestrate, audit, reject/rework, and evolve the 5 Mathmap sub-agents (book-llmwiki-chunks-agent, question-type-graph-agent, mathmap-linker-agent, mathmap-curator-agent, and optional opt-in mathmap-beautifier-agent) across Stages 0-8 to deliver Chapter-1/Chapter-2 gold-standard Mathmap knowledge graph outputs with tiered autonomy.
---

# MathMap Pipeline Orchestration

统筹五大专职子 Agent（4 核心 + 1 可选后置排版美化）完成从原始课本/教辅到标杆级 `Mathmap` 知识图谱的端到端交付（Stage 0–8），并在每个关键阶段执行独立门禁验收、定向打回重做与受控子 Agent 适配升级。

## 参考文档

- [对标双标杆量化验收评分细则](references/gold-standard-rubric.md)
- [打回重做与分级自治升级协议](references/rework-and-adaptation-protocol.md)

## 核心脚本入口

```bash
# 1. Stage 0: 文档探查与路由分流
python3 scripts/intake_triage.py <source_path> --out <run_dir>/triage-report.json

# 2. 初始化与推进运行状态机（推荐 run_dir 放在 <vault>/.mathmap-runs/<run-id>，严禁堆积在插件源码仓内）
# --mode 支持 full-import（默认）| reimport-migration | chapter-repair | canvas-refresh
python3 scripts/pipeline_state.py init /Users/oven/Documents/miaomathmap/.mathmap-runs/<run-id> \
  --source <source_path> --route <textbook-knowledge|exercise-question-type|exam-paper> \
  --mode <full-import|chapter-repair|canvas-refresh|reimport-migration> \
  --target-vault /Users/oven/Documents/miaomathmap
python3 scripts/pipeline_state.py status <run_dir>
# 整书大文档支持分片并行追踪（所有分片 passed 后方允许 advance stage1_upstream_cut）：
python3 scripts/pipeline_state.py init-shards <run_dir> --shard ch1:第一章 --shard ch2:第二章
python3 scripts/pipeline_state.py shard-update <run_dir> ch1 --status passed --artifact <shard_out>
python3 scripts/pipeline_state.py shard-status <run_dir>
python3 scripts/pipeline_state.py advance <run_dir> --stage <stage_name> --artifact <path>
python3 scripts/pipeline_state.py reject <run_dir> --stage <stage_name> --agent <agent_name> --reason "<原因>" --scope "<范围>" --criteria "<验收标准>"

# 3. 独立质量门禁审计（位置子命令：chunks / linker / final / beautify；Canvas 生成支持传入 LLM `--layout-spec <run_dir>/canvas-layout-spec.json`）
python3 scripts/quality_gate.py chunks <chunk_out> --out <run_dir>/gate1-chunks.json
python3 scripts/quality_gate.py linker <linker_result_json> --vault <vault> --source-id <sid> --out <run_dir>/gate2-linker.json
python3 scripts/quality_gate.py final <vault> --system "<体系名>" --scope "<Mathmap章节路径>" --out <run_dir>/gate3-final.json
# 全书重导/整章终检可附加 --layout-spec、--advisory-disposition --require-advisory-review、--check-catalog、--lesson-manifest 与 --deletion-manifest：
python3 scripts/quality_gate.py final <vault> --system "<体系名>" \
  --scope "<Mathmap课时或原子路径>" --scope "<另一条本书路径>" \
  --canvas-scope "<Mathmap本书Canvas路径>" --lesson-manifest <active-lessons.json> \
  --layout-spec <run_dir>/canvas-layout-spec.json \
  --advisory-disposition <run_dir>/advisory-disposition.json --require-advisory-review \
  --check-catalog --deletion-manifest <reviewed-deletions.json> --out <run_dir>/gate3-final.json
python3 scripts/knowledge_catalog.py sync <vault>
# 说明：知识点清单.md 采用四维正交五表（表1体系/表2正课/表3建模拓展小结/表4题型挂载/表5 KID纯编码反查），跨日严格幂等、不按章节切表、不列原子文件，专供题型链接入知识串联使用。

# 4. Stage 7 可选排版美化（默认关闭！仅在 Gate 3 通过并询问用户确认后执行，完成后必跑 beautify 门禁）
python3 scripts/pipeline_state.py beautify <run_dir> --enable --theme <minimal-callout|minimal-clean|rich-callout>
python3 scripts/quality_gate.py beautify <vault> --theme <minimal-callout|minimal-clean|rich-callout> --system "<体系名>" --out <run_dir>/gate4-beautify.json
# 或用户选择跳过（进入 Stage 8 GitHub 发布确认状态）：
python3 scripts/pipeline_state.py beautify <run_dir> --skip

# 5. Tier 2 子 Agent 公共代码适配升级提案（推荐加 --run-tests 真实执行并落盘测试日志，必须用户审批）
python3 scripts/adaptation_proposal.py create <run_dir> \
  --target-agent <book-llmwiki-chunks-agent|question-type-graph-agent|mathmap-linker-agent|mathmap-curator-agent|mathmap-beautifier-agent> \
  --tier tier-2-core-code \
  --root-cause "<新文档排版导致的共性缺口>" \
  --patch-summary "<最小改动方案>" \
  --test-command "<单测命令>" \
  --run-tests --test-cwd <subagent_repo_dir>
python3 scripts/adaptation_proposal.py approve <run_dir> proposal-001 --approver user

# 6. Stage 8 交互询问后全自动上传 GitHub 与工作记录同步（不要让用户手动执行 git push）
python3 scripts/github_worklog.py push /Users/oven/Documents/miaomathmap --branch main --commit-message "<本次提交说明>"
python3 scripts/pipeline_state.py github <run_dir> --enable --branch main --artifact <push_report.json>
# 若用户选择暂不上传（保持工作记录空白）：
python3 scripts/pipeline_state.py github <run_dir> --skip
```
