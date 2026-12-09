# 可恢复执行与成本记录

新任务统一使用 `scripts/pipeline_runner.py`。确定性的命令执行、状态恢复和日志保存由脚本处理；LLM 负责数学语义判断与审核 JSON，不能让运行器自行编造数学内容。

## 开始与恢复

```bash
python3 scripts/contract_audit.py /Users/oven/Documents/miaomathmap
python3 scripts/pipeline_runner.py start <run_dir> --source <PDF路径>
python3 scripts/pipeline_runner.py resume <run_dir>
python3 scripts/pipeline_runner.py status <run_dir>
```

- 默认目标来自 `contracts/pipeline.json`，为 `/Users/oven/Documents/miaomathmap`。其他目标必须同时提供 `--target-vault` 与明确的 `--expected-remote`。
- 每轮绑定来源文件 SHA、Git 根路径/公共目录身份、分支和 origin，不能仅凭同名目录或旧 state 继续。
- 记录实际脚本、规则、提示与契约的文件哈希；不扫描 runs、隔离金库或备份目录。
- 恢复时检查版本；输入、代码及输出证据不变的机械步骤复用。Gate 2/3 恢复时重新读取当前金库，不使用旧报告替代现库检查；失败则使相关门禁与后续阶段失效。
- 正常的语义审核等待不算命令失败；下游步骤缺少审核输入时，返回待准备文件和下一步动作。
- 新任务不可使用历史无锁运行记录冒充已绑定的任务。旧报告保留；新任务使用新运行目录。

## 登记已准备的执行步骤

`add --spec <JSON>` 接受按阶段排序的步骤数组。所有数学审核输入必须事先形成可追溯的 JSON；使用公共 Agent 命令，不为每本书重新写执行器。

```json
[
  {
    "id": "gate1",
    "stage": "stage2_gate1_chunks",
    "argv": ["python3", "/绝对路径/quality_gate.py", "chunks", "/切分包路径", "--out", "/run_dir/gate1.json"],
    "inputs": ["/切分包路径/chunking-report.json"],
    "outputs": ["/run_dir/gate1.json"],
    "result": "/run_dir/gate1.json",
    "complete_stage": true,
    "timeout_seconds": 300
  }
]
```

```bash
python3 scripts/pipeline_runner.py add <run_dir> --spec <steps.json>
python3 scripts/pipeline_runner.py resume <run_dir>
```

1. `argv` 是参数数组，禁止 shell 拼接。输入列出不可变报告/审核文件；输出列出报告文件，不把后续治理会修改的笔记或台账作为缓存边界。
2. 自动记录前两个 argv 中存在的执行程序/脚本哈希；其他依赖文件须列入 inputs。
3. Gate 命令必须输出 `passed: true`；最后一步才能设置 `complete_stage`，且报告必须由本次执行刷新。Gate 2/3 自动补 `--run-dir`，成绩绑定实际目标、来源与版本。
4. 上游“需要 LLM 审核”的准备命令可声明 `handoff_codes: [2]` 与 `review_action`，但不可同时设置 `complete_stage`。例如先生成结构候选，再由 LLM 审核后登记下一步。
5. 命令失败或超时不自动重试。检查日志后使用 `resume --retry`；同一步的执行次数和累计失败次数不会因版本更新或失效重置而清零，失败达到上限即停止。
6. 中断或证据改变时，先检查部分输出和已有写入，再使用 `invalidate --from-stage <阶段> --reason "<核对结论>"`。重新执行前仍须依靠公共 Agent 的 dry-run、哈希检查和事务备份。
7. 每个 run 只有一个执行器。命令完整输出只写入 `runtime/logs/`，终端返回摘要与路径；默认超时300秒、日志输出上限8MiB，可按具体命令显式调整。不要把整库列表或全文日志再次灌入对话。

## Agent 更新与局部重验

```bash
python3 scripts/pipeline_runner.py rebase-tools <run_dir> --reason "<已审核的版本变化及影响>"
```

只有工具/规则变化可重绑版本；来源和目标改变须建立新任务。Book 变化从 Stage 1、Linker 从 Stage 3、Curator 从 Stage 5、发布脚本从 Stage 8 重验，之前的证据保留。具体子 Agent 公共代码升级继续遵守 Tier 2，不以重绑版本代替批准。

## 一次授权的边界

涉及 OCR 外传、美化、GitHub 上传的步骤声明 `requires_approval`，至少包含 `action`、`destination`、`scope`。授权绑定命令、输入内容、目标和版本；上述内容变化后原授权失效。

```bash
python3 scripts/pipeline_runner.py approve <run_dir> --step <步骤ID> --reason "<本聊天中用户明确授权及范围>"
```

仅在用户已明确授权后登记。发布提问须一次写清资料名、整书正文/图片/派生成果与工作记录、实际仓库URL和分支；用户选择上传后不再另问工作记录。发布使用现有 `github_worklog.py`，只推送一次。

## 耗时与 token

`runtime/events.jsonl` 保存命令耗时、输出量、缓存命中、失败原因、版本失效与审批等待。`status` 按阶段汇总。命令执行时间不包含模型在聊天中的推理时间。

若能取得模型供应商实际 usage，使用以下命令登记，不能以文本长度估计替代真实用量：

```bash
python3 scripts/pipeline_runner.py usage <run_dir> --report <provider-usage.json>
```

报告字段：`provider`、唯一 `request_id`、`stage`、`input_tokens`、`output_tokens`，以及可选的 `cached_input_tokens`、`reasoning_output_tokens`。缓存属于输入、推理属于输出，不能再次相加；重复请求不会重复计数。取不到用量时保留 `null/unknown`，不把它显示成0，也不声称覆盖聊天总成本。

用户明确配置预算时可调用：

```bash
python3 scripts/pipeline_runner.py limits <run_dir> --max-active-seconds <秒数> --max-total-tokens <实际用量上限>
```

时间上限针对已记录命令；token上限针对已报告实际用量，并在下一次声明 `uses_llm: true` 的步骤前检查。缺少实际用量时阻止继续未计量的 LLM 步骤；这不是对外部模型调用的实时硬限流。
