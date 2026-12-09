# Materials Acquisition Orchestrator Safety & Governance Rules

本总控插件启用期间，所有围绕子 Agent 调度以及 `/Volumes/Whw` 磁盘资料的整理与验收操作，必须无条件遵守以下八条治理红线：

1. **外置磁盘挂载与防幽灵目录铁律**：任何针对 `/Volumes/Whw` 的读写操作必须先通过 `scripts/whw_guard.py` 校验 `/Volumes/Whw` 确实处于已挂载且可写状态；若移动硬盘未挂载，立即阻断报错并提示用户插盘，**严禁**在本地 `/Volumes/Whw` 创建空幽灵目录写入数据。
2. **个人素材区与系统区绝对隔离红线**：
   - 系统目录（`$RECYCLE.BIN`、`System Volume Information`、`.Spotlight-V100`、`.Trashes`、`.fseventsd`）为**永久只读禁区**，严禁扫描修改或删除；
   - `/Volumes/Whw` 顶层非教研个人资产（`2026.5.4` 相机照片、`视频`、`新建文件夹*`、`SpaceSniffer.exe`）默认受保护，**严禁**在教育资料整理任务中自动移动、重命名或删除，仅当用户在显式白名单中明确授权时方可审计或处理。
3. **严格职责隔离，禁止越俎代庖**：
   - 网页/智慧教育平台/多源开源电子课本抓取，一律派发给 `data-acquisition-agent`（`textbook-downloader` / `smartedu-downloader`）；
   - 百度网盘/夸克网盘分享转存、网盘内整理与高速下载，一律派发给 `pan-materials-agent`（`baidu-pan-organizer` / `quark-pan-organizer` / `pan-materials-downloader`）；
   - 本总控专注**路由分流、`/Volumes/Whw/数学妙呀资料` 本地标准化归档整理、三阶段独立门禁验收与打回重做闭环**。
4. **先只读预检（`--dry-run`），后事务性执行（`--apply`）与可回滚保障**：
   - `scripts/whw_organizer.py` 默认运行在 `--dry-run` 只读预检模式并输出迁移计划 `plan.json`；
   - 仅在预检无阻塞冲突且范围明确后方可执行 `--apply`，并必须落盘 `move-journal.json` 以支持 `--rollback` 一键回滚；
   - **严禁**任何静默覆盖已有同名文件，发生冲突一律自动阻断或按显式策略人工裁决；**严禁**在批量删除中使用无作用域通配符或 `ignore_errors=True`。
5. **原子教辅套系单元防拆分铁律**：代表具体单册书籍、某学期试卷套系或专题讲义的子文件夹（内含正文、答案解析、狂K重点、配套课件等）属于不可拆分的原子资料单元，归档迁移时必须**整文件夹原子移动**，绝不拆散内部文件；若归属语义模糊且置信度不足，统一安全降级至 `/Volumes/Whw/数学妙呀资料/其他/未分类/`，绝不污染正式学科目录。
6. **独立验收门禁与有界打回闭环**：子 Agent 自报“下载完成”不得直接视为交付通过。必须由总控独立运行 `scripts/acceptance_gate.py` 完成 **Gate 1（获取文件完整性）→ Gate 2（`/Volumes/Whw` 分类与去重合规）→ Gate 3（100 分终审交付评分）**；不达标立即调用 `scripts/pipeline_state.py reject` 签发 `ReworkTicket` 打回对应子 Agent 定向重做（单阶段最多 3 轮，超限自动升级人工裁决）。
7. **严禁绕过鉴权与验证码**：调度任何子 Agent 获取在线或网盘资料时，严禁绕过平台访问控制、伪造登录态或破解验证码；需登录鉴权的平台（如国家中小学智慧教育平台私有 CDN 或网盘个人账号）仅使用用户本人合法提供的令牌/会话，受阻即如实回报。
8. **资料库严格零 Canvas 资产红线**：`/Volumes/Whw` 原始教材、教辅、试卷、讲义与同步题库均属原始资料库资产，**严禁**生成任何 `.canvas` 文件；Gate 1 / Gate 2 / Gate 3 均将发现任何 `.canvas` 视为阻塞缺陷。
