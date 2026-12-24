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
2. `browse --parent-fid 0 --all` 定位根目录与目标学科子树（如 `高中/`、`初中/`、`小学/`）以及待整理源（`未分类/` / `其他/`）fid；BFS 8 并发 `browse --parent-fid <fid> --all --task-dir <task_dir>`。
   - **单次扫描约 5,000 文件上限**，触顶即停；`pending.json` 记录未展开目录，未扫完的顶层项本轮保持原位（`unplanned: out_of_scope_limit`）。
   - 状态落盘 `scan_state.json`（`browsed`/`files`/`errors`）；children 同名不同 fid 按 fid 去重，并用 `classifier_engine.build_tree_index` 构建**现有文件夹目录树索引**（若参考离线清单先验，写入 `proposal` 前须对拟落位目标父夹做实时 `browse` 确认 `fid`）。
3. 分类与建夹门禁（调用 `confirm_placement` / `plan_quark_organize`）生成 `proposal-rNN.json`（`new_folders` + `operations(move)` + `unplanned`）：
   - **基于现有目录树先复用后创建**：先在同科现有树检索是否已有匹配书夹/专题夹/出版社夹或等价别名夹（`二轮复习`→`二轮`、`专项复习`→`专题`），命中则直接把 `to` 绑定到既有 `fid`，**严禁写入 `new_folders`**；
   - **单文件与配套聚合门禁**：同批散落 ≥2 个同书配套单文件聚合并新建 1 个原子书夹；孤立单张试卷/讲义/专题直接落入现有/标准叶夹，**严禁新建 1 文件空壳夹**；同科其他模块已有同名书夹时阻断重复新建；
   - **缺线索调用 `summary` + 附带现有树的 LLM 推理**：无明确学段/学科词或含「科学」歧义时先查 `summary`，再交附带现有目录树的 LLM 推理；仍低置信度则留 `其他/未分类/`；
   - **命名规范化（读前 3 页 + 极简目录名）**：不规范文件优先读前 3 页（`<=50MB` 用 `read-file` + `doc_namer.py`，`>50MB` 用 `quark-drive.cjs qa`）按 `YYYY-YYYY 名字 学段学科 年级或分册（版本）[ 角色]` 规范，随移动写入 `new_name` 或另走 `rename` 批处理预览确认；文件夹名保持极简（最多 `年份 名字` 或单 `名字`），同系列同年份不同分册合并入同一短夹。
   - **命名兼容预检**：含半角 `,` 等 `check` 拦截字符的文件提前通过 `new_name` 替换为全角 `，`，避免跳过；
   - 误分回位：`其他/科学/` 等宽泛目录逐文件按学科归位；「科学」不得吞掉 思想政治/生物/英语。
   - **教辅扁平化 / 零品牌文件夹**：目标只到 `{学段}/{学科}/{模块}/教辅`（或既有书夹内），原子教辅文件夹整体移入并保留自身名称；不得新建 `教辅/<品牌>/<系列>/` 容器层。存量结构规整时做到 **每个 `教辅/` 子文件夹只放一个教辅**：显式品牌壳、系列/合集容器、学科通用短名容器整层拆解，链上第一个非容器文件夹整夹上移；散落文件优先复用同名书夹、同套书按《书名》核心名合并进一个夹，无法归套的**一文件一夹**，禁止按品牌词/粗关键词混放（如 `53（英语）`）；含年份/《》/【】长名与 `1_习题WORD` 类资源夹一律当原子单元，禁止拆散。清空后的壳进待删除清单，按内容组织的章节/课件集（`必修一`、`教师用书配套课件`）保留整体另轮处理；大范围结构优化按每批约 380 个对象分批 `init → check → apply`。
   - 多学科成套 → `其他/全科综合/{学段}/{品牌}`；工具软件/视频课 → `其他/工具软件`。
4. `file-organize check --proposal-file ...` 取 `plan_digest` → `apply --digest ...` → 逐目标目录 browse 回查。
5. 删除：CLI 不支持。产出待删除清单，重复项按 **页数多 > 体积大** 选唯一保留项（页数相同/读不到再比字节数；仍相同保留路径更规范的一份；无法判断交用户二选一），清单列明保留/清理双方的页数、大小与依据；旧版清单、空目录、扁平化空壳同样列出，交用户手动删。
6. 交付：`.work/pan-ingest/整理报告-YYYYMMDD-RNN.md`、`夸克网盘待删除清单-RNN.md`；更新项目记忆与总览清单。

## 3. 红线
- 写操作只经 `file-organize apply`，禁止自写脚本调 `file/move`。
- 教辅目录不得出现品牌/系列/通用短名容器层，也不得出现一个子文件夹混放多套教辅；重复文件不得保留页数更少或体积明显更小的试读/样章版。
- 未扫完的 `(1)` 文件夹不得判为重复，不得列入删除。
- 汇报按服务端 `summary` 原值，附 `detail_url`；30 天内可 `undo`。
