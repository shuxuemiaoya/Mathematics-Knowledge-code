# 新书处理与系列模板

收到新书先看封面、目录、代表页和答案入口，确定学科，再按正文的教学功能选择路由。知识讲解走教材切分；知识总结＋题型走协同切分；只有题和题型走题型切分；试卷走试卷解析。学术专著沿用既有专著路由。对文件名、目录和正文有冲突的材料，自动补看原图，并将复核结果通过 start 的 --subject、--force-route 绑定。书中的一道跨学科题不能决定整本书的学科。遇到无文本层的扫描件先读原图。

## 已切总结清单

- 仅审查或优化 agent 时只读现有文件。下列步骤仅适用于用户已启动知识生产的任务。
- `pipeline_runner.py start` 可接收已有 `summary-checklist` 目录或其中的 `_cardification/cardification-manifest.json`。核对版本、学科、来源标签、总书页和首中尾样页、审计图与既有审核记录。缺少原 PDF 哈希时注明证据边界，绑定当前卡片包，禁止补造原书哈希。书型或学科冲突先复核。
- 按任务图登记步骤。已有包的 S1 完成步骤 `review_existing_package` 声明 `requires_approval`，提交本版给用户审核，保留审阅证据。运行器将包内容计入批准指纹。S2 以当前包运行 `quality_gate.py chunks`。原包的 validation-report 只作历史证据。
- 旧包可能没有顶层 `knowledge_role`，知识卡位于 `知识点/` 且带本地 LK 与 knowledge_number。由 `book_profile.book_type=summary-checklist` 确定总结角色。按原栏目保留例题、多解、原书无解、使用方法、二次理解、知识图谱及其他辅助卡。按 question_id 和 answer_ids 对账，不按题数与解答数之差判漏解。存在例题不能单独触发历史题型树或章节练习流程。
- Gate 1 通过后，在 S3 开始处登记只读 `pre_ingest_audit.py` 步骤，禁止标为完成 S3。先生成候选，再按[总结卡对齐规则](../../../../mathmap-linker-agent/rules/linking-rules.md#总结清单卡片包)逐项审阅，向用户展示多对一、一对多、未匹配项、缺口选择、题解去重和孤岛。确认对齐后使用 `--alignment-review` 重算，初稿与复核结果用不同输出目录。保留用户对最终方案的明确批准，调用 `approve-pre-ingest` 绑定两份文件。审批前、文件变化或还有孤岛时暂停。
- 仅向已绑定的金库写入。按现有目录识别 `Mathmap/知识点` 或 `KnowledgeGraph/讲解性知识点`，根迁移另开任务。Gate 2 对同包、同来源复跑。终审核对来源台账、总书页、S→K 与反向引用、题解关系、零孤岛及零 Canvas 增量。契约不一致时报告具体文件，禁止绕过。

## 首章试切

1. 用 pipeline_runner.py start 绑定书籍、学科和目标。按目录和正文末页辨认首个完整章，包含章末专题，试卷集取首份完整试卷。调用 prepare-pilot RUN --first N --last M。PDF 使用原文件的物理页，Markdown 用原文件行号，DOCX 用段落序号。首轮只将返回的截取文件送入对应切分 agent。可另外查询本章引用的后置答案。登记首章命令时指定 book_scope 为 pilot，将截取文件列入 inputs；首章不完成全书 stage1。全书命令可以预先登记，runner 会在执行前等待批准。
2. 从原图/OCR 识别栏目（band）、父子关系、例号作用域和答案位置。调用 prepare-adapter RUN --series 系列名 --raw 冻结原文 --observations 原图核对.json --local 本册覆盖.json。可提供 --questions 当前 question-type-manifest.json 做题号对照。图像观察与冻结原文至少提供一项。observations 为数组，每项含 text、line 或 pdf_page/region；可附 printed_page、parent、expected_role、actual_role、band。核对题目归属使用 question、line 和 expected_entry。必选栏目在所审范围内确实缺失时标记 missing=true、required=true；仅在后续章节出现的可选栏目不记缺失。
3. 使用生成的 RUN/book-adapter.json，习题线把 profile.format.adapter 指向该文件。总控先按学科、书型筛选已审版本，再根据本次版式证据、系列和版本排序。无可靠候选时使用该路由通用原型建立首册规则。局部覆盖绑定本册路径、目录、图号和答案锚点；需要追加或替换栏目规则时，用 series_role_changes 数组，每项含 rule，替换另给 replace_pattern，删除只给 replace_pattern。首章退修可显式指定 --scope pilot，以新样本重新审核。单次覆盖只需传有改动的字段。提交审核时若答案内出现其他例号，须回原图确认；确为文内引用时，在观察记录写入 resolution=source-cross-reference、相对 file、line、file_sha256 和 evidence。

   本册 series_layout 可标记 publisher、edition_family、columns、answer_mode、numbering_scope、band_order，用于比较同系列的不同版式。保留原图与冻结 OCR，结合 adapter-diff.json 只修新增栏目、未覆盖行、规则冲突和错归属，并重查受影响块及前后边界。
4. 提交 submit-review RUN --scope pilot --package 首章产物目录。给用户可打开的入口、原图位置、题号对照及差异。请求首章审核并停止。明确获准后使用 approve-review RUN --scope pilot --reason 用户批准内容。模板完全命中也执行此步骤。

## 按差异读取证据

首章和全书都先读 `prepare-adapter` 的摘要。每页最多 6 组，每组展示一个位置。按 `by_kind` 看各类发生次数，优先处理答案内例号、漏题和错归属。用 `show-diff RUN --offset N` 读取下一页。对已经提交的首章或全书，附加 `--scope pilot` 或 `--scope full`。完整记录在摘要的 `report` 路径，程序调用可显式指定 `prepare-adapter --full-output`。调用题型协调器查看运行结果时使用已有的 `--summary`。

1. 用 `show-diff RUN --group ID --member 1` 查看代表成员。它返回行号、原图定位及可用的上下各一行短原文。需确认跨栏或公式边界时，根据返回的物理页和区域打开对应原图。输出中有多个成员时，可改用其他成员序号。
2. 同组栏目只做一次角色判断。将增量写入只含 `series_role_changes` 的 JSON，执行 `prepare-adapter RUN --series 系列名 --group ID --role 目标角色 --local 增量.json`。它从磁盘读取本轮冻结观察，在所有组员和组外观察上回放。根据 `replay.checked`、`replay.remaining` 和新的差异 ID 核对剩余成员。改动命中组外观察时，收窄规则，或先复核受影响栏目，再走常规本册覆盖。规则修好后用当前 adapter 重切受影响产物。漏题、错误归属和答案内新例号均按位置核对，修复后用更新的题目清单与待审包复验。
3. 统计用 `usage RUN`。总控启动的教材切分 API 调用在返回时自动保存用量回执。交互宿主可用 `usage RUN --report 实际回执.json` 补登记。比较相同范围的 `measured_llm_requests`、`uncached_input_tokens` 和 `output_tokens`，缺失的数据保留为 null。完整 OCR、清单和日志留在运行目录。

## 全书切分与入库

按已审规则切全书，把试切包单独保留。新栏目只加本册增量；复用同一份冻结证据做章节计数、例题和答案配对。用全书 adapter 和观察结果再次 prepare-adapter，然后 submit-review RUN --scope full --package 全书产物目录。展示全书入口、未决差异、图谱映射及拟提炼的系列规则，请求用户审核本次全书产物及入库。审核时的 adapter 必须就是生成本次产物所用的最终版本。

用户明确同意后，若入库步骤已声明 requires_approval，使用原来的 approve RUN --step 入库步骤 --reason 用户批准内容，一次登记全书与该步骤批准；其他路径使用 approve-review RUN --scope full --reason 用户批准内容。继续 resume。数学知识图谱用 Mathmap，其他学科走各自配置，试卷保持独立交付。已有待导入的预切包仍走原有包审核。

全书通过后将 adapter 的可移植规则自动归档在目标库 .mathmap-series。系列模板保存角色、边界、题号与答案规则；路径、具体页行、补录、忽略范围、书内 ID 和批准状态留在本册。用已审样例回放，出现冲突时保留版式变体；规则相同只记录新的适用书籍。

## 《教材帮》总结型教辅

依据原书目录建立章、节；节入口保留“图解课标要点”原图。每条有编号的知识点对应节目录下一份 MD；方法帮、高考帮各自组织题型、考向、例题、通法和变式。在 hierarchy.entries 为整份知识点设置独立 key、原书标题和同节下的文件路径。用 question_type 标注原书题型，原书有分类时题目直接继承；审定的推定值另记来源。知识点内部的定义、公式、批注、表格、想一想都留在本条正文。总结型教辅禁建知识串联，通用的拆卡或串联规则不适用于此路径。

QTG 使用 knowledge.presentation = numbered-summary。清晰的“知识点 N 标题”目录项从本册 hierarchy、例题行映射及 PDF provenance 自动绑定。页码连续时将本册已核实的“印刷页减 PDF 页”写入 knowledge.printed_page_offset。跨栏交错、页码跳变或标题损坏的条目单独覆盖。knowledge.summary_units 是本册的已审原图绑定，每项包含 entry、section、title、number、pdf_pages、printed_pages、examples、blocks。blocks 按阅读顺序使用 {"lines":[起行,止行]} 或 {"example":"3-4"}；行号是 hierarchy-manifest.source_markdown 的 1 起算闭区间。例号必须与题目清单及其归属相符。正文使用一份源稿，带“知识属性＝总结、来源类型＝同步教辅”及可定位页码。同书编号、物理页和已审样本数量均不升格为系列规则。

本册 1.1 的验收样本是四份总结和方法帮、高考帮两个入口。原图有 21 道例题、7 道变式、2 道新题型专练。检查例 3-4 和例 11 独立存在，例 2-3 属知识点 2、例 3-5 属知识点 3；检查跨页题解、向量箭头与模、图 1.1-36 与辅助图 1.1-37。其他章节另从原图建立预期台账。
