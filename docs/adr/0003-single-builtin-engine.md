# 单内置下载后端，不集成 yt-dlp/aria2

只做内置 DASH 多线程分片下载引擎 + ffmpeg 合并；不做 TGDown 式的外部后端（tdl 的对应物 yt-dlp / aria2）。

为什么：yt-dlp 本身就是完整的 B 站下载器，给 yt-dlp 做壳没有产品价值；单后端可以砍掉 TGDown 整条 tdl fallback 决策树（无链接行降级、错误回滚重排、登录共享 fail-closed），显著降低复杂度。B 站 DASH 是标准 HTTP Range 流，内置引擎实现成本低。

## Consequences

- `Settings.downloader` 二选一切换及其每轮重读逻辑不复用。
- ffmpeg 是硬依赖，随安装包分发（见 ADR-0004）。
