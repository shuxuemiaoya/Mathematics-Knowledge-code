# VLM 视觉分块 JSON 协议（`book-cardification/v2` · 开放自适应版）

外部多模态模型（宿主 Agent 或云端 VLM API）阅读一个视觉窗口（通常 1–3 页高清 PDF 页面图）后，必须输出严格符合本协议的 JSON 对象，保存至 `_cardification/windows/window-XXXX-blocks.json`。

## 1. 坐标系约定

- 所有边界框 `bbox` 统一采用 **归一化整数坐标 `[ymin, xmin, ymax, xmax]`**，取值范围 `0` 到 `1000`（左上角为 `(0, 0)`，右下角为 `(1000, 1000)`）。
- 该坐标系与 Google Gemini 原生检测输出、Qwen-VL / dots.ocr 视觉定位及带标尺网格参考图完全一致：
  - `ymin`：上边界（0–1000）
  - `xmin`：左边界（0–1000）
  - `ymax`：下边界（0–1000，`ymax > ymin`）
  - `xmax`：右边界（0–1000，`xmax > xmin`）

## 2. 顶层 JSON 结构

```json
{
  "schema_version": "book-cardification/v1",
  "window_id": "window-0001",
  "pages": [
    {
      "page_number": 1,
      "page_role": "content",
      "blocks": [
        {
          "block_id": "p0001-b01",
          "reading_order": 1,
          "block_type": "heading",
          "heading_level": 2,
          "title": "第一章 集合与常用逻辑用语",
          "bbox": [45, 70, 115, 620],
          "markdown": ""
        },
        {
          "block_id": "p0001-b02",
          "reading_order": 2,
          "block_type": "knowledge",
          "title": "集合的含义与元素特征",
          "learning_objective": "理解集合与元素的概念，掌握集合中元素的确定性、互异性与无序性。",
          "bbox": [130, 65, 420, 710],
          "continues_from_prev_page": false,
          "continued_on_next_page": false,
          "markdown": "一般地，把研究对象统称为**元素**，把一些元素组成的总体叫做**集合**（简称为集）。\n\n{{FIG:1}}",
          "figures": [
            {
              "fig_index": 1,
              "bbox": [280, 480, 405, 695],
              "caption": "集合与元素的韦恩图示意",
              "figure_type": "diagram"
            }
          ],
          "derived_concepts": [
            {
              "title": "元素与集合",
              "markdown": "把研究对象统称为**元素**，把一些元素组成的总体叫做**集合**（简称为集）。",
              "inline_anchor": "集合"
            }
          ],
          "derived_formulas": [],
          "focus_summary": "集合是由具有确定性、互异性、无序性的元素组成的总体。"
        },
        {
          "block_id": "p0001-b03",
          "reading_order": 3,
          "block_type": "tip",
          "title": "判断对象能否构成集合的关键是确定性",
          "category": "易错点拨",
          "tags": ["集合", "确定性"],
          "related_block_ids": ["p0001-b02"],
          "bbox": [140, 730, 310, 945],
          "markdown": "判断一组对象能否构成集合，关键看是否有明确的判断标准；“较大的数”“高个子同学”等模糊描述不能构成集合。"
        },
        {
          "block_id": "p0001-b04",
          "reading_order": 4,
          "block_type": "question",
          "question_role": "worked-example",
          "title": "例1-判断能否构成集合",
          "related_block_ids": ["p0001-b02"],
          "bbox": [435, 65, 560, 710],
          "markdown": "例 1 下列各组对象中，能构成集合的是（  ）\nA. 某班所有高个子男生\nB. 方程 $x^2 - 1 = 0$ 的所有实数根",
          "figures": []
        },
        {
          "block_id": "p0001-b05",
          "reading_order": 5,
          "block_type": "answer",
          "pair_with_block_id": "p0001-b04",
          "bbox": [565, 65, 645, 710],
          "markdown": "解：A 中“高个子”没有明确标准，不满足确定性；B 中方程的实数根为 $1$ 和 $-1$，标准明确，故选 B。",
          "figures": []
        }
      ]
    }
  ]
}
```

## 3. 字段详解

### 3.1 `page_role`
- `"content"`：正式正文页（正常切块）
- `"cover"` / `"toc"` / `"preface"` / `"blank"`：封面、目录、前言或空白页（若无教学知识块，`blocks` 可为 `[]`）

### 3.2 `block_type` 枚举
| `block_type` | 适用场景 | 专属/常用字段 |
| :--- | :--- | :--- |
| `heading` | 仅作总书页章/节骨架的大标题（如“第一章 ...”、“第一节 ...”、“考点一 ...”），**不单独生成卡片文件** | `heading_level` (`2`/`3`/`4`), `title` |
| `knowledge` | 相对独立的知识讲解/清单条目/方法规律/表格总结 | `title`, `learning_objective`, `custom_properties`（如星级、知识属性）；仅在教材模式需要 `focus_summary`/`derived_concepts`/`derived_formulas` |
| `knowledge_map` | 全章导图、节知识图谱、思维导图、知识结构网络图 | `title`, `scope`（覆盖范围）, `figures`, `custom_properties` |
| `deep_understanding` | 对核心知识的深度剖析、本质解读、多维辨析（如《知识清单》高频「深度剖析」） | `title`, `source_column`（如 `"深度剖析"`）, `tags`, `related_block_ids`, `custom_properties` |
| `problem` | 情境引入、思考、探究、观察、做一做等纯设问/活动框（不含解答） | `activity_prefix`（如 `"思考"`、`"情境引入"`）, `title`, `motivates_block_ids`, `related_block_ids` |
| `tip` | 边注、旁白、警示、易错提醒、技巧点拨、记忆口诀、归纳提示 | `title`, `source_column` / `category`（如 `"温馨提示"`/`"知识补充"`/`"易错警示"`）, `tags`, `related_block_ids` |
| `convention` | 数学默认前提、补充规定、记法约定、符号与范围规范 | `title`, `category`（如 `"符号约定"`/`"运算前提"`）, `tags`, `related_block_ids` |
| `fun_knowledge` | 阅读与思考、数学史、背景拓展、生活原型 | `title`, `category`, `tags`, `related_block_ids` |
| `concept` | 页面上视觉独立的定义/概念卡片框（不隶属某个大讲解块时） | `title` |
| `formula` | 页面上视觉独立的公式/定理/推论卡片框（不隶属某个大讲解块时） | `title` |
| `question` | 例题、典例、随堂练习、变式题、习题的**纯题干** | `question_role` (`"worked-example"` / `"lesson-practice"` / `"section-exercise"`), `title`, `related_block_ids` |
| `answer` | 紧随例题或题后的**解答/解析/思路分析** | `pair_with_block_id`（指向对应 `question` 的 `block_id`，跨页时可指向前一页的 `block_id`） |
| **任意自定义类型**（如 `method_model` / `experiment`） | 任何按本书内容自主定义的新分类 | `folder`（新平铺目录名）, `file_prefix`（文件名前缀）, `kind`（属性类型值）, `title`, `custom_properties`（任意键值对字典） |
| `ignore` | 页眉、页脚、页码、装饰性水印、装订线提示（仅占位标记，不产出卡片） | — |

### 3.3 跨页连续块规则（Cross-Page Continuity）
- 若页面底部某知识块/例题/解析未说完、延续到下一页顶部：
  - 本页尾块设置 `"continued_on_next_page": true`；
  - 下一页首块设置 `"continues_from_prev_page": true`，并可选填 `"continues_from_block_id": "<上一页block_id>"`（若不填，缝合器按相邻页同类型唯一未闭合尾块自动匹配）。
- 缝合器会自动把两段的 `markdown` 拼接、合并两页的 `figures`（并重排占位符 `{{FIG:n}}`），最终只产出 **1 张完整卡片**！

### 3.4 块内插图定位与占位符
- 若块内包含几何图、函数图像、示意图、流程图或复杂图表：
  - 在 `markdown` 对应位置插入 `{{FIG:1}}`、`{{FIG:2}}`；
  - 在 `figures` 数组中提供每一张图的 `fig_index`、精确 `bbox`（紧贴图形外边缘并包含图中坐标轴/字母标注）、简洁 `caption`。
- 普通纯文字表格优先直接转写为标准 Markdown 表格；若表格含复杂嵌套图形/手绘批注再标为 `figure`。
