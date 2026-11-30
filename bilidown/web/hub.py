from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

import aiohttp

from ..bili.client import BiliClient
from ..i18n import t


class EventHub:
    def __init__(self) -> None:
        self.clients: set[aiohttp.web.WebSocketResponse] = set()
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        self.task: Optional[asyncio.Task] = None

    def publish(self, kind: str, data: dict[str, Any]) -> None:
        message = dict(data)
        message["type"] = kind
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            pass

    async def start(self) -> None:
        if self.task is None:
            self.task = asyncio.create_task(self._pump())

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None

    async def _pump(self) -> None:
        while True:
            message = await self.queue.get()
            dead = []
            data = json.dumps(message, ensure_ascii=False)
            for ws in self.clients:
                try:
                    await ws.send_str(data)
                except (ConnectionResetError, RuntimeError, aiohttp.ClientError):
                    dead.append(ws)
            for ws in dead:
                self.clients.discard(ws)

    async def handle_ws(self, request: aiohttp.web.Request) -> aiohttp.web.WebSocketResponse:
        ws = aiohttp.web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self.clients.add(ws)
        try:
            async for _msg in ws:
                pass
        finally:
            self.clients.discard(ws)
        return ws


class AuthStatus:
    def __init__(self, client: BiliClient) -> None:
        self.client = client

    def snapshot(self, locale: str) -> dict[str, Any]:
        client = self.client
        nav = client.nav
        logged = client.is_logged_in()
        if nav and nav.is_login:
            uname = nav.uname
            mid = nav.mid
            vip = bool(nav.vip_status)
        elif logged:
            uname = str(client.profile.get("uname") or "")
            mid = int(client.profile.get("mid") or 0)
            vip = bool(client.profile.get("vip"))
        else:
            uname = ""
            mid = 0
            vip = False
        return {
            "logged_in": logged,
            "uname": uname,
            "mid": mid,
            "vip": vip,
            "guest_tip": t(locale, "login.guest_tip") if not logged else "",
        }
