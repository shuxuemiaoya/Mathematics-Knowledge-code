# MathMap Beautifier Agent Safety & Invariant Rules

本插件启用期间，执行任何 `Mathmap` 排版美化任务必须无条件遵守以下七条铁律：

1. **默认关闭、用户确认后执行（Opt-in Only）**：严禁在主流水线中静默自动美化；必须等待 Gate 3 验收通过并获用户明确确认与主题选择后再启动。
2. **只读结构层与 YAML 绝对保护**：严禁修改 `知识串联/`、`题型/`、`组织层/`、`canvas/`、`mathmap.canvas`、`索引.md`、任何 YAML Frontmatter（含静态属性与双向反向引用）、以及外部贡献块 `<!-- BEGIN mathmap-knowledge-contribution:... -->`。
3. **严格白名单作用域与先预检后写入**：仅处理 `--scope` 或 `--system` 显式锁定的目标集合；默认运行在 `--dry-run` 只读预览模式，写入必须显式传入 `--apply --backup <dir>`，失败自动完整回滚，写入后必做 Git 意外删除核查。
4. **内容零丢失与路径零破坏不变量**：词法与数学 Token 序列 100% 守恒（仅允许清理 OCR 空格数字/装饰噪点）、所有 Markdown 链接/Wikilink/`![](attachments/...)`/`![](解析/...)` 目标 100% 守恒、严禁用 HTML `<div>`/`<table>` 包裹图片、所有公式通过 KaTeX 校验。
5. **Mathmap v2 原子契约兼容**：
   - `习题/解析/A*.md` 必须保留外层 `> [!faq]- <来源名>` 折叠 Callout 契约；
   - `概念或公式/重点/重点-*.md` 必须保持单行精炼结论或单条公式，严禁包裹 Callout；
   - `习题/Q*.md` 末尾 `![](解析/A*.md)` 嵌入必须保留在顶层；
   - 单来源原子严禁注入 `# ` 或 `## ` 标题，严禁将正式定义吞入 `question`/`info` Callout。
6. **幂等性与台账同步**：重复运行 `--dry-run` 必须严格 0 变更；若目标金库受 `.mathmap-linker/` 登记管理，写入时必须启用 `--sync-registry` 同步已改文件哈希。
7. **零 Canvas 红线**：本 Agent 严禁新建或修改任何 `.canvas` 文件。
