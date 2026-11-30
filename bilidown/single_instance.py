"""单实例守卫：同一数据目录只允许一个桌面进程运行。

实现要点：

- 锁用内核文件锁（POSIX ``flock`` / Windows ``msvcrt.locking``）。锁随进程结束
  （包括崩溃、被强杀）由系统自动释放，不会留下需要手工清理的过期锁文件。
- 锁文件本身保持为空，运行信息（pid / port）写在独立的 JSON 文件里，避免
  在加锁的文件上做读写。
- 第二个实例启动时先尝试把已有窗口带到前台；做不到（比如源码方式运行、或
  主实例是无窗口模式）就退回到浏览器打开已有服务。

数据目录不可写时不做拦截，只是失去单实例保护——不能因此让应用起不来。
"""

from __future__ import annotations

import json
import os
import sys
import webbrowser
from pathlib import Path
from typing import Optional

LOCK_NAME = "bilidown.lock"
INFO_NAME = "bilidown.instance.json"

_DEFAULT_PORTS = {80, 443}


def _try_lock(handle) -> bool:
    """尝试对已打开的锁文件加排它非阻塞锁。"""
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(handle) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


class SingleInstance:
    """持有数据目录的排它锁；``acquire()`` 返回 False 表示已有实例在跑。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.lock_path = self.data_dir / LOCK_NAME
        self.info_path = self.data_dir / INFO_NAME
        self._handle = None
        self._acquired = False
        self._published = False

    @property
    def acquired(self) -> bool:
        return self._acquired

    def acquire(self) -> bool:
        if self._acquired:
            return True
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            handle = open(self.lock_path, "a+b")
        except OSError:
            # 目录不可写：放行，退化为无保护
            return True
        if not _try_lock(handle):
            handle.close()
            return False
        self._handle = handle
        self._acquired = True
        return True

    def publish(self, port: int, headless: bool = False) -> None:
        """记录本实例的 pid、端口与运行模式，供后续启动的实例唤起。"""
        if not self._acquired or port <= 0:
            return
        payload = json.dumps(
            {"pid": os.getpid(), "port": int(port), "headless": bool(headless)}
        )
        tmp = self.info_path.with_name(INFO_NAME + ".tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.info_path)
            self._published = True
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def release(self) -> None:
        handle, self._handle = self._handle, None
        self._acquired = False
        if handle is None:
            return
        _unlock(handle)
        try:
            handle.close()
        except OSError:
            pass
        if self._published:
            self._published = False
            try:
                self.info_path.unlink()
            except OSError:
                pass

    def __enter__(self) -> "SingleInstance":
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()


def read_instance_info(data_dir: Path) -> dict:
    """读取已运行实例的 ``{"pid", "port", "headless"}``；无有效记录时返回空字典。"""
    try:
        raw = json.loads((Path(data_dir) / INFO_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    pid, port = raw.get("pid"), raw.get("port")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return {}
    if not isinstance(port, int) or isinstance(port, bool) or port <= 0:
        return {}
    return {"pid": pid, "port": port, "headless": bool(raw.get("headless"))}


def _activate_macos(pid: int) -> bool:
    try:
        from AppKit import NSRunningApplication  # type: ignore[import-not-found]
    except Exception:
        return False
    try:
        import AppKit

        options = getattr(AppKit, "NSApplicationActivateIgnoringOtherApps", 1)
    except Exception:
        options = 1
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None or app.isTerminated():
        return False
    try:
        return bool(app.activateWithOptions_(options))
    except Exception:
        return False


def _activate_windows(pid: int) -> bool:
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    except Exception:
        return False

    found: list[int] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):  # noqa: ANN001
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
            return False
        return True

    try:
        user32.EnumWindows(proto(_callback), 0)
    except Exception:
        return False
    if not found:
        return False
    hwnd = found[0]
    try:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


def _activate_window(pid: int) -> bool:
    # 源码方式运行时进程并不属于某个 .app / 桌面程序，激活它只会把终端拉到前台，
    # 反而更让人困惑；这种情况交给浏览器兜底。
    if not getattr(sys, "frozen", False):
        return False
    if sys.platform == "darwin":
        return _activate_macos(pid)
    if os.name == "nt":
        return _activate_windows(pid)
    return False


def _open_url(url: str) -> bool:
    try:
        if webbrowser.open(url):
            return True
    except Exception:
        pass
    try:
        if os.name == "nt":
            starter = getattr(os, "startfile", None)
            if starter is not None:
                starter(url)
                return True
        elif sys.platform == "darwin":
            import subprocess

            subprocess.Popen(["open", url])  # noqa: S603,S607
            return True
        else:
            import subprocess

            subprocess.Popen(["xdg-open", url])  # noqa: S603,S607
            return True
    except OSError:
        pass
    return False


def activate_existing(data_dir: Path) -> bool:
    """唤起已运行的实例：优先把窗口带到前台，其次用浏览器打开它的地址。"""
    info = read_instance_info(data_dir)
    if not info:
        return False
    # 主实例是无窗口模式（命令行/后台起服务）：既没有窗口可激活，也不该替用户弹浏览器
    if info["headless"]:
        return False
    if _activate_window(info["pid"]):
        return True
    port = info["port"]
    if port in _DEFAULT_PORTS:  # 端口被系统换过，这两个值不该出现
        return False
    return _open_url(f"http://127.0.0.1:{port}")


def acquire_or_activate(data_dir: Path) -> Optional[SingleInstance]:
    """拿到锁返回守卫对象；已有实例在跑则唤起它并返回 None。"""
    guard = SingleInstance(data_dir)
    if guard.acquire():
        return guard
    activate_existing(data_dir)
    return None
