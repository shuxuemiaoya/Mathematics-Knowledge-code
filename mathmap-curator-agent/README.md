# MathMap Curator Agent (`mathmap-curator-agent`)

专职更新、检查与优化 `/Users/oven/Documents/ovenmathmap/Mathmap` 知识图谱库的独立 Agent / Plugin（同时兼容 Antigravity 与 Codex）。

## 模块概览

1. **模块一 · Canvas 更新与优化 (`mathmap-canvas-updater`)**
   - 迁移并升级自 `ovenmathmap-app/skills/mathmap-lesson-canvas`。
   - 支持四层课时详图（三列单链接范本 + 知识点下方重点概念卡 + 独立练习入口）、三层节级导图（小节情境引入首位 + 知识关系边 + 整节习题/探究入口 + 重点概念卡）、总图（`mathmap.canvas`）链接下沉与命名属性规范化。
   - 完整保留手工节点 ID、坐标、尺寸、批注与连线，自动碰撞避让。
2. **模块二 · 切分与文档修正 (`mathmap-content-repair`)**
   - 沉淀自第二章全章优化与 11 次实战修复经验，覆盖 10 类高频切分与文档缺陷的自动召回与 LLM 审核事务修复。
   - 覆盖七类原子（`Q/A`、`K`、`P`、`C`、`R` 约定与规定、`T` 小提示含生活类比）与独立课后练习组织页，保障拆出即回嵌、防覆盖、台账续号与备份回滚。
3. **模块三 · 链接与双向引用治理 (`mathmap-link-optimizer`)**
   - 公式与代码块感知的全库断链、标题锚点、附件及改名残留审计。
   - 分层精简 YAML 反向引用属性同步（`被引用`、`被题型引用`、`被画布引用`，默认排除海量原子习题），内置防环与断链自愈机制，严格幂等。
4. **模块四 · 文件命名与静态元数据属性规范化 (`mathmap-schema-normalizer`)**
   - 习题保持 `Q<学科码><编号>.md`，解析统一为 `A<学科码><题号>-<2位解析序号>.md` 并联动更新 `answer_ids`、正文嵌入与 `exercise-number-ledger.json`。
   - 保护 `题型/` 与 `知识串联/` 树状目录命名；为 `知识点/`、`小提示/`、`概念或公式/`、`约定与规定/`、`问题袋/`（按来源活动栏目确定前缀）与 `canvas/` 统一 `类型-名称` 前缀并单遍 O(1) 原子重写全库链接、Canvas 与 `.mathmap-linker/` 登记表。
   - 仅规范化静态固有 YAML 属性（补齐 `knowledge_number`/`引出知识点`/`knowledge_ids`、清理 v1 遗留键、统一键序），与模块三的反向引用属性严格正交、互不覆盖。

## 常用 CLI 命令

所有脚本均为零第三方依赖的纯 Python 3 标准库实现，默认只读 `--dry-run`：

```bash
# 1. 内容与切分诊断召回
python3 scripts/content_audit.py /Users/oven/Documents/ovenmathmap \
  --scope "Mathmap/知识串联/人教A-选择性必修第一册/第二章 直线和圆的方程" \
  --report /tmp/content-audit.json

# 2. Canvas 巡检（含重叠/断链/缺概念卡/红线检查）
python3 scripts/canvas_audit.py /Users/oven/Documents/ovenmathmap \
  --scope "Mathmap/canvas" --report /tmp/canvas-audit.json

# 3. 断链与改名残留巡检
python3 scripts/link_audit.py /Users/oven/Documents/ovenmathmap \
  --report /tmp/link-audit.json

# 4. 双向反向引用同步预览（--apply 才实际写入）
python3 scripts/backlink_sync.py /Users/oven/Documents/ovenmathmap \
  --dry-run --report /tmp/backlink-plan.json

# 5. 文件命名与静态属性只读审计及干跑预检
python3 scripts/schema_audit.py /Users/oven/Documents/ovenmathmap \
  --report /tmp/schema-audit.json
python3 scripts/schema_normalizer.py /Users/oven/Documents/ovenmathmap \
  --all --dry-run --report /tmp/schema-plan.json
```

## 运行单元测试

```bash
python3 -m unittest discover -s tests -v
```
