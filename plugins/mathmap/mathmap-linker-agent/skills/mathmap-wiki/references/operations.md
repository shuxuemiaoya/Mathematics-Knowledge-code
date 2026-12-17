# 编译、巡检与发布

## 本地流程

在插件根目录运行 `skills/mathmap-wiki/scripts/mathmap_wiki.py`。
`plan` 不修改 Wiki，`apply` 重验输入和目标。数据输出在独立的
`<vault>/Mathmap-Wiki/versions/<version>/`；`current.json` 是当前版本指针。
版本内有图、页面、Markdown、图片、Canvas、审计和变更清单。
`索引.md` 提供本地阅读入口。状态和日志位于隐藏 `.mathmap-wiki/`。

```bash
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py audit <vault>/Mathmap-Wiki
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py query <vault>/Mathmap-Wiki 函数 --limit 8
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py export <vault>/Mathmap-Wiki /Users/oven/Documents/ovenmathmap-app/public/data
```

`query` 返回页面引用、完整来源与相邻关系；实际回答前阅读命中正文，不能把
检索命中当作已证实结论。结构巡检由脚本完成，语义巡检由 Agent 对照来源
检查矛盾、遗漏与不适当的连接。来源未提供某关系时可保留缺口，不强行补边。

版本页面被手工修改后，下次应用会报告冲突。将有价值的修改纳入审核文件
后再生成新版本，不通过删状态文件规避保护。Canvas 只导出知识概览，新版
沿用上一版的节点位置，不写入课时练习或作业目录。

## 云端

先按应用 README 创建 Supabase 项目、应用 SQL 迁移并配置邮箱登录。维护端
从环境读取 `SUPABASE_URL` 与 `SUPABASE_SECRET_KEY`；不要将密钥传给网页或
写入审核文件。前端只使用项目 URL 和 publishable key。

```bash
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py publish <vault>/Mathmap-Wiki
# 后续更新必须绑定当前云端版本
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py publish <vault>/Mathmap-Wiki --expected-version <当前云端版本>
```

发布器以最多 8 个并发任务上传不可变对象，每项下载并核对字节哈希；全部验证完成后调用
`publish_graph` 事务激活版本。任何对象失败都不激活新图。重复上传复用
相同对象；已有对象字节不同则拒绝覆盖。版本切换不触碰个人修改。
瞬时断流、连接失败、429 和部分 5xx 最多重试四次；权限错误与哈希不符
直接失败。重试不会覆盖不可变对象，也不会绕过全部文件校验。
网站应用独立保存在 `/Users/oven/Documents/ovenmathmap-app`，网站验收报告
保存在该项目的 `reports/`。skill 负责资料融合与编译；网站源码和部署配置
由独立应用项目维护。

本机 Python TLS 连接异常时，可在 `/Users/oven/Documents/ovenmathmap-app` 使用应用 README
所述的 `scripts/publish-cloud.mjs`。它调用相同编译器审计，使用 Node
长连接传输，仍须逐项核对完整版本并绑定预期云端版本。
该脚本通过网站项目 `.env.local` 中的 `MATHMAP_WIKI_COMPILER` 定位外部
编译器；不要将网站搬回 skill 项目，也不要复制编译器形成两个版本。
维护端 RPC `activate_graph(p_version,p_expected_version)` 可将指针退回已发布
版本，仍不删除任何个人数据。

首次配置缺失时完成本地构建、测试和导出，明确报告云端尚未验证；不要
创建假账号、伪造同步成功或把本地档案称为云端账户。

## 设计依据

- [Karpathy LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)：持久编纂、查询与巡检。
- [LLM Wiki 实现](https://llmwiki.cc/docs)：来源血缘、页面维护与图谱阅读。
- [数学知识网络](https://math-network.yisigeekchalk.com/about)：全局网络、局部关系及正文阅读。
- [cn-math-taxonomy](https://github.com/xiaoyang111222/cn-math-taxonomy)：局部先修图、深度控制和目录／图／详情布局。

参考项目用于研究思路和交互，不复制其知识数据到 Mathmap。
