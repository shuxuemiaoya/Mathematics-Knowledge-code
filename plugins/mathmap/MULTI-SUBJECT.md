# 共用知识图谱流水线

数学、物理、化学共用本目录的 Book → Gate 1 → **用户审核当前切分包** → Linker → Gate 2 → Curator → Gate 3。不得为一本教材新增切分、入库或建图脚本，也不得用旧书的语义决定代替新一轮阅读。每书差异写入经过审核的 JSON，机械执行使用公共脚本。

教材切分和自检完成后，全部原子、组织层、课时、题目解析、附件、单源Canvas及报告必须保留在 `<vault>/<school_level>/课本/<完整书名>/`，不能只留隐藏运行缓存或一张入口页。配方的school_level为初中或高中（旧配方默认高中）。同级的`<书名>（切分审核）.md`为用户入口。此处是待审切分区，正式库只有在用户明确同意该版本后才写入；不能移动走或清空切分包。

LLM的structure／semantics／lint审核以及Gate 1通过，均不能代替用户同意。总控必须展示可直接打开的待审目录和入口并停下；收到同意后才执行`pipeline_runner.py approve RUN_DIR --step textbook-link --reason "用户审核当前切分包后明确同意入库"`，然后resume。批准绑定整个包（包括正文、目录、附件、画布和报告）；任何变更都需重新校验、重新请求审核。先前的“继续”“实施计划”不能提前批准尚未生成的切分包，禁止默认批准、代用户批准或用--retry／--force跳过。

已完成切分的封包可在配方prepared_package中引用，以公共校验器验证来源哈希、整册身份和范围后复制为待审包；这不会授权入库。已有入库版本与待审副本并存时，先保留旧版，不能默默删除或重新覆盖。

`mathmap-pipeline-orchestrator/contracts/subjects.json` 注册学科码、显示名、提示词扩展、可选审核器和派生原子类型。新增学科通过此接口接入；核心目录树和画布布局不随学科复制。审核器接收 `subject_review`，旧 `physics_review` 仅兼容读取。两者不一致时阻断。

正式教材配方使用 `layout_contract: hierarchical-v1`。目录固定为书 → 章 → 节 → 课时，即使一节只有一课也保留节目录。正文采用 H1 课时、H2 情境引入与思考／知识讲解／本节练习、H3 子专题及 H4 原栏目。实验、讨论、例题必须放在对应专题内。未有源文的栏目不补造。

物理保留独立的实验 E／物理模型 M。它们关联已有 K，引用位置在同一专题／知识卡内，不增加画布侧栏。公式审核性质、适用条件、物理量和单位；模型审核研究对象、参考系、假设、边界；实验审核器材、测量、处理、不确定性和真实数据来源。源活动仍是 P，不能把观察提问伪造为教材已经给出的实验结论。

现象与观察也可以作为问题袋P，不以是否有问号为判断条件；用problem_role=phenomenon标识，经审读以motivates连接真实后继K。不编造提问或结论，不吞并本应独立的知识讲解。

科学漫步等整篇阅读使用 `presentation: whole-source`、`unit_role: reading` 和 `canvas_eligible: false`，独立登记源文覆盖，不造 K。教材整书 source_id 和书名保持稳定，章节试点写在 source_scope 中，不能另立成一本书。

OCR 必须冻结保留。双栏、漏脚注等问题可通过公共 `normalize_reviewed_source.py` 应用 LLM 明确给出的区间顺序／替换，每处纠正绑定原页依据，全部原 OCR 行恰好归属一次。修复结果、原始 OCR、原 PDF 的哈希一起保留。

入口（在本仓库根目录运行）：

```sh
python3 plugins/mathmap/mathmap-pipeline-orchestrator/scripts/pipeline_runner.py start <vault>/.mathmap-runs/<run-id> --source <reviewed-source.md> --target-vault <vault> --subject physics --book-spec <book-spec.json>
python3 plugins/mathmap/mathmap-pipeline-orchestrator/scripts/pipeline_runner.py resume <vault>/.mathmap-runs/<run-id>
```

停在审核点时由 LLM 阅读提示词与源文并提交 structure-review、chunk-decisions、semantics-review、lint-review。默认严格召回与语义终审。layout_spec 必须由 LLM 审定章节核心知识和课时关系，禁止以“前四个知识点”充当教学判断。运行绑定来源、目标库、学科配置及代码版本；修改公共工具后必须重新绑定并重验受影响阶段。

Linker 独立迁移单源画布，保持几何布局，并保留教材通读／章入口。只调整已发布画布时使用严格 canvas-only 更新；正文、组织页、附件或未审核的目标手动布局改变均阻断。整理完成后检查目录层级、正文层级、原文覆盖、习题答案绑定、反向链接、台账、画布断链及幂等性。数学旧包继续按旧契约回放，新建正式教材采用统一层级契约。
