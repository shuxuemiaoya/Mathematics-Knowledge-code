---
name: mathmap-pipeline-orchestration
description: Orchestrate, audit, reject/rework, and evolve the 5 Mathmap sub-agents (book-llmwiki-chunks-agent, question-type-graph-agent, mathmap-linker-agent, mathmap-curator-agent, and optional opt-in mathmap-beautifier-agent) across Stages 0-8 to deliver Chapter-1/Chapter-2 gold-standard Mathmap knowledge graph outputs with tiered autonomy.
---

# MathMap Pipeline Orchestration

新书先判断学科和书型，按已审系列模板试切首章，pipeline 只呈报差异。收到首章批准后才切全书，收到全书批准后才入库，并蒸馏本册 adapter。读[新书执行协议](references/new-book-workflow.md)，其中列明 CLI、模板增量、两次人工审核和总结型教辅的切分契约。


统筹五大专职子 Agent（4 核心 + 1 可选后置排版美化）完成从原始课本/教辅到标杆级 `Mathmap` 知识图谱的端到端交付（Stage 0–8），并在每个关键阶段执行独立门禁验收、定向打回重做与受控子 Agent 适配升级。

## 参考文档

- [对标双标杆量化验收评分细则](references/gold-standard-rubric.md)
- [打回重做与分级自治升级协议](references/rework-and-adaptation-protocol.md)
- [可恢复执行、目标/版本绑定与成本记录](references/runtime-workflow.md)

新任务默认使用 `pipeline_runner.py start/resume/status`，具体步骤登记为JSON；下面低层脚本供该入口调用和诊断。只让LLM处理需要数学语义判断的审核，机械命令、缓存、日志和计数交给脚本。

## 核心脚本入口

在[插件根目录](../..)运行以下命令。

```bash
# 新任务主入口：先检查契约、绑定实际来源/仓库/工具版本，再运行到需要语义审核的位置
python3 scripts/contract_audit.py /Users/oven/Documents/miaomathmap
python3 scripts/pipeline_runner.py start <run_dir> --source <source_path>
python3 scripts/pipeline_runner.py resume <run_dir>
python3 scripts/pipeline_runner.py status <run_dir>

# 0. Stage -1/0 前置三维分类与处理计划（5学科 × 知识点总结/讲解/无 × 例题与按题型/按章节/整卷）
# 默认上游引擎已全面切换为 book-cardification（单份试卷保留 exam-paper-parser；旧版 chunks/QTG 仅 --engine legacy 历史回放）
# 冲突或无文本层扫描件会挂起 review-required（空任务图），由总控 LLM 读代表页后写 triage-decision.json 再绑定：
python3 scripts/plan_processing.py <source_path> --run-dir <run_dir> [--triage-decision <run_dir>/triage-decision.json]
python3 scripts/intake_triage.py <source_path> [--triage-decision <run_dir>/triage-decision.json] --out <run_dir>/triage-report.json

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

# 1.5 第一章试切独立评价与反馈修改闭环（pilot-chapter-review，批准后才切全书）
python3 skills/pilot-chapter-review/scripts/pilot_review.py scan --book-dir <pilot_book_dir> --out <run_dir>/pilot-review-dossier.json
# LLM 与用户对照 review-rubric.md 审阅并写入 <run_dir>/pilot-review-feedback.json，生成报告与返修单：
python3 skills/pilot-chapter-review/scripts/pilot_review.py emit-feedback \
  --dossier <run_dir>/pilot-review-dossier.json \
  --feedback <run_dir>/pilot-review-feedback.json \
  --out-dir <run_dir>/pilot-review

# 3. 独立质量门禁审计（位置子命令：chunks / linker / final / beautify；Canvas 生成支持传入 LLM `--layout-spec <run_dir>/canvas-layout-spec.json`）
python3 scripts/quality_gate.py chunks <chunk_out> --out <run_dir>/gate1-chunks.json
# v2 卡片包 Stage 2.5，先审全书包。总结清单的初检与复核分开输出，禁止原样批准模板。
python3 ../mathmap-linker-agent/scripts/pre_ingest_audit.py <vault> <book_dir> --out-dir <run_dir>/candidates
# 用户核对逐卡关系及缺口后，使用已审 alignment-review.json 重算
python3 ../mathmap-linker-agent/scripts/pre_ingest_audit.py <vault> <book_dir> --alignment-review <run_dir>/alignment-review.json --out-dir <run_dir>/reviewed
# 仅在用户明确批准最终方案后登记。S3 通过 runner 登记相同的绝对路径、对齐表，先预览，写入时备份。
python3 scripts/pipeline_state.py approve-pre-ingest <run_dir> --plan <run_dir>/reviewed/pre-ingest-plan.json --alignment <run_dir>/alignment-review.json
# 3.5 题型/章节习题入库前强制预匹配与用户审核门禁（必须用户批准后才允许 advance stage3_linker_import）：
python3 scripts/match_type_knowledge.py --vault /Users/oven/Documents/miaomathmap --source <graph_root_or_题型清单.md> --out-dir <run_dir>
# 暂停展示 <run_dir>/type-knowledge-mapping.md，获用户明确批准后执行：
python3 scripts/pipeline_state.py approve-mapping <run_dir> --mapping <run_dir>/type-knowledge-mapping.json --approver user
python3 scripts/quality_gate.py linker <linker_result_json> --chunk-out <chunk_out> --vault <vault> --source-id <sid> --run-dir <run_dir> --out <run_dir>/gate2-linker.json
python3 scripts/quality_gate.py final <vault> --system "<体系名>" --scope "<Mathmap章节路径>" --run-dir <run_dir> --out <run_dir>/gate3-final.json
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
  --target-agent <book-cardification-agent|book-llmwiki-chunks-agent|question-type-graph-agent|mathmap-linker-agent|mathmap-curator-agent|mathmap-beautifier-agent> \
  --tier tier-2-core-code \
  --root-cause "<新文档排版导致的共性缺口>" \
  --patch-summary "<最小改动方案>" \
  --test-command "<单测命令>" \
  --run-tests --test-cwd <subagent_repo_dir>
python3 scripts/adaptation_proposal.py approve <run_dir> proposal-001 --approver user

# 6. Stage 8 一次确认后，先记录工作内容，再将成果与记录一起提交、一次上传
# 一次写清：资料名、整书正文/图片/派生成果及记录、实际仓库URL与main分支。
# 选择上传即同时授权记录，无需再次确认。不得省略目的地和完整资料范围。
# --note 写明本次已完成工作、范围与验收结果；成功核验远程后才记录发布完成。
python3 scripts/github_worklog.py push /Users/oven/Documents/miaomathmap --branch main \
  --commit-message "<本次提交说明>" --note "<本次已完成工作、范围与验收结果>" --run-dir <run_dir> --out <push_report.json>
python3 scripts/pipeline_state.py github <run_dir> --enable --branch main --artifact <push_report.json>
# 上传失败时保留成果和工作记录的同批本地提交供重试，不标记完成、不重复追加记录。
# 若用户选择暂不上传（不添加本次记录，保留已有工作记录）：
python3 scripts/pipeline_state.py github <run_dir> --skip
```


## 教材切分后的用户审核（必须停下）

教材切分和Gate 1自检通过后，先把完整切分包保存到`<vault>/<初中或高中>/课本/<完整书名>/`，包含各类原子、组织层、课时、题目解析、附件、单源Canvas及报告；同级提供`<书名>（切分审核）.md`。不得只给隐藏缓存或一个入口文件。

展示待审目录与入口，明确请求用户审核当前版本，并暂停。LLM语义终审、静态门禁通过或用户先前的泛化“继续／实施计划”不能替代这次审核。只有用户看过切分成果并明确同意后，才能用总控approve登记与当前完整包哈希绑定的批准，再进入Linker。包有改动即重新校验、重新审核；--retry和--force不得跳过。直接调用Linker写入或Canvas迁移同样受门禁约束。入库后保留切分包，不移走、不清空；已有入库旧版不因创建待审副本而删除。

公共实现和配置见共享插件的`MULTI-SUBJECT.md`及`textbook_review.py`。
