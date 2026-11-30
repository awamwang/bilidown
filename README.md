# BiliDown

哔哩哔哩视频下载器（桌面应用）。支持普通视频、多P、合集（UGC season）、番剧（pgc）、收藏夹、UP 主投稿批量下载；DASH 流分片下载 + ffmpeg 合并；封面 / 弹幕（ASS）/ CC 字幕（srt）附件；命名模板自定义；扫码登录；风控自动暂停。

架构与决策详见 `docs/design.md`、`GLOSSARY.md`、`docs/adr/`。

## 功能

- 来源：BV/av 链接、b23.tv 短链、多P、UGC 合集、番剧 ss/ep、收藏夹、UP 投稿、剪贴板自动识别
- 下载：内置 DASH 引擎（.part 续传 + Sidecar 位图、多连接、断点续传）、行级状态机、并发与暂停/重试、磁盘已有文件核验跳过
- 附件：封面 jpg、弹幕 XML→ASS（滚动/顶部/底部、弹幕池分道）、CC 字幕→srt、可选保留弹幕 XML
- 音频：任务级仅音频开关（m4a / mp3）
- 命名：视频/合集/番剧三套模板，设置页实时预览
- 界面：内嵌 Web 服务 + 原生 JS SPA（无构建），pywebview 桌面壳（未安装时回退浏览器）
- i18n：单源机制，V1 仅 zh_CN

## 界面

任务列表：封面、UP 主、分 P 完成度与逐任务进度，按 进行中 / 已完成 / 失败 筛选。

![任务列表](docs/images/main.png)

任务明细：逐分 P 的状态、体积、文件路径，可直接定位文件或跳转原视频。

![任务明细](docs/images/task-rows.png)

新建下载：粘贴链接或 BV 号即可，支持画质选择、附件开关、保存目录与磁盘剩余空间提示。

![新建下载](docs/images/new-task.png)

命名模板设置：变量说明 + 视频 / 合集 / 番剧三套模板，输入时实时预览成品文件名。

![命名模板设置](docs/images/settings-naming.png)

## 开发运行

Windows（PowerShell）：

```powershell
python -m venv .venv
.venv\Scripts\pip install -e . pytest pytest-asyncio aiohttp
.venv\Scripts\python -m bilidown        # 桌面壳（回退浏览器）
.venv\Scripts\python -m bilidown.cli --help
.venv\Scripts\python -m pytest tests -q
```

macOS / Linux（bash/zsh）：

```bash
python3 -m venv .venv
.venv/bin/pip install -e . pytest pytest-asyncio aiohttp
.venv/bin/python -m bilidown
.venv/bin/python -m bilidown.cli --help
.venv/bin/python -m pytest tests -q
```

ffmpeg 依赖：优先设置中的路径 → PATH → `tools/ffmpeg/ffmpeg.exe`（Windows）/ `tools/ffmpeg/ffmpeg`（macOS/Linux）。

## 打包

Windows（单文件 exe）：

```powershell
Copy-Item <你的 ffmpeg.exe> tools\ffmpeg\ffmpeg.exe   # 内嵌进单文件 exe
.venv\Scripts\pip install pyinstaller
.venv\Scripts\python -m PyInstaller bilidown.spec --noconfirm
# 产物 dist\BiliDown.exe（单文件，内嵌 ffmpeg 与前端静态资源）
```

macOS（`.app` bundle，建议用 evermeet.cx 的静态 ffmpeg）：

```bash
cp $(which ffmpeg) tools/ffmpeg/ffmpeg   # 可选；未放置时打包脚本自动从 PATH 取
.venv/bin/pip install pywebview pyinstaller
.venv/bin/python -m PyInstaller bilidown-macos.spec --noconfirm
codesign --force --deep --sign - dist/BiliDown.app   # ad-hoc 签名，本机可运行
# 产物 dist/BiliDown.app（内嵌 ffmpeg、icns 图标与前端静态资源）
```

> 分发到其它 Mac 时 ad-hoc 签名仍会触发 Gatekeeper 提示；正式分发需 Developer ID 签名与公证。本机若提示“无法打开”，可执行 `xattr -cr dist/BiliDown.app`。
> 首次写入下载 / 桌面 / 文稿目录时，macOS 会弹出文件访问权限请求（TCC），允许即可；误拒后在「系统设置 → 隐私与安全性 → 文件与文件夹」中重新授权。
> 图标源变更时用 `.venv/bin/python assets/gen_icon.py` 重新生成 `.png/.ico/.icns`。

调试可设环境变量：`BILIDOWN_NO_BROWSER=1`（不打开窗口，仅起服务）、`BILIDOWN_HOME=<dir>`（数据目录）。

## 数据

- 数据目录：Windows `%LOCALAPPDATA%\BiliDown`；macOS `~/Library/Application Support/BiliDown`（若旧版 `~/.bilidown` 已存在则继续沿用）；Linux `~/.bilidown`。均可用 `BILIDOWN_HOME` 覆盖。内含 `settings.json`、`bilidown.db`（SQLite）、cookie
- 下载目录：默认 `~/Downloads/BiliDown`，设置中可改；支持 `~` 与环境变量（如 `~/Movies/BiliDown`）
- 单实例：同一数据目录同时只允许一个桌面实例。重复启动会唤起已有窗口（主实例是无窗口模式时直接退出）。锁为内核文件锁（`bilidown.lock`），进程崩溃或被强杀后由系统自动释放，无需手工清理

## 目录

```
bilidown/
├── bili/         # B站 API 客户端（WBI 签名、节流、风控、playurl、来源解析）
├── engine/       # 下载引擎（行执行、分片下载、合并、附件、批量入队）
├── storage/      # SQLite 仓储与领域模型
├── web/          # aiohttp 服务、REST API、WebSocket 推送、剪贴板监听
├── locales/      # i18n 文案
└── cli.py / desktop_shell.py
```

## 约束

- 风控（-412 / -352）触发时自动暂停全队列，请等待或降低频率后手动继续，不做自动对抗
- 收藏夹、UP 投稿浏览需登录；游客可下载 720P 及部分番剧
