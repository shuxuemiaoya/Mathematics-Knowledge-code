# v1 数据契约

可机读约束在本目录的 `graph-snapshot.schema.json`、`import-change-set.schema.json`
和 `personal-patch.schema.json`；网页类型对应应用的 `src/types.ts`。

## ImportChangeSet

`schema_version: import-change-set/v1`，包含 `run_id`、`source_ids`、
`before_digest`、`after_digest` 与 `changes`。每项记录相对仓库路径、前后 SHA-256、
`create/update/remove`，以及 `atom/organization/relation/resource` 分类。
它是检测变化的通知，不能替代语义审核。源文件移除不意味着自动删除 Wiki
或用户内容；检查引用和身份迁移后再决定如何撤回。

## 审核文件

```json
{
  "schema_version": "wiki-review/v1",
  "status": "passed",
  "input_digest": "prepare 返回的当前摘要",
  "identities": [{
    "entity_id": "K1", "members": ["K1", "K2"],
    "title": "函数", "reason": "已经比较两份定义的范围与条件",
    "evidence": [{"atom_id": "K1", "sha256": "当前文件哈希"},
                 {"atom_id": "K2", "sha256": "当前文件哈希"}]
  }],
  "pages": [{
    "entity_id": "K1", "markdown": "# 函数\n\n经审核的综合讲解。",
    "reason": "保留符号差异并综合共同定义",
    "evidence": [{"atom_id": "K1", "sha256": "当前文件哈希"}]
  }],
  "relations": [], "redirects": {}, "pending": []
}
```

证据可包含 `start/end` 和 `quote`；区间针对去 YAML、strip 后的原子 Markdown，
是 `[start,end)`。关系使用 `from/to/type/origin/conditions/reason/evidence`。
综合正文中的内部节点链接写成 `[函数](#node=K1)`。身份 ID 不用显示标题生成。

`entities` 可新增有来源依据的编辑知识节点、概念公式节点、导读或组织节点，字段为
`id/kind/title/markdown/reason/evidence`，可附 `topic/tags/aliases`。它们用于
跨教材主题、数学方法或问题归类体系，标记为 `editorial`，不伪造来源原子。
新的审核与已发布决定按实体或关系身份增量合并；未提及的旧决定保留并重验
证据。`withdraw_relations` 用 `edge_id/reason/evidence` 显式撤回编辑关系。
prepare 会带出旧决定，便于在其基础上修改，不需要从空清单重建 Wiki。

第四类原子 `概念或公式/` 的节点类型为 `concept_formula`；`公式总结/` 仍为 `organizer`，变更清单归为 `organization`。先修关系的端点允许知识点或概念公式。

## GraphSnapshot

`schema_version: graph-snapshot/v1`。`version` 是图语义与全部页面的内容摘要，
不随时间变化。包含节点、类型化关系、来源、原子映射 `aliases`、迁移
`redirects`、资源清单及待审项。节点正文按 `page` 指向的 JSON 按需读取。

每个页面保存主正文 `markdown`、`origin`、完整 `contributions` 与编纂记录。
节点的 `content_hash` 用于个人正文与新底图发生冲突时比较。资源按字节哈希
保存；网页资产和节点链接已重写，数学公式与代码中的类似链接文本保持原样。
本地来源 ZIP 和控制文件不随网页发布。

## PersonalPatch

`schema_version: personal-patch/v1`，包含 `graph_id`、`base_version`、
`operations` 和 `view`。操作为节点／关系的 `add/update/hide`；记录修改字段及
其 `baseline`。新增 ID 使用 `private:<UUID>`，个人内容的 `origin` 为 `personal`。
隐藏不会删除基础图谱。布局按全局或焦点 ID 分区，避免局部拖动重排全图。

云端修订号由数据库维护，不接受客户端指定用户身份。写入必须携带预期
修订号。冲突时保存两个版本供用户选择；不会因重新拉取底图丢掉个人正文。
