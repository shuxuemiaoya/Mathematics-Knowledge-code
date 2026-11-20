# Mathmap 多层级知识 Canvas

正式教材／知识体系导入包括这一图谱步骤。Canvas 使用小写根目录 `canvas/`，知识和组织笔记仍保留在原目录，不复制成画布专用原子。

| 目录 | 内容 |
| --- | --- |
| `canvas/一层/` | 书籍和学科概览，打开各章知识图谱；来源编排与语义连线分开标注 |
| `canvas/二层/` | 章主干，展示本章知识和概念、审核关系及下层节入口 |
| `canvas/三层/` | 节详图，展示本节知识和概念、审核关系及下层细分入口，并能返回上层 |
| `canvas/四层/` 及更深层（`五层/`、`六层/`、`七层/`、`八层/`……） | 节以下更细的知识点层级详图，层数不设上限，按真实知识层级递归生成，链接对应知识与概念文件并能逐级返回上层 |

按真实知识点层级生成；无下层组织时不虚构层级。Canvas 仅包含知识点层级：习题体系来源（`exercise-tree`，如专题刷题书／题型书）、纯练习、作业及没有知识的来源不生成 Canvas。`canvas/索引.md` 提供全书入口。

## 执行

完成选定来源的原子入库后，在 Agent 根目录执行：

```bash
python3 scripts/generate_canvas_layer.py <vault> --output Mathmap --source-id <source-id> --report canvas-plan.json
python3 scripts/generate_canvas_layer.py <vault> --output Mathmap --source-id <source-id> --apply --report canvas-result.json
python3 scripts/generate_canvas_layer.py <vault> --output Mathmap --source-id <source-id> --report canvas-repeat.json
```

`--source-id` 可重复；省略时处理全部已登记来源。默认只读规划，不消耗原子编号。先检查计划，写入后在新进程重复规划应零变更。图谱与书目、原子入库都是完整任务的验收项；不触发 Wiki 编纂或网站发布。

用户指定导入来源中**已有的 Canvas 文件**时，使用 `scripts/import_source_canvases.py <vault> --source <source-id>=<课本相对目录> --report source-canvas-plan.json`，检查后加 `--apply`。`--source` 可重复。按来源 `canvas-index.json` 的层级，将原图放在各层 `<体系>/来源图谱/`，保留节点、连线和布局，只迁移链接；与上述登记原子投影图分别保存，入口为 `canvas/来源Canvas索引.md`。依靠已审核的精确节点映射链接入库笔记，无法对应的组织／资源链接保留可用的来源入口；不推测新身份或数学关系。没有原图的来源不补造。源索引旧哈希如与当前清单不同，会在独立 `source-canvas-registry.json` 中如实记录；它不是当前数学内容已重新审核的声明。已发布原图的手工改动与来源更新冲突、目标不明或失效时停止，写入前复核哈希并备份，完成后检查重跑零变更。

## 数据与保护

- 使用冻结入库档案中的真实组织层级、当前知识／概念身份及审核关系，链接 Mathmap 中的实际文件。既有手工笔记正文只读取，不覆盖；这不等于重新审核其数学内容。
- 不把章节次序、普通链接或范围关联转换为先修关系，不盲目复制旧 Canvas 的路径或未审核关系。拆分后关系端点多义或先修成环时阻止应用，须补充审核。
- 入口、返回和知识卡片均使用轻量文字链接，不在画布中展开整篇讲义或递归嵌入画布。知识卡片保留稳定原子身份及实际文件路径，支持审核后的重命名更新。
- 保留已有节点坐标、大小、颜色、手工文字、节点和连线。新节点避让已有节点；未改动的生成标签可更新。未知目标文件、手工移除／改写受管元素或自动撤回图谱结构时不覆盖，留待单独审核迁移。
- 应用前复核记录、原始归档、目标笔记、既有画布及登记状态的哈希；备份已有文件，再原子写入。验证节点、连线端点、几何参数及本地导航链接。
- 图谱状态独立保存在 `.mathmap-linker/canvas-registry.json`，不更改原子导入记录或原子属性。独立登记允许用户正常调整 Canvas 布局，避免把拖动节点误判为原子正文冲突。
- `canvas/索引.md` 只更新生成区块，保留外部批注；生成区块被手改则停止。原始来源 Canvas 和预览仍留在来源及归档中。
