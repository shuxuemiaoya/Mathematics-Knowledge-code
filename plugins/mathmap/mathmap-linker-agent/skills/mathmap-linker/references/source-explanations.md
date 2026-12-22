# 跨来源知识讲解入库

K 是学习目标的公共身份。人教定理原文、教辅的公式比较表、教师讲义均有各自的讲解 ID 和 Markdown 页面。K 的「来源讲解」列出书籍、版本和侧重。课时在原位置嵌入本书讲法。讲法的先修与题解所用知识分别登记，不能把来源顺序提升为公共先修。

1. 由 Book 或题型 agent 使用公共 `source_explanation_inventory.py` 对正在审的切分包生成清单。核实原件、局部 ID 和哈希，查看旧报告丢失的文件和原文范围。相似度用于检索候选，出现同名的 K、概念、重点或同公式异目标时，分别核对对象、条件、结论和教学目标。
2. Linker 使用下面的审核文件，审核范围可以是一本书的一个小节。新来源先走现有课时、题目和解析入库流程；本步骤负责确定这些已定位的消费页和具体讲法之间的关系。不同来源均保留，即使两篇逐字相同。稳定 ID 取决于学科、来源版本 ID、局部 ID。原文快照按字节哈希保存。
3. 运行 `python3 scripts/source_explanations.py plan VAULT REVIEW.json --out PLAN.json`。逐项审阅 `mappings` 中的来源、全页及段落关系、改向的课时、解析证据与 `changes` 中具体的前后哈希。只在批准该范围后执行 `apply VAULT REVIEW.json --expected-plan PLAN.json --approved-digest <review_sha256>`。可见教材切分包仍须通过原有版本审核。总控可以调度这些命令。
4. Curator 运行 `python3 scripts/source_explanations.py audit VAULT`，核对 K 的讲法入口、课时原位、解析证据、块链接和附件。原有 K 的路径、编号及总图节点沿用。教辅自身不创建 Canvas。

审核文件中 `source_root` 为来源包目录，`file` 相对该目录，`target`、课时和解析路径相对目标库内容目录（数学默认为 `Mathmap/`）。同一版书保持同一 `source_id`。显示名称 `source_label` 应包含版本。示意结构如下，省略号与尖括号需替换为实际审核值。

```json
{
  "schema_version": "source-explanation-review/v1",
  "status": "passed",
  "subject": "math",
  "source_id": "jiaocaibang-2026-bixiu2",
  "source_label": "2026 教材帮·必修第二册",
  "source_root": "/path/to/package",
  "entries": [{
    "local_id": "LK0e0f8ab01dbd8c",
    "file": "knowledge_atoms/知识点/知识点-余弦定理.md",
    "sha256": "<完整 Markdown 文件的 SHA-256>",
    "title": "余弦定理",
    "chapter": "第六章 平面向量及其应用",
    "focus": "公式选用、判角与变形",
    "relations": [
      {"kind":"explains","target":"知识点/知识点-余弦定理.md","target_id":"Kefadcd30f7f02f","reason":"对象、成立条件及边角关系相同"},
      {"kind":"applies","target":"知识点/知识点-余弦定理的推论.md","target_id":"<推论 KID>","anchor":"three-sides","quote":"<三边求角段落的唯一原文>","reason":"这一段给出由三边求角的推论"}
    ],
    "lessons": [{"path":"题型/<来源小节>.md","occurrence":"![[知识点-余弦定理]]","sha256":"<原嵌入文本的 SHA-256>"}],
    "answers": [{"path":"习题/解析/<正式 AID>.md","target":"知识点/知识点-余弦定理的推论.md","anchor":"three-sides","quote":"<解析中明确使用推论的原文>","sha256":"<quote 的 SHA-256>","reason":"解答从三边关系得到角的余弦值"}]
  }]
}
```

- 讲法的 `relations` 支持 `explains/applies/references/requires/derives/specializes`。对某一段建边须同时给出可验证的原文 `quote` 和 ASCII 块 ID `anchor`。同一表格内的多个关系可以共用块 ID，各自保存精确证据范围。无法确定关系时给出 `pending` 原因，保留原件和待审状态。
- 每条 `entries[].knowledge_relations` 表达经独立审核的 K → K 边，含 `from/from_id/to/to_id/kind/quote/reason`；类型为推导、特例、应用或先修（`derives/specializes/applies/prerequisite`）。仅公共先修另需 `scope: "all-explanations"`。审核应检查该前提对于知识本身是否必要。
- 新学习目标用顶层 `new_knowledge` 明确声明 `target/target_id/title/learning_objective/body/reason`，由对应来源讲解的 `explains` 边提供依据，沿用 K 编号台账。未声明的目标必须已经存在且身份相符。
- 修订一段后提交新的整文件哈希。未变化的已审段落可通过 `retain_anchors` 继承；工具核对原引文哈希、唯一出现位置及目标身份。该页其余讲解关系用本次 `relations` 明示。其他页不随本次修改重写。缺省沿用该讲法原来的课时、解析和 K → K 关系，显式空列表表示撤回。更新封包与内容前仍需遵循该来源原有迁移契约。
- `link_targets` 将包内 Markdown/资源路径绑定到内容目录内已入库的路径。已有 Book 来源记录提供的映射可自动复用。源附件复制到 `知识讲解/attachments/` 的哈希池；有意链接到库内保留的来源笔记时该笔记须一直可访问。讲解路径改名或跨版本替换需要显式迁移。
