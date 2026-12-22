# 修改记录

## 1.3.1 — 2026-12-17

这次更新修正契约命名并补齐试卷（exam-paper）路由的版本依赖覆盖，避免总控对独立试卷上游漏追踪。

- `contracts/pipeline.json`：将依赖键 `"Question Type Graph"` 规范为插件目录名 `question-type-graph`；新增 `exam-paper-parser: stage1_upstream_cut`，使试卷路由纳入工具快照与版本绑定。
- `scripts/runtime_guard.py`：移除旧显示名的特判映射，直接按规范插件名定位依赖；`exam-paper-parser` 现在参与 `tool_snapshot`。
- `scripts/plan_processing.py`：试卷路由步骤补充 `exam-paper-manifest.json` / `final-audit-report.json` 产物说明，并明确其为独立产出型上游（当前不自动转入 Linker/Curator）。
- 文档：`AGENTS.md` 登记 exam-paper-parser 路由及契约位置；`skills/mathmap-pipeline-orchestration/references/gold-standard-rubric.md` 术语改用 `question-type-graph`。
- 测试：`tests/test_pipeline_runtime.py` 新增回归用例，校验契约名称规范、无旧名残留，以及 `exam-paper-parser`/`question-type-graph` 进入运行时工具快照。总控 83 项测试通过。

## 1.3.0 — 2026-12-08

本次改造减少错库、接口变化和中断恢复造成的整轮返工，保留数学语义审核与必要门禁。

- 新增 `pipeline_runner.py start/resume/status`，持久保存公共命令、语义审核交接、下一步动作与日志。未变的机械步骤可复用，失败和超时不自动重试。
- 绑定来源文件 SHA、目标 Git 根目录与公共目录身份、分支、origin 和实际工具版本；旧的无锁任务不能静默恢复，`--force` 不能绕过身份校验。
- 工具更新按依赖阶段局部失效，保留此前证据与累计失败次数；发布脚本更新不会使已完成的教材切分重跑。
- Gate 2/3 的成绩绑定来源、目标及工具版本，恢复时重新检查当前金库；报告按内容去重留存，避免旧的“100分”被当作新现场的证明。
- 新增统一职责契约 `contracts/pipeline.json` 及带备份的规则同步工具，修正入口和金库说明中残留的 Canvas 职责：Book 创建单源图、Linker 迁移与融合、Curator 治理和反链。
- 新增分阶段命令耗时、输出量、缓存命中、审批等待和实际模型 usage 记录。缺失用量明确为未知；供应商请求去重，缓存和推理 token 不重复相加。支持显式预算检查。
- 用户确认上传后，先记录工作内容，再把记录与成果同批提交、一次上传。授权绑定命令、输入、目的地及范围；`--run-dir` 校验运行身份，`--out` 保存完整回执并只向终端输出摘要。

### 同批发布的已批准依赖修复

- Linker：共享概念重复导入保持单一来源分节，保留已登记的治理元数据；修正保护公式的正则性能问题；单源画布迁移保留受审映射与手工内容；受明确基线和白名单约束的总图三层增量分组保留已有节点与连线。
- Curator：识别讲解片段的父知识点与无知识点导引；允许独立问题中与原书栏目匹配、且有实质正文的活动小标题，异常身份和非法包装仍阻断。

### 验证

- 总控：72 项测试通过，包含 Book → Linker → Curator 的小教材集成回归。
- Linker：292 项测试通过。
- Curator：31 项测试通过。
- 使用原任务真实 PDF 与 `miaomathmap` 只读验证，重复恢复只运行一次分流，没有重跑入库、OCR 或发布。
- 未修改教材正文；现有的其他工作区改动不包含在本次源码发布中。
