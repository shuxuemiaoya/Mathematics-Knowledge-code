---
name: materials-acquisition-orchestration
description: >-
  Orchestrate educational materials acquisition, /Volumes/Whw archive governance, and independent 3-gate acceptance QA.
  Manages sub-agents data-acquisition-agent (multi-source textbooks & SmartEdu) and pan-materials-agent (Baidu/Quark Pan),
  audits /Volumes/Whw/数学妙呀资料 for misplacements/duplicates/corruption, executes dry-run + rollback-safe organization
  preserving atomic book folders, and enforces 100-point acceptance gates with bounded rework tickets.
  Use when acquiring materials into /Volumes/Whw, organizing/auditing /Volumes/Whw, or verifying deliverables from data-acquisition or pan-materials-organizer.
---

# Materials Acquisition Orchestration（资料获取、整理与验收编排技能）

统筹调度 `data-acquisition-agent` 与 `pan-materials-agent`，全面管理 `/Volumes/Whw`（核心教研资料库 `/Volumes/Whw/数学妙呀资料`）的资料入库、只读体检、原子防拆分整理与三阶段独立验收门禁（Stage 0–5）。

## 参考规范

- [/Volumes/Whw 区域划分与分类标准](references/whw_taxonomy_and_zones.md)
- [三阶段独立验收门禁与打回重做协议](references/acceptance_gates_rubric.md)
- [夸克网盘存量整理 Playbook](references/quark_pan_organize_playbook.md)（`pan_task_kind=in-place-organize` 分支）
- [单一规范源 contracts/workflow.json](../../contracts/workflow.json)

---

## 核心脚本与标准执行顺序

在[插件根目录](../..)运行以下命令。脚本位于 `scripts/`，仅依赖 Python 3.10+ 标准库。

```bash
ORCH="$PWD/scripts"

# 0. 检查 /Volumes/Whw 挂载、可写性与保护区状态
python3 "$ORCH/whw_guard.py" check --volume /Volumes/Whw

# 1. Stage 0: 路由分流（自动识别教材/智慧平台、百度/夸克网盘、本地待入库或盘内体检）
python3 "$ORCH/intake_router.py" --request "<任务描述或链接或本地目录>" --out /tmp/route.json

# 2. 初始化可恢复运行状态机（推荐存于 /Volumes/Whw/数学妙呀资料/.materials-runs/<run-id>）
RUN_DIR="/Volumes/Whw/数学妙呀资料/.materials-runs/run-$(date +%Y%m%d-%H%M%S)"
python3 "$ORCH/pipeline_state.py" init "$RUN_DIR" \
  --route <web-textbook|smartedu-sync|pan-materials|local-ingest|whw-audit-organize> \
  --source "<来源描述或路径>" \
  --target "<target_scope>"

# 3. Stage 1 -> 派发 data-acquisition-agent 或 pan-materials-agent 至 staging 目录
#    完成后推进状态机：
python3 "$ORCH/pipeline_state.py" advance "$RUN_DIR" --stage stage1_subagent_acquisition --artifact "<staging_dir>"

# 本地已有资料时，把 Stage 1 标为 skipped；盘内治理可将 Stage 2 也标为 skipped。

# 4. Stage 2 · Gate 1: 独立获取产物验收（校验 PDF/ZIP 魔数、零 .part/未合并分卷、SHA256、零 .canvas）
python3 "$ORCH/acceptance_gate.py" acquisition "<staging_dir>" --out "$RUN_DIR/gate1-acquisition.json"
#    通过后登记验收：
python3 "$ORCH/pipeline_state.py" advance "$RUN_DIR" --stage stage2_gate1_acquisition_qa --artifact "$RUN_DIR/gate1-acquisition.json"
#    若未通过，签发 ReworkTicket 打回对应子 Agent（最多 3 轮）：
python3 "$ORCH/pipeline_state.py" reject "$RUN_DIR" \
  --stage stage2_gate1_acquisition_qa \
  --agent <data-acquisition-agent|pan-materials-agent> \
  --reason "<具体缺陷>" --scope "<缺陷路径>" --criteria "<通过条件>"

# 5. Stage 3 · /Volumes/Whw 存量只读体检（可选但整理前必跑）
python3 "$ORCH/whw_inventory_audit.py" --volume /Volumes/Whw --out "$RUN_DIR/whw-audit.json" --md "$RUN_DIR/whw-audit.md"

# 6. Stage 3 · 生成原子防拆分迁移方案（默认 --dry-run 只读预检！）
python3 "$ORCH/whw_organizer.py" plan \
  --source "<staging_dir或待整理白名单目录>" \
  --library "/Volumes/Whw/数学妙呀资料" \
  --out "$RUN_DIR/plan.json"
#    审阅无阻塞冲突后，执行事务性落盘（记录 move-journal.json，支持一键回滚）：
python3 "$ORCH/whw_organizer.py" apply \
  --plan "$RUN_DIR/plan.json" \
  --journal "$RUN_DIR/move-journal.json"
#    中断后先查看逐项状态，再用同一个 plan、journal 和选项重新运行 apply。
python3 "$ORCH/whw_organizer.py" status --journal "$RUN_DIR/move-journal.json"
#    整批执行完成后登记归档阶段：
python3 "$ORCH/pipeline_state.py" advance "$RUN_DIR" --stage stage3_whw_organization --artifact "$RUN_DIR/move-journal.json"
#    如需取消本次归档（也可处理执行到一半的新日志）：
python3 "$ORCH/whw_organizer.py" rollback --journal "$RUN_DIR/move-journal.json"

# 7. Stage 4 · Gate 2: 目标作用域分类与卫生验收
python3 "$ORCH/acceptance_gate.py" archive "<target_scope>" --volume /Volumes/Whw --out "$RUN_DIR/gate2-archive.json"

python3 "$ORCH/pipeline_state.py" advance "$RUN_DIR" --stage stage4_gate2_archive_qa --artifact "$RUN_DIR/gate2-archive.json"

# 8. Stage 5 · Gate 3: 100 分终审交付与验收报告
python3 "$ORCH/acceptance_gate.py" final "<target_scope>" \
  --volume /Volumes/Whw \
  --out "$RUN_DIR/gate3-final.json" \
  --md "$RUN_DIR/acceptance-report.md"

python3 "$ORCH/pipeline_state.py" advance "$RUN_DIR" --stage stage5_gate3_final_acceptance --artifact "$RUN_DIR/gate3-final.json"

# 9. 刷新资料库《文件清单目录》并自动标记 miaomathmap 转化状态（README / 分学段 MD / CSV / JSON）
python3 "$ORCH/whw_catalog_sync.py" \
  --library "/Volumes/Whw/数学妙呀资料" \
  --miaomathmap "/Users/oven/Documents/miaomathmap"
```

---

## 强制检查项

- **写入 `/Volumes/Whw` 前**：必须先执行 `whw_guard.py check`，未挂载立即中止，绝不创建本地幽灵目录。
- **保护区零误触**：`$RECYCLE.BIN`、`System Volume Information` 及顶层 `2026.5.4`、`视频`、`新建文件夹*`、`SpaceSniffer.exe` 默认锁定只读保护，绝不纳入自动整理。
- **零静默覆盖、单副本唯一留存与零 `.canvas`**：每份文件只保留一份（默认 `--mode move` 移动归档，SHA256 重复文件去重清理，同名同书严禁制造 `（副本）` 共存）；任何同名内容冲突均阻断报告，且资料库全程严禁生成 `.canvas`。
