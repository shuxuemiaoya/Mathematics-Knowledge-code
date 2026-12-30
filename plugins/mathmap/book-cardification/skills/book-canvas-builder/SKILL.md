---
name: book-canvas-builder
description: >-
  单源正式教材全层级 Canvas（一层全书 / 二层章级极简导图 / 三层节级导图 / 四层课时详图）创建与审计技能（现已统一归属 `book-cardification`）。严格按教材「知识串联」、组织层、教材小结结构图与 focus/concept-ownership（兼容 `讲解性知识点/` 与 `_cardification/cardification-manifest.json`）建图，严格保留手绘节点布局并遵守非教材/教辅/拓展单元禁建 Canvas 红线；数学 KnowledgeGraph 的 BSBSRJA 知识串联总图由 mathmap-linker-agent 发布，教材包保留原始层级和课时映射。
---

# 单源教材 Canvas 创建与审计（book-canvas-builder）

本技能现已整体迁入 `book-cardification`，专职负责**单源正式教材**的 **L1 全书 / L2 章级 / L3 节级 / L4 课时详图** Canvas 创建、增量更新与单源质检（可直接运行于卡片化输出目录 `<book_dir>` `--output .`，自动读取 `_cardification/cardification-manifest.json` 的 `article_reviews`，也兼容已入库单书目录 `--output Mathmap` 或 `KnowledgeGraph` 及历史 `chunking-report.json`）。

> **职责边界**：
> - 本技能只创建**单源教材**的 L1–L4 Canvas；
> - **严禁为 `exercise-tree`、同步练习、课后作业、试卷、无知识来源或纯题型占位分组生成 `.canvas`**；
> - 单源 Canvas 迁移入 `Mathmap/canvas/` 及融合全库 `知识串联/` 知识点至全局总图 `Mathmap/canvas/miaomathmap.canvas`，由 `mathmap-linker-agent`（`mathmap-canvas-fusion` 技能）专职负责。

## 按场景加载范本

| 场景 | 参考范本 | 常用脚本 |
| :--- | :--- | :--- |
| **视觉美学与强逻辑拓扑总则（必读 · 对标 `mathmap.canvas`）** | [Canvas 视觉美学与强逻辑拓扑规范（v3）](references/canvas-style-and-logic-rules.md) | `scripts/canvas_updater.py`、`scripts/canvas_audit.py` |
| **单源全层级一键建图（四层→三层→二层→一层+索引+课时属性）** | 全套手绘范本 | `scripts/canvas_updater.py <book_dir> --output . --mode full-scope --system "<体系名>"` |
| 四层及更深课时详图 | [课时 Canvas 手绘范本](references/lesson-canvas.md) | `scripts/canvas_updater.py --mode lesson` |
| 二层章级导图（结合小结结构图与三层知识点骨架） | [二层章级导图极简规范](references/chapter-canvas.md) | `scripts/canvas_updater.py --mode full-scope` / `build_chapter_canvas_update` |
| 三层节级导图（学后复习与重点总览） | [三层节图导图范本](references/section-canvas.md) | `scripts/canvas_updater.py --mode attach-concepts` / `--mode batch-attach-concepts` |
| 命名、课时属性与链接规范 | [单源命名与链接规范](references/master-canvas.md) | `scripts/canvas_audit.py`、`scripts/canvas_updater.py --mode master-links` |

## 执行流程

### 1. 只读巡检与目标定位
先运行只读巡检确认目标画布归属、缺项和风险：

```bash
python3 scripts/canvas_audit.py /Users/oven/Documents/ovenmathmap \
  --scope "<目标目录或画布路径>" --report /tmp/canvas-audit.json
```

定位目标画布优先级：
1. 用户显式指定路径；
2. 课时 YAML `canvas` 属性中与当前课时 `knowledge_ids` 覆盖相符的详图（若课时仍指向三层节图，从该三层图对应入口或 `canvas-registry.json` 的 `scope_paths` 定位四层详图）；
3. 新图统一命名为 `Mathmap/canvas/<实际层级>/<教材>/canvas-<内容名称>.canvas`（去编号、去 ID、去哈希；同层重名按父章节目录消歧）。

### 2. 前置核验重点与精炼公式（三、四层共同前提）
排布或更新三、四层画布前，对每个入图知识点：
1. 按稳定 `KID` 读取 `Mathmap/.mathmap-linker/`（`article-reviews/<KID>.json` / `concept-ownership/<KID>.json`）中的唯一 `重点-*.md` 及有序公式清单，并核验目标文件真实存在于 `Mathmap/概念或公式/`；
2. 遵循「**高层只要导航节点；底两层（三层/四层）骨架仅源自 `知识串联/` 链接，节点内部下方嵌入重点与至多 1 条简洁不重复公式**」原则；
3. **重点尚未独立提取时，先交给模块二（`mathmap-content-repair`）或概念提取流程落盘并写入 `concept-ownership/<KID>.json`**，绝不用 Canvas 中的裸公式文本卡替代独立概念文件。

### 3. 按层级更新内容与保护手工布局
- **顶层（`mathmap.canvas`、`一层`）**：仅放置下层 Canvas 入口与全书/总图导航节点，**严禁出现任何 `.md` 原子链接或嵌入**。
- **二层章级导图（遵循 [二层章级导图极简规范](references/chapter-canvas.md)）**：
  - 顶栏至多 3 卡（章标题含下层三层 Canvas 及拓展/小结 `.md` 链接、返回一层卡、可选 `复习参考题` 卡）；拓展/小结单元（`阅读与思考`/`探究与发现`/`小结` 等）**不新建三层或四层 Canvas**；
  - 正文采用**自上而下极简树状结构复刻教材「小结知识结构图」**（第 1 行 `y=130` 可选主主题 → 第 2 行 `y=300` 节级三层 Canvas 入口 → 第 3–4 行 `y=454/584` 2–8 字精炼短名核心 `知识点/` 卡，同节水平净距 `dx = 50px`，支持横排条与竖排紧凑短卡，层级边默认无箭头，仅教材标注的双向/因果关系加箭头），**禁用 `group` 分组框、禁用节点 `color` 彩边/彩底、严禁 `![[...]]` 嵌入及 `概念或公式/`/`重点/`/`问题袋/`/普通 `习题/` 节点**。
- **四层课时详图**：
  - 顶栏 3 张无连线卡：带教材编号标题卡（`700×130`）、返回上层卡（`380×100`）、课时专属练习入口卡（仅取 `本节练习` / YAML `相关练习组织`，绝不取整节范围关联）。
  - 正文 4 列标准化网格排布（跨列净距 **`dx = 250px`**，同列纵向净距 **`dy = 60px`**）：左列思考/探究/情境引入 → 第 2 列知识点（`width = 330`, `height = 200..265`） → 第 3 列教学例题 `Q*` 与后置思考 → 第 4 列可选 `小提示/`（随课时、例题或解析自动挂载）；支持通过 `--layout-spec` 传入 LLM 审定的拓扑逻辑连线；独立骨架节点仅源自课时笔记 `知识串联/` 中的链接（及例题/解析 `小提示/`），**严禁在知识点外另建 `概念-*`/`公式-*`/`重点-*` 独立方块**。
  - 每个知识点卡片内部第二行起用 `![[...]]` 嵌入其 `重点`（及至多 1 条 `<=2` 行、`<=140` 字且不与重点重复的核心 `公式`）。
- **三层节级导图**：
  - 顶栏：节标题合并卡（内置 `[课时详图]` 链接，禁放顶栏外散落详图卡）、返回二层章图卡、**本节原始整节习题入口**（每张三层必有）、可选 1 句精炼复习提示。
  - 正文去噪与强逻辑树：在四层基础上**省去例题 `Q*`、`小提示` 与局部单点思考**，严格执行 [视觉美学与强逻辑拓扑规范](references/canvas-style-and-logic-rules.md)——以 **`dx = 250px` / `dy = 60px`** 标准间距按 `--layout-spec`（或先修依赖）构建前向 DAG，自动执行**传递约简（剔除冗余跨列弦）**、**2-pass 重心法消交叉**与**父子垂直居中对齐**；常规推演边默认沉静无色灰线并自动剔除「递进/延伸」等泛标签，仅在关键数学转化边保留暖橙 `color: "2"` 与 `<= 5` 字精炼方法词；首位可放小节级 `情境引入-*` 或**嵌入式前置基础知识点全卡 `![[Mathmap/知识点/...]]`**（仅作前提入口并连向本节核心知识点，免重复内嵌 `重点`），其余知识点卡片内部下方直接嵌入核验 `重点`（及至多 1 条核心 `公式`），禁止外挂独立概念/公式方块。
- **手工保护与碰撞避让**：
  - 更新既有画布时按实际解析后的目标路径匹配已有节点，**100% 保留其 ID、坐标、尺寸、颜色、手工文案与连线**；凡已手工在 `知识点` 节点内嵌入 `概念或公式/` 的卡片，严格保持原文与尺寸不覆盖；
  - 新增节点使用唯一 16 位小写十六进制 ID，并通过包围盒碰撞检测避开所有现有节点；
  - 写前先 `--dry-run` 预览，加 `--apply --backup <dir>` 事务落盘。

### 4. 验收门禁
写后必须确认：
1. JSON 合法，节点与边 ID 全部唯一，所有边端点存在；
2. 每张卡的目标文件与锚点真实存在，无多余节点重叠，无反向回穿边或跨列冗余弦，无标签压字；
3. 顶层（总图/一层）零 `.md` 原子链接；二层零 `group`/零 `color`/零嵌入且仅含下层入口、拓展/小结、`复习参考题` 与纯 `知识点/` 骨架；三、四层骨架 100% 源自 `知识串联/` 且无外挂独立 `概念或公式/` 方块，每个 `知识点` 卡片内部下方均嵌入核验 `重点`；
4. 重复运行 `--dry-run` 零变更，且 `git status --porcelain` 无范围外意外删除；样式大改后须做全图/局部渲染截图视觉复核。

## 课时拆分必须同步拆分四层画布

已审核为不同教学目标的正课课时，必须分别对应独立四层 Canvas，不能只拆 Markdown、改图标题或设置 `shared_lesson_canvas` 就宣告完成。同步核对每张图的 `scope_key`、知识点/例题/后置问题/趣味知识归属、该课时专属练习入口、三层图的两个课时入口和组织页 `canvas` 属性；不得让应用例题继续挂在前一课时的几何性质骨架下。

保护手工布局通过备份并迁移所属节点原对象实现：保留其 ID、坐标、尺寸、颜色和用户文案；各图内部连线原样保留。跨边界连线由 LLM 逐条审核，记录原边、数学依据及必要的先修入口/替代边，不能盲目保留造成悬空端点，也不能为了保留一条跨界线继续共用整图。先 dry-run 与可验证备份，写后检查节点归属、边端点、上下层导航及实际显示。

共用 Canvas 仅能来自用户明确要求或已存在的独立审核，不能作为课时拆分的默认替代。历史 `scope_keys` / `shared_lesson_canvas: true` 只描述旧状态，不能证明当前拆分已完成。`canvas_audit.py` 对两个不同课时仍指向同一四层图报告 `distinct_lessons_share_l4_canvas`；确需保留共用图时，必须在 `mathmap.shared_lesson_canvas_approval` 记录 `authorization: "user-explicit"` 或 `"reviewed-existing"`、`review_method: "llm"`、具体 `reason` 及完整 `lesson_keys`，只写共享标记或标题不放行。
