# 复用 TGDown external-UI 架构与行级状态机

新做的哔哩哔哩下载器不另起技术栈，而是复用 TGDown 已验证的架构：Python 后端 + aiohttp 内嵌 Web 服务（127.0.0.1）+ 无构建 vanilla JS SPA + pywebview 桌面壳（浏览器同 URL 可开）+ SQLite 持久化 + `/ws` 实时推送；并沿用其行级状态机（行持真状态，任务状态由行派生）与 `enqueue_batch` 单一入队路径。

为什么：这套骨架与下载源无关（B 站是标准 HTTP Range 下载，比 Telegram 场景更简单），有 909 个测试、83% 覆盖率背书；剪贴板监听、队列、续传、设置、i18n 机制全部直接复用。对比 JiJiDown 的 WPF 技术栈：WPF 绑死 Windows 且无浏览器双入口，放弃。

## Consequences

- 状态派生、`_verify_local_targets` 磁盘核验、"只对未来成立"的编辑语义等 TGDown 成熟决策直接继承。
- 合并（ffmpeg）是 TGDown 没有的行内新状态阶段，需要在派生优先级中插入 merging。
