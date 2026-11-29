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

## 开发运行

```powershell
python -m venv .venv
.venv\Scripts\pip install -e . pytest pytest-asyncio aiohttp
.venv\Scripts\python -m bilidown        # 桌面壳（回退浏览器）
.venv\Scripts\python -m bilidown.cli --help
.venv\Scripts\python -m pytest tests -q
```

ffmpeg 依赖：优先设置中的路径 → PATH → `tools/ffmpeg/ffmpeg.exe`。

## 打包

```powershell
Copy-Item <你的 ffmpeg.exe> tools\ffmpeg\ffmpeg.exe   # 内嵌进单文件 exe
.venv\Scripts\pip install pyinstaller
.venv\Scripts\python -m PyInstaller bilidown.spec --noconfirm
# 产物 dist\BiliDown.exe（单文件，内嵌 ffmpeg 与前端静态资源）
```

调试可设环境变量：`BILIDOWN_NO_BROWSER=1`（不打开窗口，仅起服务）、`BILIDOWN_HOME=<dir>`（数据目录）。

## 数据

- 数据目录：`%LOCALAPPDATA%\BiliDown`（可用 `BILIDOWN_HOME` 覆盖）：`settings.json`、`bilidown.db`（SQLite）、cookie
- 下载目录：默认 `Downloads\BiliDown`，设置中可改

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
