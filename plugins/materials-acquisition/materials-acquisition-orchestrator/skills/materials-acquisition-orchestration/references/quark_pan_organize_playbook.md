# 夸克网盘存量整理（未分类 / 其他 归位）Playbook

适用：`intake_router.py` 判定 `route=pan-materials` 且 `pan_task_kind=in-place-organize`。
执行者：`pan-materials-agent`（技能 `quark-pan-organizer` + `quarkclouddrive`）。

## 1. 运行环境
- CLI：`plugins/materials-acquisition/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs`
- WorkBuddy 内需隔离环境变量，否则读不到 `skills/quarkclouddrive/antigravity/config.json` 登录态：
  ```bash
  env -i HOME=/Users/oven PATH=<node-bin>:/usr/bin:/bin:/usr/sbin:/sbin ANTIGRAVITY_AGENT=1 \
    <node-bin>/node quark-drive.cjs <cmd> --session-input "<用户原话>" --session-id "<每轮唯一>"
  ```
- 建议封装 `q.py`（见 `.work/pan-ingest/r22/q.py`），每轮新建工作目录 `.work/pan-ingest/rNN/`。

## 2. 标准步骤
1. `file-organize init --base-dir <绝对路径>` 建 `organize-XXXXXX` 任务目录。
2. `browse --parent-fid 0 --all` 定位 `未分类` / `其他` fid；BFS 8 并发 `browse --parent-fid <fid> --all --task-dir <task_dir>`。
   - **单次扫描约 5,000 文件上限**，触顶即停；`pending.json` 记录未展开目录，未扫完的顶层项本轮保持原位（`unplanned: out_of_scope_limit`）。
   - 状态落盘 `scan_state.json`（`browsed`/`files`/`errors`）；children 同名不同 fid 按 fid 去重。
3. 分类生成 `proposal-rNN.json`（`new_folders` + `operations(move)` + `unplanned`；只移动不改名）。
   - 误分回位：`其他/科学/` 等宽泛目录逐文件按学科归位；「科学」不得吞掉 思想政治/生物/英语。
   - 多学科成套 → `其他/全科综合/{学段}/{品牌}`；工具软件/视频课 → `其他/工具软件`。
4. `file-organize check --proposal-file ...` 取 `plan_digest` → `apply --digest ...` → 逐目标目录 browse 回查。
5. 删除：CLI 不支持。产出待删除清单（重复副本需 `(文件名, 字节数)` 集合完全一致；旧版清单；空目录），交用户手动删。
6. 交付：`.work/pan-ingest/整理报告-YYYYMMDD-RNN.md`、`夸克网盘待删除清单-RNN.md`；更新项目记忆与总览清单。

## 3. 红线
- 写操作只经 `file-organize apply`，禁止自写脚本调 `file/move`。
- 未扫完的 `(1)` 文件夹不得判为重复，不得列入删除。
- 汇报按服务端 `summary` 原值，附 `detail_url`；30 天内可 `undo`。
