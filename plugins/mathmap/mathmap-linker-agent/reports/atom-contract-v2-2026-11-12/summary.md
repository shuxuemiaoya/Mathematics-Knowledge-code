# 独立原子契约 v2 更新

已更新 MathMap Linker Agent、技能与规则，以及正式导入、审计、知识修订和Wiki读取脚本。新来源默认采用 `source-independent/v2`。

1. 知识点、习题及解析、概念或公式、问题袋均独立于来源。属性不含来源字段，正文标记来源并保存各来源的完整表述，精确证据存隐藏记录。
2. 知识点、问题袋、概念文件只用内容名，稳定ID放属性。不带教材章节编号；数学内容中的数字保留。重名或不适合文件名的公式符号需要语义命名审核，不能自动删改数学含义。
3. 数学题目为 `Q070` 加9位流水号，答案解析为 `A070` 加9位独立流水号。编号用台账递增、不复用；一道题可关联多个独立A解析。只读规划不消耗号码。
4. 题目和解析不生成标题属性、页首标题或所属组织。题干后紧接全部解析嵌入，再列相关知识点和正文来源。仅有同节依据时注明范围关联，不冒充精确考点。
5. `题型/按章节分类/` 和 `题型/按题型分类/` 独立保存来源体系。每题必有 `chapter_classifications` 和 `question_type_classifications`，来源缺失的维度显式为 `[]`，不省略、不补造归属。

[完整契约](../../skills/mathmap-linker/references/atom-contract-v2.md) · [Agent入口](../../AGENT.md)

已生成隔离的排版样例（不是教材数据）：

- [一道题、两份解析与相关知识点](examples/vault/Mathmap/习题/Q070000000001.md)
- [第一份独立解析](examples/vault/Mathmap/习题/解析/A070000000001.md)
- [知识点的来源正文与纯内容文件名](examples/vault/Mathmap/知识点/并集的定义.md)
- [问题袋的内容命名](examples/vault/Mathmap/问题袋/思考-集合的含义.md)

验证：117项测试通过，覆盖多解析、两维独立分类、显式空列表、来源属性拒绝、数学数字保留、编号不复用、未登记编号冲突、台账竞态、Wiki出处恢复、知识修订及旧来源保护。示例导入审计通过，26处链接可解析，重复导入0变更。

本次没有迁移真实资料库。原有1505个已注册文件仍匹配原哈希，原教材来源未变；旧教材只读重导为0新增、0修改。已有旧编号和路径需要独立迁移，以保留引用与手工内容。[现有教材迁移预览](migration-preview.md)覆盖876个原子，9个内容名已重新审核；没有预留Q/A号码，也没有执行改名或重新编号。

机器记录：[tests.log](tests.log)、[integrity.json](integrity.json)、[legacy-compatibility.json](legacy-compatibility.json)、[vault-audit.json](vault-audit.json)、[migration-preview.json](migration-preview.json)。
