from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import aiohttp
from aiohttp import web

from ..bili.auth import qr_generate, qr_poll_once
from ..bili.collection import fetch_season, season_archives
from ..bili.errors import BiliError, RiskControlError
from ..bili.favorites import fav_folders, fav_list
from ..bili.uploads import uploads
from ..bili.video import (
    fetch_video,
    fetch_video_by_aid,
    parse_url,
    resolve_redirect,
)
from ..config import Settings, default_save_dir, expand_path
from ..engine.batch import (
    EnqueueOptions,
    build_bangumi_batch,
    build_collection_batch,
    build_quick_video_batch,
    build_video_batch,
    enqueue_batch,
)
from ..engine.engine import Engine, new_batch_id
from ..i18n import load
from ..engine.dash_runner import DEFAULT_TEMPLATES
from ..naming import dir_of_template, render_template
from ..storage.repository import Repository
from .clipboard_watch import (
    ClipboardWatcher,
    classify_clipboard_text,
    read_clipboard_text,
    write_clipboard_text,
)
from .hub import AuthStatus


@dataclass
class AppContext:
    engine: Engine
    repo: Repository
    settings: Settings
    data_dir: Path
    version: str
    clipboard: ClipboardWatcher


def json_error(message: str, status: int = 400) -> web.Response:
    return web.json_response({"error": message}, status=status)


def resolve_reveal_target(raw: str) -> Optional[Path]:
    """解析 reveal 目标：路径不存在时回退到父目录；父目录也不存在返回 None。"""
    p = expand_path(raw)
    if p.exists():
        return p
    if p.parent.exists():
        return p.parent
    return None


def reveal_in_file_manager(path: Path, select: bool) -> None:
    """在系统文件管理器中打开路径；select=True 时选中该文件（Windows/macOS）。"""
    if sys.platform == "win32":
        # explorer 的 /select 要求开关和路径在同一段命令行里，不能拆成两个参数
        if select and path.is_file():
            subprocess.Popen(f'explorer /select,"{path}"')  # noqa: S603,S607
        else:
            subprocess.Popen(f'explorer "{path}"')  # noqa: S603,S607
        return
    if sys.platform == "darwin":
        # 用绝对路径兜底：从 Finder 启动时 PATH 不一定包含 /usr/bin
        opener = shutil.which("open") or "/usr/bin/open"
        args = [opener, "-R", str(path)] if select else [opener, str(path)]
        subprocess.Popen(args)  # noqa: S603,S607
        return
    target = str(path if path.is_dir() else path.parent)
    dbus = shutil.which("dbus-send")
    if dbus:
        try:
            subprocess.Popen([  # noqa: S603,S607
                dbus, "--print-reply",
                "--dest=org.freedesktop.FileManager1",
                "/org/freedesktop/FileManager1",
                "org.freedesktop.FileManager1.ShowItems",
                f"array:string:{path.as_uri()}",
                "string:",
            ])
            return
        except OSError:
            pass
    subprocess.Popen([shutil.which("xdg-open") or "xdg-open", target])  # noqa: S603,S607


def open_external_url(url: str) -> None:
    """用系统默认浏览器打开外部链接（桌面壳内 window.open 不可靠）。"""
    webbrowser.open(url)


async def read_json(request: web.Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except (json.JSONDecodeError, aiohttp.ContentTypeError):
        raise ValueError("invalid json body") from None
    if not isinstance(data, dict):
        raise ValueError("json body must be an object")
    return data


def routes(ctx: AppContext) -> web.RouteTableDef:
    rt = web.RouteTableDef()

    def locale(request: web.Request) -> str:
        return request.query.get("lang", ctx.settings.language)

    @rt.get("/api/tasks")
    async def list_tasks(request: web.Request) -> web.Response:
        tasks = ctx.repo.list_tasks()
        return web.json_response(
            {"tasks": [ctx.engine.task_snapshot(t) for t in tasks]}
        )

    @rt.post("/api/tasks")
    async def create_task(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        url = str(body.get("url") or "").strip()
        if not url:
            return json_error("url required")
        client = ctx.engine.client
        try:
            if "b23.tv" in url:
                url = str(await resolve_redirect(url, ctx.settings.proxy))
            link = parse_url(url)
            if link.kind == "unknown":
                return json_error("无法识别的链接")
            if link.kind != "video":
                return json_error("该类型链接暂不支持，请使用视频链接")
            if not link.bvid and link.aid:
                from ..bili.video import fetch_video_by_aid

                info = await fetch_video_by_aid(client, link.aid)
                link.bvid = info.bvid
            opts = EnqueueOptions(
                save_dir=str(expand_path(body.get("save_dir") or ctx.settings.save_dir or default_save_dir())),
                quality=str(body.get("quality") or ctx.settings.preferred_quality),
                codec=str(body.get("codec") or ctx.settings.video_codec),
                audio_only=bool(body.get("audio_only", False)),
                audio_format=str(body.get("audio_format") or ctx.settings.audio_format),
                cover=bool(body.get("cover", ctx.settings.cover)),
                danmaku=bool(body.get("danmaku", ctx.settings.danmaku)),
                subtitle=bool(body.get("subtitle", ctx.settings.subtitle)),
                page_numbers=body.get("page_numbers") or None,
            )
            task, targets = await build_video_batch(client, ctx.settings, link.bvid, opts)
            if link.page:
                targets = [t for t in targets if t.page_no == link.page] or targets
            result = enqueue_batch(ctx.repo, task, targets)
            ctx.engine.wake()
            ctx.engine.emit("task", {"task_id": result.task_id, "action": "added"})
            snapshot = ctx.engine.task_snapshot(result.task)
            return web.json_response(
                {
                    "merged": result.merged,
                    "added": result.added,
                    "duplicate": result.duplicate,
                    "task": snapshot,
                }
            )
        except RiskControlError as exc:
            return json_error(f"触发风控：{exc}", status=503)
        except BiliError as exc:
            return json_error(str(exc))

    @rt.delete("/api/tasks/{task_id}")
    async def delete_task(request: web.Request) -> web.Response:
        task_id = request.match_info["task_id"]
        if not ctx.repo.get_task(task_id):
            return json_error("task not found", status=404)
        with_files = request.query.get("with_files") == "1"
        ctx.engine.delete_task(task_id, with_files=with_files)
        return web.json_response({"ok": True})

    @rt.post("/api/tasks/{task_id}/pause")
    async def pause_task(request: web.Request) -> web.Response:
        ctx.engine.pause_task(request.match_info["task_id"])
        return web.json_response({"ok": True})

    @rt.post("/api/tasks/{task_id}/resume")
    async def resume_task(request: web.Request) -> web.Response:
        ctx.engine.resume_task(request.match_info["task_id"])
        return web.json_response({"ok": True})

    @rt.post("/api/tasks/{task_id}/retry")
    async def retry_task(request: web.Request) -> web.Response:
        ctx.engine.retry_task(request.match_info["task_id"])
        return web.json_response({"ok": True})

    @rt.patch("/api/tasks/{task_id}")
    async def edit_task(request: web.Request) -> web.Response:
        task_id = request.match_info["task_id"]
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        if not isinstance(body, dict):
            return json_error("body must be an object")
        task = ctx.engine.edit_task(task_id, body)
        if task is None:
            return json_error("task not found", status=404)
        snapshot = ctx.engine.task_snapshot(task)
        return web.json_response({"ok": True, "task": snapshot})

    @rt.get("/api/tasks/{task_id}/targets")
    async def list_targets(request: web.Request) -> web.Response:
        task_id = request.match_info["task_id"]
        if not ctx.repo.get_task(task_id):
            return json_error("task not found", status=404)
        rows = ctx.repo.list_targets(task_id)
        return web.json_response({"targets": [ctx.engine.row_snapshot(r) for r in rows]})

    @rt.post("/api/targets/{row_id}/retry")
    async def retry_row(request: web.Request) -> web.Response:
        row_id = int(request.match_info["row_id"])
        ok = ctx.engine.retry_row(row_id)
        return web.json_response({"ok": ok})

    @rt.get("/api/auth/status")
    async def auth_status(request: web.Request) -> web.Response:
        status = AuthStatus(ctx.engine.client)
        return web.json_response(status.snapshot(locale(request)))

    @rt.post("/api/auth/refresh")
    async def auth_refresh(request: web.Request) -> web.Response:
        try:
            await ctx.engine.client.fetch_nav()
        except BiliError as exc:
            return json_error(str(exc))
        status = AuthStatus(ctx.engine.client)
        return web.json_response(status.snapshot(locale(request)))

    @rt.post("/api/auth/qr/start")
    async def qr_start(request: web.Request) -> web.Response:
        try:
            qr = await qr_generate(ctx.engine.client)
        except BiliError as exc:
            return json_error(str(exc))
        return web.json_response({"url": qr.url, "qrcode_key": qr.qrcode_key})

    @rt.post("/api/auth/qr/image")
    async def qr_image(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        url = str(body.get("url") or "")
        if not url:
            return json_error("url required")
        import io

        import segno

        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="png", scale=6, border=2)
        buf.seek(0)
        return web.Response(
            body=buf.read(), content_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    @rt.get("/api/auth/qr/poll")
    async def qr_poll(request: web.Request) -> web.Response:
        key = request.query.get("qrcode_key", "")
        if not key:
            return json_error("qrcode_key required")
        try:
            body = await qr_poll_once(ctx.engine.client, key)
        except BiliError as exc:
            return json_error(str(exc))
        code = int(body.get("code") or 0)
        status_map = {0: "success", 86090: "scanned", 86101: "waiting", 86038: "expired"}
        resp: dict[str, Any] = {"code": code, "status": status_map.get(code, "unknown")}
        if code == 0:
            ctx.engine.client.save_cookies()
            nav = await ctx.engine.client.fetch_nav()
            resp["uname"] = nav.uname
            resp["mid"] = nav.mid
            ctx.engine.emit("auth", {"logged_in": True, "uname": nav.uname})
        return web.json_response(resp)

    @rt.post("/api/auth/cookie")
    async def import_cookie(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        cookie = str(body.get("cookie") or "").strip()
        if "SESSDATA" not in cookie:
            return json_error("cookie 缺少 SESSDATA")
        ctx.engine.client.import_cookie_string(cookie)
        try:
            nav = await ctx.engine.client.fetch_nav()
        except BiliError as exc:
            return json_error(str(exc))
        if not nav.is_login:
            return json_error("cookie 无效或已过期")
        ctx.engine.emit("auth", {"logged_in": True, "uname": nav.uname})
        return web.json_response({"ok": True, "uname": nav.uname, "mid": nav.mid})

    @rt.post("/api/auth/logout")
    async def logout(request: web.Request) -> web.Response:
        ctx.engine.client.clear_cookies()
        ctx.engine.emit("auth", {"logged_in": False})
        return web.json_response({"ok": True})

    @rt.get("/api/settings")
    async def get_settings(request: web.Request) -> web.Response:
        return web.json_response(ctx.settings.to_dict())

    @rt.patch("/api/settings")
    async def patch_settings(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        known = ctx.settings.known_keys()
        for key, value in body.items():
            if key not in known:
                continue
            current = getattr(ctx.settings, key)
            if isinstance(current, bool):
                setattr(ctx.settings, key, bool(value))
            elif isinstance(current, int):
                try:
                    setattr(ctx.settings, key, int(value))
                except (TypeError, ValueError):
                    pass
            elif isinstance(current, str):
                text = str(value)
                if key == "save_dir" and text.strip():
                    text = str(expand_path(text))
                setattr(ctx.settings, key, text)
        ctx.settings.save(ctx.data_dir)
        ctx.engine.emit("settings", {"updated": sorted(k for k in body if k in known)})
        return web.json_response(ctx.settings.to_dict())

    @rt.post("/api/naming/preview")
    async def naming_preview(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        template = str(body.get("template") or "")
        variables = body.get("vars")
        if isinstance(variables, dict):
            kind = str(body.get("kind") or "video")
            if not template:
                template = {
                    "video": ctx.settings.naming_video,
                    "collection": ctx.settings.naming_collection,
                    "bangumi": ctx.settings.naming_bangumi,
                }.get(kind) or DEFAULT_TEMPLATES.get(kind, "")
            save_dir = Path(str(body.get("save_dir") or ""))
            directory = dir_of_template(save_dir, template, variables)
            return web.json_response(
                {
                    "preview": render_template(template, variables),
                    "dir": str(directory),
                }
            )
        sample = {
            "up": "某UP主",
            "title": "视频标题示例",
            "part": "分P名称示例",
            "page": 2,
            "bvid": "BV1xx411c7mD",
            "collection": "合集名称示例",
            "season": "番剧名称示例",
            "ep_index": 3,
            "ep_title": "第3集标题示例",
            "date": "20261129",
        }
        return web.json_response({"preview": render_template(template, sample)})

    @rt.get("/api/i18n")
    async def get_i18n(request: web.Request) -> web.Response:
        return web.json_response(
            {"lang": locale(request), "strings": load(locale(request))}
        )

    @rt.get("/api/clipboard")
    async def read_clipboard(request: web.Request) -> web.Response:
        url, kind = classify_clipboard_text(read_clipboard_text())
        return web.json_response({"url": url, "kind": kind})

    @rt.get("/api/clipboard/monitor")
    async def clipboard_monitor_status(request: web.Request) -> web.Response:
        return web.json_response(
            {"enabled": ctx.clipboard.running, "available": ctx.clipboard.available}
        )

    @rt.post("/api/clipboard/monitor")
    async def clipboard_monitor_toggle(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        enabled = bool(body.get("enabled"))
        if not ctx.clipboard.available:
            return json_error("clipboard monitor unavailable on this platform", status=503)
        ctx.settings.clipboard_monitor = enabled
        ctx.settings.save(ctx.data_dir)
        if enabled:
            # 立即读一次剪切板：已在监听开启前复制的链接也会被捕捉
            await ctx.clipboard.start()
        else:
            await ctx.clipboard.stop()
        return web.json_response({"enabled": ctx.clipboard.running})

    @rt.get("/api/system")
    async def system_info(request: web.Request) -> web.Response:
        from ..engine.merger import find_ffmpeg

        return web.json_response(
            {
                "version": ctx.version,
                "ffmpeg": find_ffmpeg(ctx.settings.ffmpeg_path) or "",
                "data_dir": str(ctx.data_dir),
            }
        )

    @rt.post("/api/pause-all")
    async def pause_all(request: web.Request) -> web.Response:
        ctx.engine.pause_all()
        return web.json_response({"ok": True})

    @rt.post("/api/resume-all")
    async def resume_all(request: web.Request) -> web.Response:
        ctx.engine.resume_all()
        return web.json_response({"ok": True})

    @rt.delete("/api/tasks")
    async def bulk_delete_tasks(request: web.Request) -> web.Response:
        scope = request.query.get("scope", "all")
        if scope not in ("all", "done", "failed"):
            return json_error("invalid scope", status=400)
        removed = ctx.engine.delete_tasks(None if scope == "all" else scope)
        return web.json_response({"ok": True, "removed": removed})

    @rt.get("/api/reveal")
    async def reveal_path(request: web.Request) -> web.Response:
        raw = request.query.get("path", "").strip()
        select = request.query.get("select") == "1"
        if not raw:
            return json_error("path required", status=400)
        target = resolve_reveal_target(raw)
        if target is None:
            return json_error("path not found", status=404)
        reveal_in_file_manager(target, select)
        return web.json_response({"ok": True})

    @rt.post("/api/open-url")
    async def open_url(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        url = str(body.get("url") or "").strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            return json_error("invalid url")
        await asyncio.to_thread(open_external_url, url)
        return web.json_response({"ok": True})

    @rt.post("/api/clipboard/copy")
    async def copy_to_clipboard(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        text = str(body.get("text") or "")
        if not await asyncio.to_thread(write_clipboard_text, text):
            return json_error("clipboard unavailable", status=503)
        return web.json_response({"ok": True})

    @rt.get("/api/disk")
    async def disk_usage_api(request: web.Request) -> web.Response:
        raw = request.query.get("path", "").strip() or ctx.settings.save_dir
        probe = expand_path(raw)
        while not probe.exists():
            parent = probe.parent
            if parent == probe:
                break
            probe = parent
        try:
            usage = shutil.disk_usage(str(probe))
        except (OSError, ValueError) as exc:
            return json_error(str(exc))
        return web.json_response(
            {"path": str(probe), "total": usage.total, "used": usage.used, "free": usage.free}
        )

    @rt.post("/api/test-connection")
    async def test_connection(request: web.Request) -> web.Response:
        import time as time_mod

        started = time_mod.monotonic()
        try:
            nav = await ctx.engine.client.fetch_nav()
        except RiskControlError as exc:
            return web.json_response({"ok": False, "reason": str(exc)})
        except (BiliError, aiohttp.ClientError, TimeoutError) as exc:
            return web.json_response({"ok": False, "reason": str(exc)})
        latency = int((time_mod.monotonic() - started) * 1000)
        return web.json_response({"ok": True, "latency_ms": latency, "logged_in": ctx.engine.client.is_logged_in()})

    def options_from(body: dict[str, Any]) -> EnqueueOptions:
        return EnqueueOptions(
            save_dir=str(expand_path(body.get("save_dir") or ctx.settings.save_dir or default_save_dir())),
            quality=str(body.get("quality") or ctx.settings.preferred_quality),
            codec=str(body.get("codec") or ctx.settings.video_codec),
            audio_only=bool(body.get("audio_only", False)),
            audio_format=str(body.get("audio_format") or ctx.settings.audio_format),
            cover=bool(body.get("cover", ctx.settings.cover)),
            danmaku=bool(body.get("danmaku", ctx.settings.danmaku)),
            subtitle=bool(body.get("subtitle", ctx.settings.subtitle)),
            naming_template=str(body.get("naming_template") or ""),
            page_numbers=body.get("page_numbers") or None,
            ep_ids=body.get("ep_ids") or None,
            bvids=body.get("bvids") or None,
            skip_existing=bool(body.get("skip_existing", False)),
        )

    async def resolve_link(url: str) -> tuple[Any, str]:
        if "b23.tv" in url:
            url = str(await resolve_redirect(url, ctx.settings.proxy))
        return parse_url(url), url

    @rt.post("/api/preview")
    async def preview_link(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        url = str(body.get("url") or "").strip()
        if not url:
            return json_error("url required")
        client = ctx.engine.client
        try:
            link, resolved = await resolve_link(url)
            if link.kind == "unknown":
                return json_error("无法识别的链接")
            if link.kind == "video":
                if not link.bvid and link.aid:
                    info = await fetch_video_by_aid(client, link.aid)
                    link.bvid = info.bvid
                info = await fetch_video(client, link.bvid)
                return web.json_response(
                    {
                        "kind": "video",
                        "url": resolved,
                        "bvid": info.bvid,
                        "title": info.title,
                        "cover": info.pic,
                        "up_name": info.up_name,
                        "up_mid": info.up_mid,
                        "duration": info.duration,
                        "multi": len(info.pages) > 1,
                        "default_page": link.page or 0,
                        "items": [
                            {
                                "key": p.page,
                                "label": p.part or info.title,
                                "duration": p.duration,
                            }
                            for p in info.pages
                        ],
                    }
                )
            if link.kind == "bangumi":
                season = await fetch_season(
                    client, season_id=link.season_id, ep_id=link.episode_id
                )
                if not season.episodes:
                    return json_error("该番剧没有可下载的剧集")
                return web.json_response(
                    {
                        "kind": "bangumi",
                        "url": resolved,
                        "season_id": season.season_id,
                        "title": season.title,
                        "cover": season.cover,
                        "up_name": season.up_name,
                        "multi": len(season.episodes) > 1,
                        "default_ep": link.episode_id or 0,
                        "items": [
                            {
                                "key": ep.ep_id,
                                "label": f"{ep.index}. {ep.long_title or ep.title}",
                                "duration": ep.duration,
                            }
                            for ep in season.episodes
                        ],
                    }
                )
            if link.kind == "collection":
                if not link.season_id or not link.mid:
                    return json_error("合集链接缺少 season_id 或 mid")
                items = []
                page_num = 1
                while True:
                    chunk, total = await season_archives(
                        client, link.season_id, link.mid, page_num=page_num, page_size=30
                    )
                    items.extend(chunk)
                    if not chunk or (total and len(items) >= total) or page_num >= 50:
                        break
                    page_num += 1
                if not items:
                    return json_error("合集为空")
                first = await fetch_video(client, items[0].bvid)
                return web.json_response(
                    {
                        "kind": "collection",
                        "url": resolved,
                        "season_id": link.season_id,
                        "mid": link.mid,
                        "title": first.ugc_season_title or f"合集{link.season_id}",
                        "cover": first.pic,
                        "up_name": first.up_name,
                        "multi": True,
                        "items": [
                            {"key": it.bvid, "label": it.title, "duration": it.duration}
                            for it in items
                        ],
                    }
                )
            if link.kind in ("favlist", "space"):
                return web.json_response(
                    {
                        "kind": link.kind,
                        "mid": link.mid,
                        "media_id": link.media_id,
                        "url": resolved,
                    }
                )
            return json_error("暂不支持的链接类型")
        except RiskControlError as exc:
            return json_error(f"触发风控：{exc}", status=503)
        except BiliError as exc:
            return json_error(str(exc))

    @rt.post("/api/enqueue")
    async def enqueue_link(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        url = str(body.get("url") or "").strip()
        if not url:
            return json_error("url required")
        selected = body.get("selected") or []
        if not isinstance(selected, list):
            return json_error("selected must be a list")
        opt_body = body.get("options")
        if not isinstance(opt_body, dict):
            opt_body = {}
        client = ctx.engine.client
        try:
            link, resolved = await resolve_link(url)
            if link.kind == "unknown":
                return json_error("无法识别的链接")
            opts = options_from(opt_body)
            opts.batch_id = new_batch_id()
            if link.kind == "video":
                if not link.bvid and link.aid:
                    info = await fetch_video_by_aid(client, link.aid)
                    link.bvid = info.bvid
                if link.page:
                    opts.page_numbers = [link.page]
                elif selected:
                    opts.page_numbers = [int(k) for k in selected]
                task, targets = await build_video_batch(
                    client, ctx.settings, link.bvid, opts
                )
            elif link.kind == "bangumi":
                if selected:
                    opts.ep_ids = [int(k) for k in selected]
                task, targets = await build_bangumi_batch(
                    client,
                    ctx.settings,
                    season_id=link.season_id,
                    ep_id=link.episode_id,
                    opts=opts,
                )
            elif link.kind == "collection":
                if not link.season_id or not link.mid:
                    return json_error("合集链接缺少 season_id 或 mid")
                if selected:
                    opts.bvids = [str(k) for k in selected]
                task, targets = await build_collection_batch(
                    client, ctx.settings, link.season_id, link.mid, opts
                )
            else:
                return json_error("该类型链接请通过来源面板下载")
            result = enqueue_batch(
                ctx.repo,
                task,
                targets,
                settings=ctx.settings,
                skip_existing=opts.skip_existing,
            )
            if not result.task_id:
                return web.json_response(
                    {"merged": False, "added": 0, "duplicate": 0, "skipped": result.skipped, "task": None}
                )
            ctx.engine.wake()
            ctx.engine.emit("task", {"task_id": result.task_id, "action": "added"})
            snapshot = ctx.engine.task_snapshot(result.task)
            return web.json_response(
                {
                    "merged": result.merged,
                    "added": result.added,
                    "duplicate": result.duplicate,
                    "skipped": result.skipped,
                    "task": snapshot,
                }
            )
        except RiskControlError as exc:
            return json_error(f"触发风控：{exc}", status=503)
        except BiliError as exc:
            return json_error(str(exc))

    @rt.post("/api/enqueue-videos")
    async def enqueue_videos(request: web.Request) -> web.Response:
        try:
            body = await read_json(request)
        except ValueError as exc:
            return json_error(str(exc))
        bvids = body.get("bvids")
        if not isinstance(bvids, list) or not bvids:
            return json_error("bvids required")
        opt_body = body.get("options")
        if not isinstance(opt_body, dict):
            opt_body = {}
        client = ctx.engine.client
        try:
            opts = options_from(opt_body)
            opts.batch_id = new_batch_id()
            results: list[dict[str, Any]] = []
            for raw in bvids[:200]:
                bvid = str(raw).strip()
                if not bvid:
                    continue
                task, targets = await build_quick_video_batch(
                    client, ctx.settings, bvid, opts
                )
                r = enqueue_batch(
                    ctx.repo,
                    task,
                    targets,
                    settings=ctx.settings,
                    skip_existing=opts.skip_existing,
                )
                results.append(
                    {"task_id": r.task_id, "merged": r.merged, "added": r.added, "skipped": r.skipped}
                )
            ctx.engine.wake()
            ctx.engine.emit("tasks", {"action": "added", "count": len(results)})
            return web.json_response({"count": len(results), "results": results})
        except RiskControlError as exc:
            return json_error(f"触发风控：{exc}", status=503)
        except BiliError as exc:
            return json_error(str(exc))

    @rt.get("/api/fav/folders")
    async def fav_folders_route(request: web.Request) -> web.Response:
        try:
            folders = await fav_folders(ctx.engine.client)
        except BiliError as exc:
            return json_error(str(exc))
        except RiskControlError as exc:
            return json_error(f"触发风控：{exc}", status=503)
        return web.json_response(
            {
                "folders": [
                    {"id": f.id, "title": f.title, "media_count": f.media_count}
                    for f in folders
                ]
            }
        )

    @rt.get("/api/fav/list")
    async def fav_list_route(request: web.Request) -> web.Response:
        try:
            media_id = int(request.query.get("media_id") or 0)
        except ValueError:
            return json_error("invalid media_id")
        if not media_id:
            return json_error("media_id required")
        pn = max(1, int(request.query.get("pn") or 1))
        try:
            items, total = await fav_list(ctx.engine.client, media_id, pn=pn, ps=20)
        except BiliError as exc:
            return json_error(str(exc))
        except RiskControlError as exc:
            return json_error(f"触发风控：{exc}", status=503)
        return web.json_response(
            {
                "total": total,
                "pn": pn,
                "items": [
                    {
                        "bvid": it.bvid,
                        "title": it.title,
                        "upper_name": it.upper_name,
                        "duration": it.duration,
                        "kind": it.kind,
                    }
                    for it in items
                ],
            }
        )

    @rt.get("/api/uploads")
    async def uploads_route(request: web.Request) -> web.Response:
        try:
            mid = int(request.query.get("mid") or 0)
        except ValueError:
            return json_error("invalid mid")
        if not mid:
            return json_error("mid required")
        pn = max(1, int(request.query.get("pn") or 1))
        try:
            items, total = await uploads(ctx.engine.client, mid, pn=pn, ps=30)
        except BiliError as exc:
            return json_error(str(exc))
        except RiskControlError as exc:
            return json_error(f"触发风控：{exc}", status=503)
        return web.json_response(
            {
                "total": total,
                "pn": pn,
                "items": [
                    {
                        "bvid": it.bvid,
                        "title": it.title,
                        "created": it.created,
                        "length": it.length,
                        "play": it.play,
                    }
                    for it in items
                ],
            }
        )

    return rt
