from __future__ import annotations

import asyncio
import os
import sys
import threading
import webbrowser


def main() -> None:
    from .app import AppController
    from .config import default_data_dir
    from .single_instance import acquire_or_activate

    data_dir = default_data_dir()
    # 同一数据目录只允许一个实例，否则会重复起服务、并发写同一个 SQLite
    guard = acquire_or_activate(data_dir)
    if guard is None:
        # 已有实例在跑：已尝试把它的窗口带到前台（或退回到浏览器打开）
        if sys.stdout is not None:
            print("BiliDown is already running; activated the existing instance.")
        return

    try:
        controller = AppController(data_dir)
        loop = asyncio.new_event_loop()
        ready = threading.Event()
        holder: dict[str, int] = {}

        def serve() -> None:
            asyncio.set_event_loop(loop)
            port = int(os.environ.get("BILIDOWN_PORT", "0"))
            actual = loop.run_until_complete(controller.start_server(port=port))
            holder["port"] = actual
            guard.publish(actual, headless=bool(os.environ.get("BILIDOWN_NO_BROWSER")))
            ready.set()
            loop.run_forever()
            loop.run_until_complete(controller.stop())
            loop.close()

        thread = threading.Thread(target=serve, name="bilidown-server", daemon=True)
        thread.start()
        ready.wait()
        url = f"http://127.0.0.1:{holder.get('port', 0)}"
        # macOS/Windows 以窗口模式（无控制台）启动时 sys.stdout 可能为 None
        if sys.stdout is not None:
            print(f"BiliDown serving at {url}")
        try:
            if os.environ.get("BILIDOWN_NO_BROWSER"):
                thread.join()
                return
            import webview

            webview.create_window("BiliDown", url, width=1180, height=800, min_size=(960, 640))
            webview.start()
        except ImportError:
            webbrowser.open(url)
            thread.join()
        finally:
            if thread.is_alive():
                loop.call_soon_threadsafe(loop.stop)
                thread.join(timeout=10)
    finally:
        guard.release()


if __name__ == "__main__":
    main()
