# BiliDown

<p align="center">
  <a href="https://github.com/awamwang/bilidown/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/awamwang/bilidown/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/awamwang/bilidown/blob/main/LICENSE"><img alt="license" src="https://img.shields.io/badge/license-GPL--3.0-FB7299"></a>
  <a href="https://github.com/awamwang/bilidown/releases"><img alt="platform" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-00AEEC"></a>
  <a href="https://github.com/awamwang/bilidown"><img alt="python" src="https://img.shields.io/badge/python-%E2%89%A5%203.10-3DDC97"></a>
  <a href="https://github.com/awamwang/bilidown/releases"><img alt="download" src="https://img.shields.io/badge/download-Releases-FB7299"></a>
</p>

> **项目主页 / Landing page**：仓库根 [`index.html`](index.html)（深色主题，可开 GitHub Pages 直接访问）· **操作手册**：[`docs/USER-GUIDE.md`](docs/USER-GUIDE.md)

哔哩哔哩视频下载器（桌面应用）。支持普通视频、多P、合集（UGC season）、番剧（pgc）、收藏夹、UP 主投稿批量下载；DASH 流分片下载 + ffmpeg 合并；封面 / 弹幕（ASS）/ CC 字幕（srt）附件；命名模板自定义；扫码登录；风控自动暂停。

架构与决策详见 `docs/design.md`、`GLOSSARY.md`、`docs/adr/`；**日常使用请见 [操作手册](docs/USER-GUIDE.md)**。

> **BiliDown** is a desktop Bilibili downloader (Windows / macOS / Linux). It handles ordinary videos, multi-part videos, collections (UGC seasons), bangumi (pgc), favorites and a UP-master's uploads in batch — with DASH segmented download + resume, ffmpeg lossless muxing, cover / danmaku (ASS) / CC-subtitle (srt) attachments, customizable naming templates, QR login, and auto-pause on risk control. It only fetches what your own account is entitled to — no cracking, no uploads.

## 下载 / Download

| 方式 | 说明 |
|---|---|
| **桌面版（推荐）** | 从 [GitHub Releases](https://github.com/awamwang/bilidown/releases) 下载单文件 `BiliDown.exe`（Windows），或按芯片选 `BiliDown-macOS-arm64.zip` / `BiliDown-macOS-x86_64.zip`（macOS），已内嵌 ffmpeg 与前端资源，免 Python 环境 |
| **源码运行** | 需 Python ≥ 3.10：`pip install -e .` 后 `python -m bilidown`（详见下方「开发运行」与 [操作手册](docs/USER-GUIDE.md)） |

> macOS 为 ad-hoc 签名，首次打开被 Gatekeeper 拦截时可执行 `xattr -cr BiliDown.app`。请仅用于个人学习与合法用途，尊重平台内容与创作者版权。

## 功能

- 来源：BV/av 链接、b23.tv 短链、多P、UGC 合集、番剧 ss/ep、收藏夹、UP 投稿、剪贴板自动识别
- 下载：内置 DASH 引擎（.part 续传 + Sidecar 位图、多连接、断点续传）、行级状态机、并发与暂停/重试、磁盘已有文件核验跳过
- 附件：封面 jpg、弹幕 XML→ASS（滚动/顶部/底部、弹幕池分道）、CC 字幕→srt、可选保留弹幕 XML
- 音频：任务级仅音频开关（m4a / mp3）
- 命名：视频/合集/番剧三套模板，设置页实时预览
- 界面：内嵌 Web 服务 + 原生 JS SPA（无构建），pywebview 桌面壳（未安装时回退浏览器）
- i18n：单源机制，V1 仅 zh_CN

## 功能亮点

| 能力 | 说明 | 关键参数 |
|---|---|---|
| 多来源下发 | 链接 / 短链 / 多P / 合集 / 番剧 / 收藏夹 / UP 投稿 / 剪贴板识别，统一汇入单一入队路径 | 4 来源 → 1 弹窗 |
| DASH 分片续传 | HTTP Range 多线程分片，`.part` 字节级断点续传，断网重启只补缺口 | 全局并发 1–10，每文件默认 2 连接 |
| ffmpeg 零转码合并 | 音视频两路下完 `-c copy` 直接合成 mp4，不掉画质 | 合并失败重试只重合并不重下 |
| 账号最高画质 | 取账号可用最高档，无权限自动降级并标注 | 大会员自然解锁高码率，不破解 |
| 弹幕 / 字幕 / 封面 | 封面 jpg、弹幕转 ASS（分道）、CC 字幕转 srt | XML 可选保留；字幕无则静默跳过 |
| 命名模板 | 视频 / 合集 / 番剧三套模板，非法字符清洗，实时预览 | 同名冲突 `_2` 递增 |
| 本地运行 | 数据全在本机，cookie 不出站、无上传、无遥测 | SQLite + cookie 本地存储 |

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

**命令行入口**：上面的 `pip install -e .` 会按 `pyproject.toml` 的 `[project.scripts]`（`bilidown = "bilidown.cli:main"`）在 venv 的 `Scripts\`（Windows）/ `bin/`（macOS·Linux）生成 `bilidown` 命令；**激活该 venv 后**即可直接 `bilidown login` / `bilidown download <url>` / `bilidown status` 等（详见 [`docs/USER-GUIDE.md`](docs/USER-GUIDE.md) §9）。不想装到 PATH 可用等价的 `python -m bilidown.cli`。注意两点：`python -m bilidown`（不带 `.cli`）启动的是**桌面应用**；打包的 `BiliDown.exe` / `.app` 是 **GUI 程序**（PyInstaller 入口 `run_desktop.py`、`console=False`），**不含** CLI 子命令——命令行能力只随 `pip install` 而来。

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

## CI 与发布

GitHub Actions 两条流水线：

- **CI**（[`.github/workflows/ci.yml`](.github/workflows/ci.yml)）：push / PR 时在 Ubuntu / Windows / macOS 上跑 `pytest`（Python 3.10 与 3.12）；另在 macOS arm64（`macos-latest`）与 x86_64（`macos-15-intel`）上把 `.app` 真打包一遍，校验 ffmpeg / 可执行文件架构、内嵌资源与 `Info.plist` 版本，产出 zip + sha256 作为 7 天有效期的 Artifact。
- **发布**（[`.github/workflows/release.yml`](.github/workflows/release.yml)）：推 `v*` tag 即自动测试、打包并发布 GitHub Release，例如：

  ```bash
  git tag v0.2.0
  git push origin v0.2.0
  ```

  Release 资产（各附 `.sha256` 校验文件，Release Notes 自动生成）：

  | 资产 | 说明 |
  | --- | --- |
  | `BiliDown.exe` | Windows x64 单文件，内嵌 BtbN GPL 版 ffmpeg |
  | `BiliDown-macOS-arm64.zip` | macOS（Apple Silicon）`BiliDown.app`，ad-hoc 签名，内嵌原生 arm64 ffmpeg |
  | `BiliDown-macOS-x86_64.zip` | macOS（Intel）`BiliDown.app`，ad-hoc 签名，内嵌 x86_64 ffmpeg |

  也可在 Actions 页手动触发（workflow_dispatch）做一次只出构建产物、不发布 Release 的试构建。版本号从 tag 或 `pyproject.toml` 读取并写入 `Info.plist`。两条流水线共用 [`.github/scripts/build-macos.sh`](.github/scripts/build-macos.sh) 打包逻辑，本地也可 `bash .github/scripts/build-macos.sh arm64` 复现。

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
