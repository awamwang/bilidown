# -*- mode: python ; coding: utf-8 -*-
"""macOS 打包配置：生成 dist/BiliDown.app（onedir bundle）。

用法：
    # 可选：把 ffmpeg 放到 tools/ffmpeg/ffmpeg；未提供时自动从 PATH 取
    # CI 用 .github/scripts/build-macos.sh，会自动准备 ffmpeg、校验架构、
    # 构建、ad-hoc 签名并打包 zip + sha256。
    .venv/bin/python -m PyInstaller bilidown-macos.spec --noconfirm
    codesign --force --deep --sign - dist/BiliDown.app   # 本机 ad-hoc 签名

版本号来自 BILIDOWN_VERSION 环境变量；未设置时回退到 0.1.0
（CI 脚本会从 v* tag 或 pyproject.toml 注入该变量）。
"""
import os
from pathlib import Path
import shutil

block_cipher = None
ROOT = Path(SPECPATH)
VERSION = os.environ.get("BILIDOWN_VERSION", "0.1.0")

datas = [
    (str(ROOT / "bilidown" / "web" / "static"), "bilidown/web/static"),
]

# 内嵌 ffmpeg：优先工具目录，其次取 PATH 中的（evermeet 静态版最合适）
ffmpeg = ROOT / "tools" / "ffmpeg" / "ffmpeg"
if not ffmpeg.is_file():
    found = shutil.which("ffmpeg")
    if found:
        ffmpeg = Path(found)
if ffmpeg.is_file():
    datas.append((str(ffmpeg), "tools/ffmpeg"))
else:
    print("WARNING: ffmpeg not found; app will depend on a system ffmpeg")

a = Analysis(
    [str(ROOT / "run_desktop.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=["bilidown.locales.zh_CN"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6"],
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BiliDown",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BiliDown",
)

app = BUNDLE(
    coll,
    name="BiliDown.app",
    icon=str(ROOT / "assets" / "icon.icns"),
    bundle_identifier="com.bilidown.desktop",
    info_plist={
        "CFBundleName": "BiliDown",
        "CFBundleDisplayName": "BiliDown",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "10.13.0",
    },
)
