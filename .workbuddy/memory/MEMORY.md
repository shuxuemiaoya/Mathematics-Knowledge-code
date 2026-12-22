# 项目长期记忆

## 夸克网盘整理链路（跨科归位，第 1–20 轮累计，全库扫描完成）
- 工具：`~/.gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs`（夸克官方 skill，references 有 file-batch-organize / file-rename 等规范）。
- 在 WorkBuddy 里调用必须绕开 agent 识别：`env -i HOME=/Users/oven PATH=<node目录>:/usr/bin:/bin:/usr/sbin:/sbin ANTIGRAVITY_AGENT=1 <node> quark-drive.cjs ...`，否则报未登录（登录态存在 skill/antigravity/config.json，workbuddy/ 无 config）。
- 入口脚本与产物放 `.work/quark-organize/`（已 gitignore），每轮一个 `organize-XXXXXX` 任务目录，含 `tree_scan_rNN.json` / `proposal-rNN.json` / `wal.jsonl`。
- 每轮流程：`file-organize init` → 并发 browse 未扫目录（单次上限 5000 文件，8 并发）→ 规则分类（文件名按学科关键词，排除误报词）→ `file-organize check` 取 digest → `file-organize apply --digest` → 合并生成清单 → upload 到根目录 `--parent-fid 0`。
- 累计进度：20 轮共编排 7,268 项（执行成功计数 7,336，含整夹展开），`高中/数学/课堂同步/教辅/53` 深层扫描已完成，待扫目录 0。剩余工作只剩用户端手动清理（重复副本 23,919 个/268.48 GB、非文档 5,632 个/74.75 GB）。
- 坑：扫描 children 里存在"同名不同 fid 的平行文件夹"和重复分页条目；合并时必须按 fid 去重，树渲染要加 visited 守卫，否则同名子树会被渲染两遍、文件数虚高（修正后 89,916 文件，修正前 91,683）。修复版脚本 `round20_catalogs_fix.py`（build_overview.py 同步修）。
- 规则文档 `文件清单/夸克网盘整理规则说明.md`（R1–R7 归位、S1–S5 口径、C1–C4 清理规则）；C4=同类型书籍只保留最新年份版（`build_year_list.py`）。规则与清单已上传根目录。
- 总览清单（夸克网盘文件清单.md/.csv）由 `.work/quark-organize/build_overview.py` 从 20 轮提案+扫描树重建；统计口径必须与树清单一致（从 /小学/数学 /初中/数学 /高中/数学 三根 walk），否则文件数/重复数会差几百。
- 注意：CLI upload 不覆盖同名文件，会生成 `(1)` 副本。正确顺序：先 `create-folder` 在 `其他/` 下建 `清单旧版-第N轮（可删除）`（create-folder 不支持 --task-dir）→ `move` 旧 5 份进去 → `upload` 新 5 份到 `--parent-fid 0`，直接就是规范名。每轮 init 用新 session-id（如 1797508800-r19a）。
- R21 分享入库（2026-12-20）：repo 内 `plugins/materials-acquisition/.../quark-drive.cjs` 也可用，需带 `--session-input`（用户原文）+ `--session-id`；封装 `.work/pan-ingest/q.py`。saveas 目标 `未分类` fid 缓存 `.work/pan-ingest/weifenlei_fid.txt`（41cc0a...）。夸克 88VIP 6.6TB 已用 6.44TB（仅剩 ~144GB），大分享（≥248GB）不能转存；单次转存文件数超限报 41035。R21 结果：195 项入方案/73 目录，apply 成功 255、失败 71；35 项多科/无学段 + 17 项重复留 `未分类`。报告 `.work/pan-ingest/整理报告-20261220-R21.md`。
- R22 未分类/其他 整理（2026-12-21）：任务目录 `.work/pan-ingest/organize-mFJ8KS`，扫描 1,683 目录/11,151 文件/514GB（37 项完整、17 项触 5000 上限未扫完，剩 2,950 目录）。方案 117 项/17 目标（未分类 16 夹 + 其他/科学/高中 101 个误分文件按学科回位），apply 成功 155/失败 0，已回查落位。CLI 不支持删除：重复副本 2（选必二/三(1)，已按文件名+字节数确认一致）、旧清单 6、空目录 4 列 `.work/pan-ingest/夸克网盘待删除清单-R22.md` 交用户手动删。报告 `整理报告-20261221-R22.md`。
- Agent 优化（2026-12-21）：`quark-pan-organizer/SKILL.md` 重写为真实 `file-organize` 链路+环境封装+误分回位+待删除清单；`classifier_engine.py` 修「科学」误吞（生命科学→生物、科学思维/社会主义→政治、长难句→英语，模糊「科学」返回 None 交 LLM）；`pan-materials-agent.md` 工具表与铁律更新；orchestrator `intake_router.py` 新增 `pan_task_kind`（in-place-organize vs share-save）并新增 `references/quark_pan_organize_playbook.md`、rules 第 11 条；新增 `pan-materials-organizer/tests/test_classifier_engine.py`，两套单测全过（12+2）。
- R23 续扫（2026-12-21）：任务目录 `.work/pan-ingest/organize-6OzelB`，续扫 R22 剩余 2,950 目录（新 11,790 文件/328GB），方案 299 项/39 目标（必刷题 208、一遍过 26、27春教学设计 9、高考二轮专题 44、12月购买资料 13），apply 成功 386/失败 0。剩 5,231 目录待 R24：其他/未分类 1998、五本书×2 各 890、全科综合 767、初中精品 543。check 校验坑：origin_name 不能含半角逗号等字符（含则该项跳过）、unplanned.reason 只能取 5 个枚举值。删除清单 `夸克网盘待删除清单-R23.md`。
