---
name: quark-pan-organizer
description: 夸克网盘初高中教育文档智能归类与整理技能。支持夸克分享链接解析转存、网盘内（未分类/其他等）存量文件的批量归类归档、教辅目录扁平化、套系原子文件夹防拆分保护、重复文件按页数与体积取舍、未分类降级与待删除清单交付。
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
   - 教辅扁平化：`教辅/` 下**直接放各个教辅（单本/套系）文件夹，文件夹名即教辅自身名称**；严禁再按品牌/系列建容器层，例如禁止 `教辅/53/高中曲一线53系列/53高考总复习`、`教辅/必刷题/<书名>`，正确为 `教辅/53高考总复习`、`教辅/2026版《初中必刷题》数学 RJ 7上`。品牌词（53、必刷题、万唯、天星教育等）只用于识别，不用于建目录。
2. **多学科成套资料**：跨学科打包的成套教辅（名校课堂预习高手、天星一遍过、金考卷特快专递 9 科等）→ `其他/全科综合/{学段}/{品牌}`（品牌：天星教育 / 其他品牌）；视频课、软件工具 → `其他/工具软件`；跨学科单册 → 学科 `其他/` 或 `其他/未分类`，拿不准不硬塞。
3. **原子文件单元防拆分（套系完整性）**：
   - 包含正文、答案、狂K重点的套系单书文件夹（如 `一数常规版2026电子版`、`2025-2026《金版教程》导学案-数学-选择性必修第一册-A版`、`2026 八上必刷题 北师大数学`）为不可拆分原子单元，移动时作为整体直接迁入 `教辅/`，绝对禁止打散，也不再套品牌父层。
4. **双层决策与未分类降级**：
   - 规则无法判定时调用 LLM 推理判定；若仍无法判定，统一放入 `其他/未分类/`。
5. **误分回位检查**：整理 `其他/` 下按宽泛关键词收进来的目录（典型：`其他/科学/` 曾把政治「科学思维」、生物「生命科学」、英语「长难句」等误收）时，逐文件按学科关键词回位到对应学段学科，无法判定的留在原处，不要整夹照搬。
6. **重复文件取舍（页数优先、体积其次）**：
   - 同一教辅的多份副本/`(1)`/重复嵌套/同书不同版本只保留一份：**优先保留页数更多的**；页数相同或读不到页数时，**保留文件字节数更大的**；页数与体积都相同则保留路径更规范/已在目标目录的一份；仍无法判断就两份都留交用户二选一，不擅自删。
   - 体积明显偏小的试读/样章版、缺页版不得胜过完整版；辅助函数见 `scripts/classifier_engine.py` 的 `choose_duplicate_keeper` / `rank_duplicate_candidates`。
   - CLI 不支持删除，淘汰项写入待删除清单并注明保留项与被清理项的页数、大小、依据。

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

### 2. 并发扫描并构建现有目录树索引（只读）
- 先 `browse --parent-fid 0 --all` 定位根目录结构，再对源目录（如 `未分类/`、`其他/`）和**目标学科子树**（如 `高中/`、`初中/`、`小学/`）逐层 BFS `browse --parent-fid <fid> --all --task-dir <task_dir>`，8 并发。
- **单次扫描上限约 5,000 文件**：触顶即停，记录未展开目录到 `pending.json`；未扫完的顶层项本轮保持原位、在方案里标 `out_of_scope_limit`，不得臆测其内容。
- 扫描结果落盘 `scan_state.json`（`browsed` / `files` / `errors`），文件名、大小与 `subdirs` 都要留，并用 `classifier_engine.build_tree_index(scan_state)` 构建 `CloudTreeIndex`（若参考了历史文件树清单，写 `proposal` 前必须对拟落位/拟建夹的目标父目录做实时 `browse` 核实 `fid`）。
- `browse` 的 children 里可能有同名不同 fid 的平行文件夹或重复分页条目，合并时按 fid 去重。

### 3. 基于现有目录树确认落位与建夹，生成 proposal
遇到新文件/新文件夹时，严禁脱离现有目录树硬编码路径，按以下顺序调用 `classifier_engine.confirm_placement` / `plan_quark_organize`：
1. **预检与字符规范化**：过滤含非文档（交互课件 `.ggb/.gsp/.enbx` 属于有效文档白名单）或空夹；检测含半角 `,` 等 `check` 会拒收的文件名，提前在 `new_name` 替换为全角 `，`。
2. **先查同科现有目录树（Tree Grounding）**：在 `{学段}/{学科}/**` 现有树检索是否已有同名/归一化等价的**书夹、专题夹或出版社夹**；命中则直接绑到既有 `fid`（撞名转 C5 判重），不再另建新夹。
3. **规则 → `summary` → 附带现有树的 LLM 推理**：
   - 规则引擎参考 `scripts/classifier_engine.py`（`is_atomic_folder` / `match_taxonomy_rules`），关键词注意：**「科学」不得吞掉 思想政治/生物/英语；「生命科学」归生物；「科学思维/科学社会主义/逻辑与思维」归思想政治**。
   - 若规则无法高置信判定（返回 `needs_summary`），先调 `quark-drive.cjs summary` 获取内容摘要；仍需推理时调用 `build_llm_classification_prompt(..., existing_tree=tree, summary_text=...)` 让 LLM 基于现有目录树选择落位；仍无法断定则留在 `其他/未分类/`。
4. **新建文件夹门禁（Reuse-Before-Create）**：
   - 路径通过 `tree.resolve_path` 绑定到实时 `fid`：若目标夹或等价别名夹（如 `二轮复习`↔`二轮`、`专项复习`↔`专题`）已存在，直接把 `operations[].to` 指向该已有 `fid`，**严禁写入 `new_folders`**；
   - **L1/L2/L4 封闭层级与教辅扁平化**：`教辅/` 下直接放各教辅文件夹，**不得在 `教辅/` 下新建品牌/系列目录**；
   - **同批配套聚合 vs 孤立单文件**：同批散落 ≥2 个同书配套单文件（主书+答案+狂K重点）聚合并新建 1 个原子书夹；孤立单张试卷/讲义/专题直接落入现有/标准叶夹，**禁止新建 1 文件空壳夹**；孤立单本整书教辅按 `教辅/` 一书一夹习惯建同名书夹，单册课本优先匹配/按出版社入 `课本/<出版社>/`。
   - **跨模块防重复建夹**：同 `(学段, 学科)` 其他模块已有同名书夹时阻断新建并列入 `unplanned` 提示归并。
5. **存量品牌层扁平化**：遇到 `教辅/<品牌>/<系列>/<教辅名>`（如 `教辅/53/高中曲一线53系列/53高考总复习`），把最内层实际教辅单元整体上移到 `教辅/<教辅名>`；清空后的品牌/系列空壳目录写入待删除清单，不把品牌容器本身搬来搬去。
6. 生成 `proposal-rNN.json`（`new_folders` 只声明缺失的最小增量路径 + `operations(move)` + `unplanned`，`reason` 仅用合法枚举值）。

### 3.1 重复文件取舍（写进待删除清单）
- 重复组（同名副本、`(1)`、重复嵌套、同书不同版本）按 **页数多 > 体积大** 选唯一保留项：先比页数，页数相同/无法读取再比字节数；仍相同保留路径更规范/已在目标目录的一份。
- 可用 `classifier_engine.choose_duplicate_keeper([{...pages,size}])` 排序；本地 PDF 页数可用 `estimate_pdf_page_count(path)` 估算，取不到则降级按体积判断并在清单注明。
- 保留项与被清理项都要写清页数、大小、路径与依据；未展开的 `(1)` 目录不得判重。

### 3.2 文件与文件夹命名规范化流程（读取前 3 页 + 极简目录名）
遇到命名不规范或信息缺失的文件/文件夹时，通过 `scripts/doc_namer.py` 执行命名规范化（与移动同批走 `file-organize` `new_name`，或就地走 `quark-drive.cjs rename` 批处理）：
1. **文件读前 3 页定名**：
   - **`<= 50 MB` 云端文件或本地文件**：调用 `read-file`（或本地读取）并用 `doc_namer.standardize_local_file(path, max_pages=3)` 提取封面、版权页与目录（支持 `.pdf` / `.docx` / `.doc`）；
   - **`> 50 MB` 云端大文件或扫描件**：调用 `quark-drive.cjs qa --fid-list <FID> --query <build_quark_qa_naming_query>`（遵循 `assistant.md` ≤100 FID 上限与不自动重试规则），由网盘 AI 读取封面与前 3 页提取要素；
   - **标准文件名格式**：`{双年份学年} {名字} {学段学科} {年级或分册}（{版本}）[ {角色}].{ext}`，例如：`2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.pdf`（同夹内的答案解析/狂K重点在版本括号后加空格角色词以免碰撞；单年份如 `2027版`/`2026秋` 换算为 `2026-2027`，`2026版` 换算为 `2025-2026`）。
2. **文件夹极简命名**：
   - 调用 `doc_namer.standardize_folder_name` 剥离学段学科、分册、版本与格式/营销词，**文件夹名尽量简短，最多为「年份 + 名字」（如 `2026-2027 教材帮`），专题/长期系列可仅保留「名字」（如 `高中数学二级结论`）**；
   - 同系列同年份不同分册合并入同一个 `年份 名字` 文件夹，内部用各分册标准文件名区分。
3. **预览确认与执行**：
   - 就地批量改名用 `doc_namer.build_quark_rename_batch` 检查 `(parent_fid, new_name)` 零碰撞，展示「原名 → 新名」对照预览并获用户确认后执行 `quark-drive.cjs rename`（30 天内可 `rename-revert`）。

### 4. 校验 → 执行 → 回查
```bash
quark-drive.cjs file-organize check  --task-dir <task_dir> --proposal-file <proposal.json>   # 取 plan_digest
quark-drive.cjs file-organize apply  --task-dir <task_dir> --proposal-file <proposal.json> --digest <sha256>
quark-drive.cjs file-organize undo   --task-dir <task_dir>   # 用户反悔时整批撤回
```
- apply 后按 `target_summary` 的目标路径逐层 browse 回查文件数，确认落位。
- 汇报按服务端 `summary` 原值（success/fail/skip），附结果页 `detail_url`；不推断逐文件结果。

### 5. 删除与清理（本链路做不到）
- CLI **不支持删除/回收站**；重复副本、旧版清单、空目录、扁平化后留下的品牌/系列空壳等由 agent 产出**待删除清单**（位置 + 文件夹名 + 文件数 + fid + 确认依据），交用户在夸克端手动删除。
- 重复副本取舍按上文 3.1：**优先保留页数多、文件体积大的那一份**，淘汰项写明对比数据（页数/字节数）与依据；未扫完的 `(1)` 文件夹不得列入删除。
- **交互课件保护红线**：生成非文档待清理清单或执行清理时，必须将交互式数学/教学课件（`.ggb` GeoGebra、`.gsp` 几何画板、`.enbx` 希沃白板等）视同有效教学文档永久保留，**严禁列入待清理清单或删除**。

### 6. 交付物
每轮在 `.work/pan-ingest/` 写两份：`整理报告-YYYYMMDD-RNN.md`（扫描量级、方案、执行结果、未编排、待办）与 `夸克网盘待删除清单-RNN.md`；并在项目记忆追加进度。

---

## 3. 辅助脚本与参考
- 规则分类引擎：`scripts/classifier_engine.py`
- 前3页读取与命名规范器：`scripts/doc_namer.py`
- 分类规范：`../../references/TAXONOMY.md`
- 官方 CLI 与整理协议：`../quarkclouddrive/SKILL.md`、`../quarkclouddrive/references/file-batch-organize.md`
- 分享解析（旧）：`scripts/quark_pan_helper.py`、`scripts/quark_web_client.js`（仅作参考，不作为写操作路径）
