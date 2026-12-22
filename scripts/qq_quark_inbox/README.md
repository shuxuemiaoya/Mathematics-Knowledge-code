# QQ 群聊 → 夸克网盘 自动转存

把 QQ 群聊文本里出现的夸克网盘分享链接（含提取码）解析出来，去重后调用本机夸克 CLI `saveas` 转存到网盘 `未分类/`，后续可再走 `plugins/materials-acquisition`（quark-pan-organizer / 归位脚本）整理入库。

## 目录

```
scripts/qq_quark_inbox/
├── qq_quark_inbox.py     主脚本（纯标准库）：解析、去重、转存、报告
├── mail_to_inbox.py      QQ 邮箱邮件 JSON → inbox txt（HTML 转纯文本）
├── config.json           目标目录（默认 未分类）/ 间隔等
├── inbox/                导出的群聊 .txt / .md，或邮件落盘的 txt
└── sample/               示例文本
```

状态与结果在 `.work/quark-qq-inbox/`：`state.json`（已转存链接，按分享 ID 去重）、`history.jsonl`、`转存报告-*.md`。

## A. 半自动：导出聊天记录（零成本，随时能用）

```bash
cd scripts/qq_quark_inbox
python3 qq_quark_inbox.py scan            # 看解析出什么、哪些已存过
python3 qq_quark_inbox.py run --dry-run   # 演练
python3 qq_quark_inbox.py run             # 真正转存到 网盘/未分类
python3 qq_quark_inbox.py run --folder "未分类/QQ群" --limit 10
python3 qq_quark_inbox.py watch --interval 60   # 盯着 inbox/，有新文件就转
```

QQ 电脑版「消息管理 → 导出为 txt」直接丢 `inbox/`；也可 `run ~/Desktop/某群.txt`。

输入处理规则：
- 识别 `https://pan.quark.cn/s/xxxx`（带不带 `?pwd=` 都行）；
- 提取码优先取 URL 的 `pwd`，否则在同一行或后两行找「提取码/密码/访问码/pwd: xxxx」；
- 标题取链接上方最近一行文字；群名从文件名 `群名_2026-12-20.txt` 猜；
- 同一分享 ID 只转一次，已成功的跳过。

## B. QQ 邮箱：把群聊消息转发进邮箱后自动转存

手机 QQ 群聊 → 长按消息 → 多选勾选带链接的消息 → 三点 → **邮件** → 收件人填自己的 QQ 邮箱（969660828@qq.com）→ 发送。也可以用 QQ 邮箱的「群邮件」，群里成员发的群邮件会进你的收件箱。

邮件到了之后，告诉助手「扫一下邮箱里的夸克链接」，助手会通过 QQ 邮箱连接器：

1. `SearchMessages(q="pan.quark.cn")` / `ListMessages(after=上次时间)` 找候选邮件；
2. `GetMessage` 取正文；
3. `python3 mail_to_inbox.py <邮件JSON>` 落成 `inbox/QQ邮箱-发件人_日期_xxxx.txt`（HTML 自动转纯文本，重复邮件跳过）；
4. `python3 qq_quark_inbox.py run` 提取链接+提取码 → 转存到网盘 `未分类`。

纯文本示例：

```bash
python3 mail_to_inbox.py mails.json     # 也可用 stdin：... | python3 mail_to_inbox.py
python3 qq_quark_inbox.py scan          # 先看解析结果
python3 qq_quark_inbox.py run           # 真正转存
```

群名取自邮件发件人昵称（如 `数学资料群-小明`），标题取链接上一行，提取码取同行或后两行。

## 安全阀

- 遇到 `32003 空间不足`、`32004 单文件过大`、`41014/41035 转存数量限制` 立即停止后续转存，不会拆批绕过；
- 每条之间默认间隔 2 秒；单条失败最多尝试 3 次（watch 模式下）；
- 默认目标 `未分类` 已存在（sfid 缓存在 state.json），不会重复新建同名目录。
