from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

from aiohttp import web

from . import __version__
from .config import Settings, default_data_dir
from .engine.engine import Engine
from .storage.repository import Repository
from .web.api import AppContext
from .web.clipboard_watch import ClipboardWatcher
from .web.hub import EventHub
from .web.server import build_app


class AppController:
    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = data_dir or default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings = Settings.load(self.data_dir)
        self.repo = Repository(self.data_dir / "bilidown.sqlite3")
        self.hub = EventHub()
        self.engine = Engine(
            self.repo,
            self.settings,
            self.data_dir,
            event_cb=lambda kind, data: self.hub.publish(kind, data),
        )
        self.clipboard = ClipboardWatcher(
            on_link=lambda url: self.hub.publish("clipboard", {"url": url})
        )
        self.ctx = AppContext(
            engine=self.engine,
            repo=self.repo,
            settings=self.settings,
            data_dir=self.data_dir,
            version=__version__,
            clipboard=self.clipboard,
        )
        self.app = build_app(self.ctx, self.hub)
        self.runner: Optional[web.AppRunner] = None
        self._startup: Optional[asyncio.Task] = None

    async def start_background(self) -> None:
        self._startup = asyncio.create_task(self._start_all())

    async def _start_all(self) -> None:
        await self.hub.start()
        await self.engine.start()
        if self.settings.clipboard_monitor:
            await self.clipboard.start()

    async def start_server(self, host: str = "127.0.0.1", port: int = 8999) -> int:
        await self.start_background()
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, host, port)
        try:
            await site.start()
        except OSError:
            await self.runner.cleanup()
            self.runner = web.AppRunner(self.app)
            await self.runner.setup()
            site = web.TCPSite(self.runner, host, 0)
            await site.start()
        actual = self.runner.addresses[0][1] if self.runner.addresses else port
        return int(actual)

    async def stop(self) -> None:
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
        await self.clipboard.stop()
        await self.engine.stop()
        await self.hub.stop()
        self.repo.close()

    @property
    def port(self) -> int:
        if self.runner and self.runner.addresses:
            return int(self.runner.addresses[0][1])
        return 0
