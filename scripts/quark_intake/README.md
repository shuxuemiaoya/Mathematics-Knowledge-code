# 未分类文档入库流水线（第 21 轮起）

对网盘根目录 `未分类/` 执行「扫描 → 预检 → 确认 → 入库 → 更新清单」，规则见《夸克网盘整理规则说明.md》第六节 I1–I5。

## 步骤

```bash
cd /Users/oven/Documents/Mathematics-Knowledge-code

# 1. 列出「未分类」顶层条目（browse 输出存到 .work/quark-intake/top.json）
#    按需更新 top.json: [{"fid","filename","parent_fid"}, ...]

# 2. 递归扫描（BFS，按目录缓存到 .work/quark-intake/dirs/，默认深度 4）
python3 scripts/quark_intake/scan_tree.py 4

# 3. 文档判定 + 分类预检（生成 .work/quark-intake/proposal-review/proposal-review.json）
python3 scripts/quark_intake/build_intake_proposal.py

# 4. 初始化 file-organize 任务目录，然后生成方案 + check（只读）
NODE=~/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node
CLI=~/.gemini/config/plugins/pan-materials-organizer/skills/quarkclouddrive/scripts/quark-drive.cjs
env -i HOME=/Users/oven PATH=/usr/bin:/bin:/usr/sbin:/sbin ANTIGRAVITY_AGENT=1 $NODE $CLI \
  file-organize init --base-dir "$PWD/.work/quark-intake" --session-id "1797900000-intakeX" --session-input "未分类文档入库"
python3 scripts/quark_intake/intake_batch.py .work/quark-intake/organize-XXXXXX 1797900000-intakeX intakeX

# 5. 确认预检无误后执行入库
python3 scripts/quark_intake/intake_batch.py .work/quark-intake/organize-XXXXXX 1797900000-intakeX intakeX --apply

# 6. 更新清单（总览 md/csv、未分类入库清单 md/csv）
#    注意先把新一批 proposal 路径加进 update_manifests.py 的 PROPS
python3 scripts/quark_intake/update_manifests.py
python3 scripts/quark_intake/rebuild_tree_manifest.py
```

## 判定口径

- **文档类**：扩展名在 `DOC_EXTS`（pdf/doc/docx/ppt/pptx/xls/xlsx/txt/…）内；夹内「推广图片」（jpg/png 且名含 打印/包邮/加群/走丢/下单/免费资料/关注/领取）忽略；含视频/音频/压缩包/无扩展名等 → 不入库。
- **分类**：学段唯一 + 学科唯一（多学科或缺失 → 留未分类）；模块（课本 / 课堂同步 / 总复习）；子类（品牌教辅 / 试卷 / 讲义 / 专题 / 其他）。
- **教辅整夹入库**：目标父路径止于 `教辅/`，具体书名随来源文件夹保留。品牌或合集留在未分类，按子目录及封面核实后逐套提案。旧方案若含品牌父层，须重新生成并审核。
- **无法分类 / 非文档 / 空目录** → 留在 `未分类/`，写入《夸克网盘未分类入库清单》的剩余明细表。
- 入库通过 `file-organize apply` 执行，30 天内可撤回；任务目录保留在 `.work/quark-intake/`。
