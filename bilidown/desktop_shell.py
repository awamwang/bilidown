from __future__ import annotations

import asyncio
import os
import threading
import webbrowser


def main() -> None:
    from .app import AppController

    controller = AppController()
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    holder: dict[str, int] = {}

    def serve() -> None:
        asyncio.set_event_loop(loop)
        port = int(os.environ.get("BILIDOWN_PORT", "0"))
        actual = loop.run_until_complete(controller.start_server(port=port))
        holder["port"] = actual
        ready.set()
        loop.run_forever()
        loop.run_until_complete(controller.stop())
        loop.close()

    thread = threading.Thread(target=serve, name="bilidown-server", daemon=True)
    thread.start()
    ready.wait()
    url = f"http://127.0.0.1:{holder.get('port', 0)}"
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


if __name__ == "__main__":
    main()
