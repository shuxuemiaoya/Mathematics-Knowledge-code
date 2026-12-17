# 课本切分包零篡改导入（`book-chunks-v2`）

本流程专用于消费 `book-llmwiki-chunks-agent` 产出的 11 目录标准切分包及 `chunking-report.json`。

## 核心铁律

1. **严禁随意改变上游切分内容（`preserve-chunks-verbatim/v1`）**：
   - 禁止删改、润色、重切、合并段落或注入管理导航分节；
   - 仅允许机械完成：全局 ID 分配（`K`/`C`/`H`/`P`/`R`/`T`/`Q`/`A<学科码><题号>-<2位>`）、相对路径与附件池路径重写、YAML 键规范化以及跨源复用时按 `## <来源名称>` 原样保留全文；
   - 每次规划自动运行 `chunk_verbatim_guard.verify_verbatim_body`，发现任何非链接字符变动立即阻断（`chunk_body_mutated`）。
2. **发现上游问题一律退回，不私自改正文**：若校验或人工复核发现切分瑕疵，生成 `upstream-defect-report.json` 交由总控 `mathmap-pipeline-orchestrator` 打回 `book-llmwiki-chunks-agent` 修复。
3. **零 Canvas 输出**：本流程不生成任何 `.canvas` 文件，入库完成并同步 `concept-ownership/` 与 `article-reviews/` 后，交由 `mathmap-curator-agent` 构建全层级 Canvas。

## 标准命令

```bash
# 1. 只读预检（不消耗编号台账，不写磁盘）
python3 scripts/import_book_chunks.py \
  /Users/oven/Documents/ovenmathmap \
  <chunk_out> \
  --output Mathmap \
  --plan-out /tmp/chunks-import-plan.json

# 2. 预检零错误、零冲突后事务落盘（自动备份，失败全量回滚）
python3 scripts/import_book_chunks.py \
  /Users/oven/Documents/ovenmathmap \
  <chunk_out> \
  --output Mathmap \
  --apply \
  --plan-out /tmp/chunks-import-result.json

# 3. 重复只读预检验收严格幂等（create == 0, update == 0）
python3 scripts/import_book_chunks.py \
  /Users/oven/Documents/ovenmathmap \
  <chunk_out> \
  --output Mathmap \
  --plan-out /tmp/chunks-import-repeat.json
```
