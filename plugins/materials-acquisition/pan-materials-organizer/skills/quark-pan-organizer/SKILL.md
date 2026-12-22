---
name: quark-pan-organizer
description: 夸克网盘初高中教育文档智能归类与整理技能。支持夸克分享链接解析转存、网盘内（未分类/其他等）存量文件的批量归类归档、教辅品牌规整、套系原子文件夹防拆分保护、未分类降级与待删除清单交付。
---

# 夸克网盘初高中教辅智能归类技能 (Quark Pan Organizer)

本技能专职处理夸克网盘（`pan.quark.cn`）中的教育文档高精度分类、分享包转存、非数学资料分流与目录拓扑规范化重构。

**云端写操作一律走 `quarkclouddrive` 技能的 `file-organize` 链路**（有方案指纹、预览校验、WAL 与 30 天可撤回），不要用浏览器自动化或自写脚本直接调 `file/move`。

---

## 1. 核心分类准则与规范

详细分类拓扑与各目录收纳定义请查阅：[TAXONOMY.md](../../references/TAXONOMY.md)。

1. **各级目录职责明确**：
   - 第一层：`高中/`、`初中/`、`小学/`、`其他/`
   - 第二层：学科（数学、语文、英语、物理、化学、生物、思想政治/道德与法治、历史、地理）
   - 第三层：`课堂同步/`（教辅、试卷、讲义、题库、专题）、`课本/`、`总复习/`、`公式总结/` 等
   - 教辅品牌：必须使用明确品牌（`53`、`必刷题`、`万唯`、`一本`、`天星教育`、`优化设计` 等），严禁宽泛容器。
2. **多学科成套资料**：跨学科打包的成套教辅（名校课堂预习高手、天星一遍过、金考卷特快专递 9 科等）→ `其他/全科综合/{学段}/{品牌}`（品牌：天星教育 / 其他品牌）；视频课、软件工具 → `其他/工具软件`；跨学科单册 → 学科 `其他/` 或 `其他/未分类`，拿不准不硬塞。
3. **原子文件单元防拆分（套系完整性）**：
   - 包含正文、答案、狂K重点的套系单书文件夹（如 `/一数/常规版2026电子版`、`/金版教程/2025-2026导学案`、`/必刷题/2026 八上必刷题 北师大数学`）为不可拆分原子单元，移动时作为整体迁移，绝对禁止打散。
4. **双层决策与未分类降级**：
   - 规则无法判定时调用 LLM 推理判定；若仍无法判定，统一放入 `其他/未分类/`。
5. **误分回位检查**：整理 `其他/` 下按宽泛关键词收进来的目录（典型：`其他/科学/` 曾把政治「科学思维」、生物「生命科学」、英语「长难句」等误收）时，逐文件按学科关键词回位到对应学段学科，无法判定的留在原处，不要整夹照搬。

---

## 2. 标准作业流程（网盘内整理 / 未分类·其他 归位）

### 0. 运行环境（WorkBuddy 内必须带）
夸克 CLI 登录态保存在 `skills/quarkclouddrive/antigravity/config.json`。在 WorkBuddy 会话里调用时必须隔离环境变量，否则报未登录：

```bash
env -i HOME=/Users/oven \
  PATH=<node-bin>:/usr/bin:/bin:/usr/sbin:/sbin \
  ANTIGRAVITY_AGENT=1 \
  <node-bin>/node <skill>/scripts/quark-drive.cjs <subcommand> \
  --session-input "<用户原话>" --session-id "<会话唯一ID>"
```

封装成 `q.py`（见 `.work/pan-ingest/r22/q.py`）再调用，避免每次拼参数。

### 1. 初始化任务目录
```bash
quark-drive.cjs file-organize init --base-dir <工作目录绝对路径>
# 返回 organize-XXXXXX 任务目录，后续 browse/check/apply/undo 都带 --task-dir
```
每轮用新的 `--session-id`（如 `时间戳-随机串`）。

### 2. 并发扫描（只读）
- 先 `browse --parent-fid 0 --all` 找 `未分类`、`其他` 的 fid，再逐层 BFS `browse --parent-fid <fid> --all --task-dir <task_dir>`，8 并发。
- **单次扫描上限约 5,000 文件**：触顶即停，记录未展开目录到 `pending.json`；未扫完的顶层项本轮保持原位、在方案里标 `out_of_scope_limit`，不得臆测其内容。
- 扫描结果落盘 `scan_state.json`（`browsed` / `files` / `errors`），文件名与大小都要留，供去重与回查。
- `browse` 的 children 里可能有同名不同 fid 的平行文件夹或重复分页条目，合并时按 fid 去重。

### 3. 分类并写 proposal
- 生成 `proposal-r22.json`（结构见 `quarkclouddrive/references/file-batch-organize.md`）：`new_folders` + `operations(move)` + `unplanned`；只移动不改名。
- 规则引擎可参考 `scripts/classifier_engine.py`（`is_atomic_folder` / `match_taxonomy_rules`），但关键词匹配易误伤：**「科学」不得吞掉 思想政治/生物/英语；「生命科学」归生物；「科学思维/科学社会主义/逻辑与思维」归思想政治**。
- 同名同目标的重复项不要放进方案；`unplanned` 里写清原因（`out_of_scope_limit` / `other`）。

### 4. 校验 → 执行 → 回查
```bash
quark-drive.cjs file-organize check  --task-dir <task_dir> --proposal-file <proposal.json>   # 取 plan_digest
quark-drive.cjs file-organize apply  --task-dir <task_dir> --proposal-file <proposal.json> --digest <sha256>
quark-drive.cjs file-organize undo   --task-dir <task_dir>   # 用户反悔时整批撤回
```
- apply 后按 `target_summary` 的目标路径逐层 browse 回查文件数，确认落位。
- 汇报按服务端 `summary` 原值（success/fail/skip），附结果页 `detail_url`；不推断逐文件结果。

### 5. 删除与清理（本链路做不到）
- CLI **不支持删除/回收站**；重复副本、旧版清单、空目录等由 agent 产出**待删除清单**（位置 + 文件夹名 + 文件数 + fid + 确认依据），交用户在夸克端手动删除。
- 重复副本必须先用 `(文件名, 字节数)` 集合完全一致确认，未扫完的 `(1)` 文件夹不得列入删除。
- **交互课件保护红线**：生成非文档待清理清单或执行清理时，必须将交互式数学/教学课件（`.ggb` GeoGebra、`.gsp` 几何画板、`.enbx` 希沃白板等）视同有效教学文档永久保留，**严禁列入待清理清单或删除**。

### 6. 交付物
每轮在 `.work/pan-ingest/` 写两份：`整理报告-YYYYMMDD-RNN.md`（扫描量级、方案、执行结果、未编排、待办）与 `夸克网盘待删除清单-RNN.md`；并在项目记忆追加进度。

---

## 3. 辅助脚本与参考
- 规则分类引擎：`scripts/classifier_engine.py`
- 分类规范：`../../references/TAXONOMY.md`
- 官方 CLI 与整理协议：`../quarkclouddrive/SKILL.md`、`../quarkclouddrive/references/file-batch-organize.md`
- 分享解析（旧）：`scripts/quark_pan_helper.py`、`scripts/quark_web_client.js`（仅作参考，不作为写操作路径）
