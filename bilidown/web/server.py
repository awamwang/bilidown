from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from aiohttp import web

from .api import AppContext, routes
from .hub import EventHub

STATIC_DIR = Path(__file__).parent / "static"


def build_app(ctx: AppContext, hub: EventHub) -> web.Application:
    app = web.Application(client_max_size=8 * 1024 * 1024)
    app["ctx"] = ctx
    app["hub"] = hub
    app.add_routes(routes(ctx))
    app.router.add_get("/ws", hub.handle_ws)

    async def index(_request: web.Request) -> web.Response:
        return web.FileResponse(STATIC_DIR / "index.html", headers=no_cache_headers())

    def no_cache_headers() -> dict[str, str]:
        return {"Cache-Control": "no-store"}

    async def static_file(request: web.Request) -> web.Response:
        name = request.match_info["name"]
        target = (STATIC_DIR / name).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(target, headers=no_cache_headers())

    app.router.add_get("/", index)
    app.router.add_get("/static/{name}", static_file)

    @web.middleware
    async def error_middleware(request: web.Request, handler):
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except Exception as exc:
            return web.json_response({"error": f"{type(exc).__name__}: {exc}"}, status=500)

    app.middlewares.append(error_middleware)
    return app
