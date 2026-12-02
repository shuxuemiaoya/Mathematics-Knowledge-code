---
name: mathmap-pipeline-orchestration
description: Orchestrate, audit, reject/rework, and evolve the 4 Mathmap sub-agents (book-llmwiki-chunks-agent, question-type-graph-agent, mathmap-linker-agent, mathmap-curator-agent) to deliver Chapter-2 gold-standard Mathmap knowledge graph outputs with tiered autonomy.
---

# MathMap Pipeline Orchestration

统筹四大子 Agent 完成从原始课本/教辅到标杆级 `Mathmap` 知识图谱的端到端交付，并在每个阶段执行独立门禁验收、定向打回重做与受控子 Agent 适配升级。

## 参考文档

- [对标第二章量化验收评分细则](references/gold-standard-rubric.md)
- [打回重做与分级自治升级协议](references/rework-and-adaptation-protocol.md)

## 核心脚本入口

```bash
# 1. Stage 0: 文档探查与路由分流
python3 scripts/intake_triage.py <source_path> --out <run_dir>/triage-report.json

# 2. 初始化与推进运行状态机
python3 scripts/pipeline_state.py init <run_dir> --source <source_path> --route <textbook-knowledge|exercise-question-type> --target-vault /Users/oven/Documents/ovenmathmap
python3 scripts/pipeline_state.py status <run_dir>
python3 scripts/pipeline_state.py advance <run_dir> --stage <stage_name> --artifact <path>
python3 scripts/pipeline_state.py reject <run_dir> --stage <stage_name> --agent <agent_name> --reason "<原因>" --scope "<范围>" --criteria "<验收标准>"

# 3. 独立质量门禁审计（Gate 1 / Gate 2 / Gate 3）
python3 scripts/quality_gate.py chunks <chunk_out> --out <run_dir>/gate1-chunks.json
python3 scripts/quality_gate.py linker <linker_result_json> --vault <vault> --source-id <sid> --out <run_dir>/gate2-linker.json
python3 scripts/quality_gate.py final <vault> --system "<体系名>" --scope "<Mathmap章节路径>" --out <run_dir>/gate3-final.json
python3 scripts/knowledge_catalog.py sync <vault>
# 说明：知识点清单.md 采用四维正交五表（表1体系/表2正课/表3建模拓展小结/表4题型挂载/表5 KID纯编码反查），不按章节切表、不列原子文件，专供题型链接入知识串联使用。

# 4. Stage 7 可选排版美化（默认关闭！仅在 Gate 3 通过并询问用户确认后执行）
python3 scripts/pipeline_state.py beautify <run_dir> --enable --theme <minimal-callout|minimal-clean|rich-callout>
# 或用户选择跳过：
python3 scripts/pipeline_state.py beautify <run_dir> --skip

# 5. Tier 2 子 Agent 公共代码适配升级提案（必须用户审批）
python3 scripts/adaptation_proposal.py create <run_dir> \
  --target-agent <book-llmwiki-chunks-agent|question-type-graph|mathmap-linker-agent|mathmap-curator-agent|mathmap-beautifier-agent> \
  --tier tier-2-core-code \
  --root-cause "<新文档排版导致的共性缺口>" \
  --patch-summary "<最小改动方案>" \
  --test-command "<单测命令>" \
  --test-status passed

# 6. Stage 8 交互询问后全自动上传 GitHub 与工作记录同步（不要让用户手动执行 git push）
python3 scripts/github_worklog.py push /Users/oven/Documents/miaomathmap --branch main --commit-message "<本次提交说明>"
python3 scripts/pipeline_state.py github <run_dir> --enable --branch main --artifact <push_report.json>
# 若用户选择暂不上传（保持工作记录空白）：
python3 scripts/pipeline_state.py github <run_dir> --skip
```
