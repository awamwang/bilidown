from __future__ import annotations

import asyncio
import os
import webbrowser


async def open_desktop(url: str) -> None:
    if os.environ.get("BILIDOWN_NO_BROWSER"):
        await asyncio.Event().wait()
        return
    try:
        import webview

        webview.create_window("BiliDown", url, width=1180, height=800, min_size=(960, 640))
        webview.start()
    except ImportError:
        webbrowser.open(url)
        await asyncio.Event().wait()


def main() -> None:
    from .app import AppController

    async def run() -> None:
        controller = AppController()
        port = await controller.start_server()
        url = f"http://127.0.0.1:{port}"
        print(f"BiliDown serving at {url}")
        try:
            await open_desktop(url)
        finally:
            await controller.stop()

    asyncio.run(run())


if __name__ == "__main__":
    main()
