from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path
from typing import Optional

import aiohttp

from . import __version__
from .bili.auth import fetch_nav, qr_generate, qr_login
from .bili.client import BiliClient
from .bili.errors import BiliError, DownloadPaused
from .bili.playurl import (
    DashResult,
    fetch_playurl,
    parse_target_qn,
    quality_name,
)
from .bili.video import (
    ParsedLink,
    VideoInfo,
    fetch_video,
    fetch_video_by_aid,
    parse_url,
    resolve_redirect,
)
from .config import Settings, default_data_dir, default_save_dir, expand_path
from .engine.downloader import ChunkedDownload
from .engine.merger import extract_audio, find_ffmpeg, merge_av, remux_single
from .naming import sanitize, unique_path


def make_client(settings: Settings, data_dir: Path) -> BiliClient:
    return BiliClient(data_dir, throttle_ms=settings.api_throttle_ms, proxy=settings.proxy)


class ProgressPrinter:
    def __init__(self, label: str) -> None:
        self.label = label
        self.bytes = 0
        self.last = 0.0

    def __call__(self, delta: int) -> None:
        self.bytes += delta
        now = time.monotonic()
        if now - self.last > 0.5:
            self.last = now
            sys.stdout.write(f"\r{self.label}: {self.bytes / 1048576:.1f} MiB")
            sys.stdout.flush()

    def finish(self) -> None:
        sys.stdout.write(f"\r{self.label}: {self.bytes / 1048576:.1f} MiB done\n")


async def resolve_link(
    client: BiliClient, url: str, proxy: str = ""
) -> ParsedLink:
    link = parse_url(url)
    if link.kind == "short":
        real = await resolve_redirect(url, proxy)
        link = parse_url(str(real))
    return link


async def cmd_download(args: argparse.Namespace) -> int:
    data_dir = default_data_dir()
    settings = Settings.load(data_dir)
    if args.out:
        settings.save_dir = args.out
    save_dir = expand_path(settings.save_dir or default_save_dir())
    client = make_client(settings, data_dir)
    exit_code = 0
    try:
        link = await resolve_link(client, args.url, settings.proxy)
        if link.kind != "video":
            print(f"unsupported link for CLI download: {link.describe()}")
            return 2
        if link.bvid:
            info = await fetch_video(client, link.bvid)
        else:
            info = await fetch_video_by_aid(client, link.aid)
        page_no = args.page or link.page or 1
        page = info.page_by_number(page_no)
        print(f"video: {info.title}  (P{page.page} {page.part}, up: {info.up_name})")
        target_qn = parse_target_qn(args.qn or settings.preferred_quality)
        dash = await fetch_playurl(
            client,
            info.bvid,
            page.cid,
            target_qn=target_qn,
            codec=args.codec or settings.video_codec,
            audio_preference=settings.audio_track,
        )
        print(
            f"quality: {dash.quality_label}"
            + (f" (requested {quality_name(target_qn)})" if dash.quality != target_qn else "")
            + ("  audio-only" if args.audio_only else "")
        )
        save_dir.mkdir(parents=True, exist_ok=True)
        base = sanitize(info.title if len(info.pages) == 1 else f"{info.title}_P{page.page}_{page.part}")
        session = await client.session()
        headers = await client.cdn_headers()
        temp_dir = save_dir
        video_part = temp_dir / f"{base}.video.part"
        audio_part = temp_dir / f"{base}.audio.part"

        async def dl(url, dest: Path, part: Path, label: str) -> None:
            printer = ProgressPrinter(label)
            task = ChunkedDownload(
                url,
                dest,
                part,
                headers,
                connections=settings.connections_per_file,
                retries=settings.retries,
                proxy=settings.proxy or None,
            )
            await task.run(session, on_progress=printer)
            printer.finish()

        if args.audio_only:
            assert dash.audio is not None
            ext = settings.audio_format if settings.audio_format in ("m4a", "mp3") else "m4a"
            raw_audio = temp_dir / f"{base}.audio.m4a"
            await dl(dash.audio.urls, raw_audio, audio_part, "audio")
            if ext == "mp3":
                out = unique_path(save_dir / f"{base}.mp3")
                await extract_audio(raw_audio, out, mp3=True)
                raw_audio.unlink(missing_ok=True)
            else:
                out = unique_path(save_dir / f"{base}.m4a")
                raw_audio.replace(out)
        elif dash.is_single_file:
            raw_video = temp_dir / f"{base}.single.part"
            await dl(dash.video.urls, raw_video, video_part, "video")
            out = unique_path(save_dir / f"{base}.mp4")
            await remux_single(raw_video, out)
            raw_video.unlink(missing_ok=True)
        else:
            await asyncio.gather(
                dl(dash.video.urls, temp_dir / f"{base}.video.m4s", video_part, "video"),
                dl(
                    dash.audio.urls if dash.audio else "",
                    temp_dir / f"{base}.audio.m4s",
                    audio_part,
                    "audio",
                )
                if dash.audio
                else asyncio.sleep(0),
            )
            out = unique_path(save_dir / f"{base}.mp4")
            if dash.audio:
                await merge_av(
                    temp_dir / f"{base}.video.m4s",
                    temp_dir / f"{base}.audio.m4s",
                    out,
                )
                (temp_dir / f"{base}.video.m4s").unlink(missing_ok=True)
                (temp_dir / f"{base}.audio.m4s").unlink(missing_ok=True)
            else:
                await remux_single(temp_dir / f"{base}.video.m4s", out)
                (temp_dir / f"{base}.video.m4s").unlink(missing_ok=True)
        print(f"saved: {out}")
    except DownloadPaused:
        print("paused")
        exit_code = 3
    except BiliError as exc:
        print(f"error: {exc}")
        exit_code = 1
    finally:
        await client.close()
    return exit_code


async def cmd_login(args: argparse.Namespace) -> int:
    data_dir = default_data_dir()
    settings = Settings.load(data_dir)
    client = make_client(settings, data_dir)
    try:
        qr = await qr_generate(client)
        print("scan this QR code with the Bilibili mobile app:")
        import segno

        segno.make(qr.url).print(out=sys.stderr, border=1, scale=4)
        print(f"(or open: {qr.url})")
        result = await qr_login(
            client,
            qr,
            on_status=lambda s: print(f"\rstatus: {s}", end="", flush=True)
            if s == "scanned"
            else None,
        )
        print(f"\nlogged in: {result.uname} (uid {result.mid})")
        return 0
    except BiliError as exc:
        print(f"login failed: {exc}")
        return 1
    finally:
        await client.close()


async def cmd_status(args: argparse.Namespace) -> int:
    data_dir = default_data_dir()
    settings = Settings.load(data_dir)
    client = make_client(settings, data_dir)
    try:
        await fetch_nav(client)
        if client.nav and client.nav.is_login:
            vip = "premium" if client.nav.vip_status else "normal"
            print(f"logged in: {client.nav.uname} (uid {client.nav.mid}, {vip})")
        else:
            print("guest mode (not logged in)")
        ff = find_ffmpeg(settings.ffmpeg_path)
        print(f"ffmpeg: {ff or 'NOT FOUND'}")
        return 0
    except BiliError as exc:
        print(f"error: {exc}")
        return 1
    finally:
        await client.close()


async def cmd_logout(args: argparse.Namespace) -> int:
    data_dir = default_data_dir()
    client = BiliClient(data_dir)
    client.clear_cookies()
    print("logged out")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bilidown", description="Bilibili downloader")
    parser.add_argument("--version", action="version", version=f"bilidown {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_download = sub.add_parser("download", help="download a video by URL")
    p_download.add_argument("url")
    p_download.add_argument("--out", default="", help="output directory")
    p_download.add_argument("--qn", default="", help="target quality, e.g. 1080P / 720P / max")
    p_download.add_argument("--page", type=int, default=0, help="page number for multi-part video")
    p_download.add_argument("--codec", default="", help="avc / hevc / av1")
    p_download.add_argument("--audio-only", action="store_true", help="download audio only")
    p_download.set_defaults(func=cmd_download)

    p_login = sub.add_parser("login", help="login via QR code")
    p_login.set_defaults(func=cmd_login)

    p_status = sub.add_parser("status", help="show login and environment status")
    p_status.set_defaults(func=cmd_status)

    p_logout = sub.add_parser("logout", help="clear saved login")
    p_logout.set_defaults(func=cmd_logout)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    return asyncio.run(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
