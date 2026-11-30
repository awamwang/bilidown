from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from typing import Callable, Optional

from ..bili.video import parse_url

POLL_INTERVAL = 1.2
MAX_TEXT_LEN = 512


def _which_abs(candidate: str) -> Optional[str]:
    """优先使用给定的绝对路径，否则退回 PATH 查找。"""
    if os.path.isabs(candidate):
        return candidate if os.path.exists(candidate) else None
    return shutil.which(candidate)


if sys.platform == "win32":
    import ctypes

    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _user32.GetClipboardData.restype = ctypes.c_void_p
    _user32.GetClipboardData.argtypes = [ctypes.c_uint]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    CF_UNICODETEXT = 13

    def read_clipboard_text() -> str:
        if not _user32.OpenClipboard(None):
            return ""
        try:
            handle = _user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = _kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.c_wchar_p(ptr).value or ""
            finally:
                _kernel32.GlobalUnlock(handle)
        finally:
            _user32.CloseClipboard()

    def write_clipboard_text(text: str) -> bool:
        # Windows 侧由前端 navigator.clipboard / execCommand 负责写入
        return False

    CLIPBOARD_AVAILABLE = True

elif sys.platform == "darwin":
    def read_clipboard_text() -> str:
        exe = _which_abs("/usr/bin/pbpaste")
        if not exe:
            return ""
        try:
            out = subprocess.run([exe], capture_output=True, timeout=2, check=False)
        except (OSError, subprocess.SubprocessError):
            return ""
        return out.stdout.decode("utf-8", "replace")

    def write_clipboard_text(text: str) -> bool:
        exe = _which_abs("/usr/bin/pbcopy")
        if not exe:
            return False
        try:
            subprocess.run([exe], input=text.encode("utf-8"), timeout=2, check=False)
        except (OSError, subprocess.SubprocessError):
            return False
        return True

    CLIPBOARD_AVAILABLE = True

else:
    _READ_TOOLS = (
        ("wl-paste", ["--no-newline"]),
        ("xclip", ["-selection", "clipboard", "-o"]),
        ("xsel", ["--clipboard", "--output"]),
    )
    _WRITE_TOOLS = (
        ("wl-copy", []),
        ("xclip", ["-selection", "clipboard"]),
        ("xsel", ["--clipboard", "--input"]),
    )

    def read_clipboard_text() -> str:
        for tool, args in _READ_TOOLS:
            exe = shutil.which(tool)
            if not exe:
                continue
            try:
                out = subprocess.run([exe, *args], capture_output=True, timeout=2, check=False)
            except (OSError, subprocess.SubprocessError):
                continue
            return out.stdout.decode("utf-8", "replace")
        return ""

    def write_clipboard_text(text: str) -> bool:
        for tool, args in _WRITE_TOOLS:
            exe = shutil.which(tool)
            if not exe:
                continue
            try:
                subprocess.run([exe, *args], input=text.encode("utf-8"), timeout=2, check=False)
            except (OSError, subprocess.SubprocessError):
                continue
            return True
        return False

    CLIPBOARD_AVAILABLE = bool(
        shutil.which("wl-paste") or shutil.which("xclip") or shutil.which("xsel")
    )


WATCH_KINDS = ("video", "bangumi", "collection", "favlist", "space", "short")


def classify_clipboard_text(text: str) -> tuple[str, str]:
    """把剪贴板文本分类为 (url, kind)；不是可监听链接时返回 ("", "none")。"""
    stripped = text.strip()
    if not stripped or len(stripped) > MAX_TEXT_LEN or "\n" in stripped or "\r" in stripped:
        return "", "none"
    link = parse_url(stripped)
    if link.kind in WATCH_KINDS:
        return stripped, link.kind
    return "", "none"


class ClipboardWatcher:
    def __init__(
        self, on_link: Callable[[str], None], interval: float = POLL_INTERVAL
    ) -> None:
        self.on_link = on_link
        self.interval = interval
        self._task: Optional[asyncio.Task] = None
        self._last = ""

    @property
    def available(self) -> bool:
        return CLIPBOARD_AVAILABLE

    @property
    def running(self) -> bool:
        return self._task is not None

    async def start(self) -> None:
        if not self.available or self._task is not None:
            return
        self._last = ""
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while True:
            # 先读再睡：开启时立即读一次剪切板，检测到链接马上回调
            try:
                text = read_clipboard_text()
            except Exception:
                text = ""
            if text and text != self._last:
                self._last = text
                stripped = text.strip()
                if len(stripped) <= MAX_TEXT_LEN and "\n" not in stripped and "\r" not in stripped:
                    link = parse_url(stripped)
                    if link.kind in WATCH_KINDS:
                        self.on_link(stripped)
            await asyncio.sleep(self.interval)
