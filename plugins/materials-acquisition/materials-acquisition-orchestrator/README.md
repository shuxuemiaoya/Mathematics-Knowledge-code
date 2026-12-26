# Materials Acquisition Orchestrator（资料获取与整理总控与验收 Agent）

`materials-acquisition-orchestrator` 是负责**教育资料获取、`/Volumes/Whw` 磁盘规范化整理与三阶段独立验收**的顶层总控插件，统筹管理以下两个专职子 Agent 并全面守护 `/Volumes/Whw`（核心教研库 `/Volumes/Whw/数学妙呀资料`）：

1. [**`data-acquisition-agent`**](../data-acquisition/) 负责多源电子课本 PDF 下载与国家中小学智慧教育平台同步习题和课件抓取。
2. [**`pan-materials-agent`**](../pan-materials-organizer/) 负责百度网盘与夸克网盘教辅防拆分整理、转存及多线程或 Aria2 高速拉取。

---

## 目录结构

```text
materials-acquisition-orchestrator/
├── plugin.json                                     # Antigravity 插件清单
├── AGENTS.md                                       # 总控契约与职责边界
├── README.md                                       # 本说明文档
├── rules/AGENTS.md                                 # 全局安全与 /Volumes/Whw 保护红线
├── agents/materials-acquisition-orchestrator.md    # 总控 Subagent 定义
├── contracts/workflow.json                         # 子 Agent、保护区、目录规范与门禁单一规范源
├── skills/materials-acquisition-orchestration/     # 总控编排与验收技能
│   ├── SKILL.md
│   └── references/
│       ├── whw_taxonomy_and_zones.md
│       └── acceptance_gates_rubric.md
├── scripts/                                        # 零外部依赖 Python 3.10+ 工具链
│   ├── whw_guard.py                                # 磁盘挂载检查与保护区围栏
│   ├── intake_router.py                            # Stage 0 路由分流器
│   ├── pipeline_state.py                           # Stage 0–5 状态机与 ReworkTicket
│   ├── whw_inventory_audit.py                      # /Volumes/Whw 只读盘点与质量体检
│   ├── whw_organizer.py                            # 原子防拆分预检 (Dry-Run)、事务归档与回滚
│   ├── whw_catalog_sync.py                         # 生成/同步《文件清单目录》并标记 miaomathmap 转化状态
│   └── acceptance_gate.py                          # 三阶段独立验收门禁 (100 分评分卡)
└── tests/
    └── test_materials_orchestrator.py              # 离线单元测试
```

---

## 快速命令

```bash
# 1. 检查 /Volumes/Whw 挂载、可写性与保护区边界
python3 scripts/whw_guard.py check --volume /Volumes/Whw

# 2. 对 /Volumes/Whw/数学妙呀资料 执行只读体检
python3 scripts/whw_inventory_audit.py --volume /Volumes/Whw --out /tmp/whw-audit.json

# 3. 对待入库本地目录执行 Gate 1 验收
python3 scripts/acceptance_gate.py acquisition "/path/to/staging"

# 4. 生成 /Volumes/Whw 原子防拆分归档方案（默认 Dry-Run 只读）
python3 scripts/whw_organizer.py plan \
  --source "/path/to/staging" \
  --library "/Volumes/Whw/数学妙呀资料" \
  --out /tmp/plan.json

# 5. 运行全量单元测试
python3 -m unittest discover -s tests -v
```


## 中断后的续跑、回滚与终审

在插件目录下执行，沿用本次运行的计划和日志。

```bash
python3 scripts/whw_organizer.py status --journal "$RUN_DIR/move-journal.json"
python3 scripts/whw_organizer.py apply --plan "$RUN_DIR/plan.json" --journal "$RUN_DIR/move-journal.json"
```

状态按资料列出 `pending`（待处理）、`active`（核对后继续）、`completed`（已完成）、`skipped`（已跳过）和 `undone`（已撤销）。选项需与首次执行一致。内容不符时保留现场，核对报告中的具体路径。要撤销时运行 `rollback --journal`；回滚被打断可用同一命令继续。旧版 1.0 日志仍支持原回滚入口。

初始化运行时将 `--target` 指向本次实际验收的目录。最终使用 `advance --stage stage5_gate3_final_acceptance --artifact <Gate 3 JSON>`。总控先核对前序阶段，再检查报告范围、时间、得分及阻塞项。报告丢失或失效时，状态查询显示待验。[完整调用顺序](skills/materials-acquisition-orchestration/SKILL.md)
