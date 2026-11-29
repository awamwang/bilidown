from __future__ import annotations

import asyncio
import sys
from typing import Callable, Optional

from ..bili.video import parse_url

POLL_INTERVAL = 1.2
MAX_TEXT_LEN = 512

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
else:

    def read_clipboard_text() -> str:
        return ""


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
        return sys.platform == "win32"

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
