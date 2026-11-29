# BiliDown 设计文档

版本：V1 设计定稿（2026-11-29）
状态：已达成共识，待实现

---

## 1. 概述

BiliDown 是一个哔哩哔哩视频下载器，产品形态与技术底座复刻 TGDown（见 `docs/adr/0001`）：Python 后端 + aiohttp 内嵌 Web 服务 + 无构建 vanilla JS SPA + pywebview 桌面壳，SQLite 持久化，`/ws` 实时推送。功能需求参照 JiJiDown（`S:\Program Files\JiJiDown\JiJiDownForWPF.exe`，.NET/WPF），技术栈不借鉴。

**核心价值**：链接/收藏夹/UP 主/合集四个来源，一个统一下载弹窗，账号可用的最高画质，断点续传，桌面级体验。

**明确不做（V2 清单，见 §17）**：直播录制、稍后再看、订阅自动下载、多账号、`au`/`md` 内容、en_US。

---

## 2. 技术栈

| 组件 | 选型 |
|---|---|
| 语言 | Python >= 3.10 |
| Web 服务 | aiohttp（127.0.0.1 内嵌） |
| UI | 原生 JS SPA（无构建）+ pywebview 桌面壳，浏览器同 URL 双入口 |
| 持久化 | SQLite（任务/行/来源缓存）+ cookie 文件（登录态） |
| 下载 | 内置 asyncio 引擎：HTTP Range 多线程分片 + `.part` 续传 |
| 合并 | 外部 ffmpeg（系统 PATH 优先，内嵌副本兜底） |
| B 站接入 | web 端 HTTP API（QR 登录 / playurl / 收藏夹 / 投稿 / 合集） |
| 打包 | PyInstaller 单文件 exe，内嵌 ffmpeg 与前端静态资源 |
| i18n | 后端 Python 目录单源，V1 仅 zh_CN |
| 测试 | pytest + pytest-asyncio，seam 测试模式沿用 TGDown |

依赖原则：不引入前端框架、不引入 ORM、不集成 yt-dlp/aria2（ADR-0003）。

---

## 3. 架构总览

```
┌────────────────────────────────────────────────┐
│  pywebview 桌面壳 / 浏览器                       │
│  static/ (index.html + app.js + style.css)      │
└───────────────┬────────────────────────────────┘
                │ REST + /ws
┌───────────────┴────────────────────────────────┐
│  aiohttp Web 服务                               │
│  api/ (tasks/login/settings/sources/naming/...) │
│  EventHub → /ws 扇出；剪贴板监听                 │
├────────────────────────────────────────────────┤
│  AsyncBridge 专用 asyncio 线程 + SignalBus        │
│  ┌──────────────────────────────────────────┐  │
│  │ Engine：任务编排、状态派生、enqueue_batch    │  │
│  │  ├ DASH 解析（playurl）                    │  │
│  │  ├ 分片下载器（Range + .part 续传）          │  │
│  │  ├ ffmpeg 合并（merging 态）                │  │
│  │  ├ 附件下载（封面/弹幕/字幕）                 │  │
│  │  └ API 节流器（全局 ≥300ms 间隔）            │  │
│  └──────────────────────────────────────────┘  │
├────────────────────────────────────────────────┤
│  bili/ API 客户端：QR 登录、playurl、收藏夹、      │
│  投稿、合集、番剧、风控识别（-412/-352）           │
├────────────────────────────────────────────────┤
│  Repository（SQLite）：Task / DownloadTarget /    │
│  fav_cache / up_cache / settings                │
└────────────────────────────────────────────────┘
```

线程模型、信号转 WS（SignalTap→EventHub）、进度 1s 节流、剪贴板去抖 1.2s——全部沿用 TGDown。

---

## 4. 目录结构规划

```
bilidown/
├── app.py               # AppController 组装 + main()
├── desktop_shell.py     # pywebview 壳
├── config.py            # Settings 数据类、用户数据目录
├── i18n.py + locales/zh_CN/
├── bili/                # B 站 API 层（对应 TGDown 的 tg/）
│   ├── client.py        # HTTP 客户端 + cookie + 风控识别
│   ├── auth.py          # QR 登录轮询、cookie 导入、游客模式
│   ├── playurl.py       # DASH 流解析、画质/音轨选择
│   ├── video.py         # 视频信息、分P、web 接口
│   ├── bangumi.py       # 番剧/影视/课程（ss/ep）
│   ├── collection.py    # 合集/列表
│   ├── favorites.py     # 收藏夹
│   ├── uploads.py       # UP 主投稿
│   └── links.py         # URL 解析（b23.tv/BV/av/ss/ep/favlist/space/medialist）
├── engine/
│   ├── engine.py        # 门面：编排、派生状态、_run_task
│   ├── dash_runner.py   # 行执行：分片下载 → 合并 → 附件
│   ├── downloader.py    # 分片下载机制层（.part、重试、磁盘余量）
│   ├── merger.py        # ffmpeg 调用与探测
│   ├── batch.py         # enqueue_batch 单一入队路径 + TargetPlan
│   ├── ledgers.py       # queue/progress 记账
│   ├── bridge.py / signals.py
├── storage/
│   ├── models.py        # Task / DownloadTarget
│   └── repository.py    # SQLite 仓储
├── web/
│   ├── server.py / hub.py / clipboard_watch.py
│   ├── api/             # 路由按域拆包
│   └── static/          # SPA
└── tools/ffmpeg/        # 内嵌 ffmpeg 副本（打包 datas）
```

从 TGDown 复制骨架后：删 `tg/`、`engine/tdl*.py`、`engine/scanner.py`、`engine/saved_jobs.py`、`engine/channels.py`，替换为 `bili/` 与 `dash_runner.py`/`merger.py`。

---

## 5. 领域模型

### 5.1 任务 → 行的展开规则

| 内容类型 | 内容根键 | 任务包含 |
|---|---|---|
| 普通视频 | BV 号 | 每分P一行（单P = 1 行） |
| 合集/列表 | 合集 ID | 每成员视频展开成分P行 |
| 番剧/影视/课程 | ss 号（或单 ep） | 每集一行 |

- 行唯一键：`task_id + 内容ID`，内容ID = `BV:page` 或 `ep`。
- **并入键** = 内容根键 + 保存目录：同根键同目录再次下发 → `TargetPlan` 差额并入已有任务；不同目录 → 新任务。
- 行状态为真状态；任务状态永远派生（ADR-0001 模式，派生优先级见 §7）。
- 启动时 `_verify_local_targets`：done 行文件被删/大小不符 → 自动回队补齐。
- 删除行 = 转 `skipped`（扛住重扫）。

### 5.2 数据模型（SQLite）

- **task**：id、根键、类型（video/collection/bangumi）、标题、封面、up 主、保存目录、命名模板快照、画质档、仅音频标志、附件开关快照、batch_id、创建时间。
- **download_target**：id、task_id、内容ID（BV:page / ep）、行标题、最终路径、分片大小账本、状态、错误信息、重试计数、UNIQUE(task_id, 内容ID)。
- **session**：cookie blob、账号昵称/UID/大会员标志、登录方式。
- **fav_cache / up_cache**：来源浏览缓存（分页游标、增量水位）。
- **settings**：键值（防抖 600ms 改即存，凭据红线沿用——cookie 永不出 `/api`）。

### 5.3 附件

附件不独立成行，跟随所属行：封面 jpg（默认开）、弹幕转 ASS（默认开，XML 原始默认不留、设置可开）、CC 字幕转 srt（有则下、取不到静默跳过）。

---

## 6. 登录与账号

三档：**游客**（360P/480P 基础画质，部分内容不可下）→ **QR 扫码**（web 端二维码接口轮询）→ **cookie 导入**兜底。单账号。

登录态 = cookie 存本地；连接状态五态沿用（connecting/connected/need_login/error/disconnected）；`auth_error()` 单点门卫沿用。大会员自动解锁高画质，不做任何破解。

---

## 7. 状态机

**行状态**（真状态）：
`queued → downloading → merging → done`
旁路：`paused / failed / skipped`

**任务派生优先级**：`downloading > merging > failed > paused > queued > done`

merging 是相对 TGDown 新增的阶段：DASH 音视频两路分片均下载完成后、ffmpeg 合并完成前。合并失败 → 行 `failed`（分片 `.part` 保留，重试只重合并不重下）。仅音频模式无 merging（m4a 直存；mp3 转码视同 merging）。

重试语义沿用 TGDown：只重试可恢复错误（网络/超时/文件占用），5 次指数退避；风控（-412/-352）→ **立即自动暂停全队列** + 弹提示，不占行重试预算，不做自动对抗；磁盘余量预估 +50MB 保护沿用。

---

## 8. 下载引擎

单行执行流水（`dash_runner.py`）：

1. **playurl 解析**（经全局节流器 ≥300ms/API 请求）：取 DASH 清单，按画质策略选流。
2. **画质策略**：默认账号可用最高档；任务级可指定（最高/1080P/720P…），无权限自动降级到最近可用档并在结果中标注。视频编码默认 AVC（高级设置可切 HEV/AV1）；音频默认最高码率非杜比轨，任务级可指定。
3. **分片下载**：视频/音频两路各自 `.part.<target_id>` 文件，HTTP Range 多线程分片（每文件默认 2 连接），字节级续传，完成才改最终名；同名冲突 `_2` 递增（upfront 预留沿用）。
4. **ffmpeg 合并**：两路 → mp4（`-c copy` 零转码）；仅音频 → m4a 直存改名或 mp3 320k 转码。运行时优先系统 PATH ffmpeg，fallback 内嵌副本。
5. **附件**：封面/弹幕/字幕按任务快照开关下载与转换。

全局并发：`asyncio.Semaphore(3)`（1–10 可调）；进度账本 1s 节流经 `/ws` 推送。

---

## 9. 下发来源与统一下载弹窗

四个来源全部汇入 `enqueue_batch`（单一入队路径）+ **统一下载弹窗**：

| 来源 | 入口 | 弹窗内条目 |
|---|---|---|
| 链接解析 | 剪贴板监听（去抖 1.2s）+ 手动粘贴 | 视频→分P；合集→成员；番剧→集 |
| 收藏夹 | 侧栏收藏夹浏览（fav_cache） | 夹内视频勾选 |
| UP 主投稿 | `space/UID` 链接或输入 | 投稿分页列表勾选 |
| 合集/季节 | 链接解析命中 | 成员视频勾选 |

URL 识别范围：`b23.tv`、`/video/BV|av`（含 `?p=`）、`/bangumi/play/ss|ep`、`/medialist`/合集、`/favlist`、`/space/UID`。

弹窗内容：条目清单（勾选/全选/反选 + 数量与总大小预估）、画质档、仅音频开关、附件开关（覆写默认）、保存目录与命名实时预览、并入提示（"该内容已存在任务，将差额并入"）。

**编辑语义"只对未来成立"**：任务创建后仅可编辑名称/保存目录/命名规则；画质/附件/勾选范围不可改——改勾选走重扫差额确认（`TargetPlan` 先算后写），改画质 = 新建任务。

---

## 10. 命名规则

命名规则引擎复用 TGDown（变量插值 + 非法字符清洗 + 实时预览），三套默认模板：

| 类型 | 默认模板 | 单项退化 |
|---|---|---|
| 普通视频 | `{up}/{title}/P{page:02d}_{part}.mp4` | 单P → `{up}/{title}.mp4` |
| 合集 | `{up}/{collection}/{title}/P{page:02d}_{part}.mp4` | — |
| 番剧/课程 | `{season}/{ep_index:02d}_{ep_title}.mp4` | — |

变量集：`{up} {title} {part} {page} {collection} {season} {ep_index} {ep_title} {bvid} {date}`；仅音频模式扩展名自动替换（m4a/mp3）。

---

## 11. UI 结构

单页 SPA，沿用 TGDown 布局语言：

- **主区**：任务列表（状态徽标、进度、速度、行数汇总、批量 chip 过滤）+ 任务详情（行清单弹窗：全部/未完成/失败）。
- **侧栏**：登录状态卡、来源入口（收藏夹/UP 主/合集浏览）、新建任务。
- **统一下载弹窗**：见 §9。
- **设置五页**：
  1. 常规：默认保存目录、语言、启动行为
  2. 下载：全局并发、每文件连接数、重试、画质默认策略、视频编码偏好
  3. 命名：三套模板 + 实时预览
  4. 附件：封面/弹幕/字幕默认开关、XML 保留、仅音频默认格式
  5. 高级：代理、ffmpeg 路径、API 节流间隔、日志

i18n：机制单源沿用（ADR-0004），V1 仅 zh_CN。

---

## 12. Web API 面（aiohttp 路由）

```
GET  /api/tasks              POST /api/tasks            DELETE /api/tasks/{id}
POST /api/tasks/{id}/pause | resume | retry | rescan
GET  /api/tasks/{id}/targets
POST /api/batch/preview      POST /api/batch/commit     # TargetPlan 先算后写
GET  /api/auth/status        POST /api/auth/qr/start    GET /api/auth/qr/poll
POST /api/auth/cookie        POST /api/auth/logout
GET  /api/settings           PATCH /api/settings        # 凭据红线：cookie 不出站
GET  /api/favorites          GET /api/favorites/{id}
GET  /api/uploads?uid=       GET /api/collections/{id}
GET  /api/naming/preview
GET  /api/i18n               GET  /ws
```

---

## 13. 测试策略（沿用 TGDown seam 模式）

- FakeRequest 替身隔离 B 站 API；路由表全覆盖断言；`*_count` 命名契约。
- 行状态机决策表测试（含 merging 插入后的派生优先级）。
- 风控暂停路径、磁盘核验回补、并入键差额合并、命名退化（单P）为重点用例。
- 凭据红线测试：cookie 不出现在任何 `/api/settings` 响应。

---

## 14. 里程碑

| 里程碑 | 内容 | 验收 |
|---|---|---|
| M1 骨架 | fork TGDown 骨架、`bili/client.py` + QR 登录、playurl 解析、单视频命令行下载 | 命令行下载一个 1080P 视频并合并成功 |
| M2 引擎 | SQLite 任务/行、状态机（含 merging）、分片续传、并发、风控暂停 | 暂停/重启/断网重试全链路 |
| M3 UI | SPA 任务列表 + 统一下载弹窗 + 设置五页 + /ws | 桌面壳完整走通链接下载 |
| M4 来源 | 剪贴板监听、收藏夹、UP 主投稿、合集 | 四来源全部经 enqueue_batch 入队 |
| M5 附件与打磨 | 封面/弹幕/字幕、仅音频、命名预览、i18n zh_CN、打包内嵌 ffmpeg | PyInstaller 单文件 exe 开箱即用 |

---

## 15. V2 清单（明确排除在 V1 外）

直播录制、稍后再看来源、订阅式自动下载（UP 主/收藏夹增量定时）、多账号、`au` 音频页、`md` 漫画、en_US 文案、安装器/自动升级。

---

## 16. 关联文档

- `GLOSSARY.md` — 领域词汇表
- `docs/adr/0001` — 复用 TGDown 架构与行级状态机
- `docs/adr/0002` — 独立仓库、fork 骨架
- `docs/adr/0003` — 单内置引擎，不集成 yt-dlp/aria2
- `docs/adr/0004` — i18n 机制保留、V1 仅 zh_CN
