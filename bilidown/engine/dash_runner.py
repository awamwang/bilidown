from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import aiohttp

from ..bili.client import BiliClient
from ..bili.errors import BiliError, DownloadPaused
from ..bili.playurl import (
    DashResult,
    fetch_bangumi_playurl,
    fetch_playurl,
    parse_target_qn,
)
from ..bili.video import VideoInfo, fetch_video
from ..config import Settings, expand_path
from ..engine.attachments import attach_extras
from ..engine.downloader import ChunkedDownload
from ..engine.merger import extract_audio, merge_av, remux_single
from ..naming import build_path, unique_path
from ..storage.models import DownloadTarget, Task

DEFAULT_TEMPLATES = {
    "video": "{up}/{title}/P{page:02d}_{part}.mp4",
    "collection": "{up}/{collection}/{title}/P{page:02d}_{part}.mp4",
    "bangumi": "{season}/{ep_index:02d}_{ep_title}.mp4",
}

ProgressFn = Callable[[int], None]
PhaseFn = Callable[[str], None]


@dataclass
class RowResult:
    file_path: str
    file_size: int
    total_size: int = 0
    quality: int = 0
    quality_label: str = ""


def template_for(task: Task, settings: Settings) -> str:
    tpl = task.naming_template or DEFAULT_TEMPLATES.get(task.kind, "")
    if task.kind == "video":
        tpl = tpl or settings.naming_video
    elif task.kind == "collection":
        tpl = tpl or settings.naming_collection
    elif task.kind == "bangumi":
        tpl = tpl or settings.naming_bangumi
    return tpl or DEFAULT_TEMPLATES["video"]


def row_variables(task: Task, row: DownloadTarget, info: Optional[VideoInfo]) -> dict[str, object]:
    title = row.title or (info.title if info else "") or row.bvid or ""
    part = row.part or title
    variables: dict[str, object] = {
        "up": task.up_name or (info.up_name if info else ""),
        "title": title,
        "part": part,
        "page": row.page_no,
        "bvid": row.bvid,
        "ep": row.ep_id,
        "ep_index": row.ep_index or row.page_no,
        "ep_title": row.part or row.title or title,
        "collection": task.collection_name,
        "season": task.season_title or task.collection_name or title,
        "date": time.strftime("%Y%m%d"),
    }
    return variables


def final_path(task: Task, row: DownloadTarget, settings: Settings, info: Optional[VideoInfo]) -> Path:
    tpl = template_for(task, settings)
    if task.kind == "video" and row.page_no <= 1 and len(row.part or "") == 0:
        tpl = tpl.replace("/P{page:02d}_{part}", "")
    if task.audio_only:
        ext = task.audio_format if task.audio_format in ("m4a", "mp3") else "m4a"
    else:
        ext = "mp4"
    return build_path(Path(task.save_dir), tpl, row_variables(task, row, info), ext)


def _part_paths(save_dir: Path, row: DownloadTarget, stem: str):
    video_part = save_dir / f".{stem}.{row.id}.video.part"
    audio_part = save_dir / f".{stem}.{row.id}.audio.part"
    return video_part, audio_part


async def execute_row(
    client: BiliClient,
    settings: Settings,
    task: Task,
    row: DownloadTarget,
    stop: asyncio.Event,
    on_progress: Optional[ProgressFn] = None,
    video_info: Optional[VideoInfo] = None,
    on_phase: Optional[PhaseFn] = None,
) -> RowResult:
    def phase(name: str) -> None:
        if on_phase is not None:
            on_phase(name)
    target_qn = parse_target_qn(task.quality)
    codec = task.codec or settings.video_codec
    info: Optional[VideoInfo] = video_info
    if row.ep_id:
        if not row.cid:
            raise BiliError(-1, f"missing cid for ep{row.ep_id}")
        dash = await fetch_bangumi_playurl(
            client,
            row.cid,
            row.ep_id,
            target_qn=target_qn,
            codec=codec,
            audio_preference=settings.audio_track,
        )
    else:
        if info is None:
            info = await fetch_video(client, row.bvid)
        if not row.cid:
            page = info.page_by_number(row.page_no)
            row.cid = page.cid
            row.part = row.part or page.part
            row.duration = row.duration or page.duration
        if not row.cid:
            raise BiliError(-1, f"cannot resolve cid for {row.bvid} p{row.page_no}")
        dash = await fetch_playurl(
            client,
            row.bvid,
            row.cid,
            target_qn=target_qn,
            codec=codec,
            audio_preference=settings.audio_track,
        )
    save_dir = expand_path(task.save_dir)
    save_dir.mkdir(parents=True, exist_ok=True)
    final = final_path(task, row, settings, info)
    stem = final.stem
    session = await client.session()
    headers = await client.cdn_headers()
    video_part, audio_part = _part_paths(save_dir, row, stem)

    def make_dl(urls, dest: Path, part: Path) -> ChunkedDownload:
        return ChunkedDownload(
            urls,
            dest,
            part,
            headers,
            connections=settings.connections_per_file,
            retries=settings.retries,
            proxy=settings.proxy or None,
        )

    async def run_dl(dl: ChunkedDownload) -> None:
        def forward(delta: int) -> None:
            if on_progress:
                on_progress(delta)

        await dl.run(session, stop=stop, on_progress=forward)

    total = 0
    if task.audio_only:
        if dash.audio is None:
            raise BiliError(-1, "no audio stream available")
        raw_audio = save_dir / f".{stem}.{row.id}.audio.m4a"
        await run_dl(make_dl(dash.audio.urls, raw_audio, audio_part))
        phase("merging")
        if final.exists():
            final = unique_path(final)
        if task.audio_format == "mp3":
            await extract_audio(raw_audio, final, mp3=True)
            raw_audio.unlink(missing_ok=True)
        else:
            raw_audio.replace(final)
        total = dash.audio.bandwidth * max(1, dash.duration_s) // 8
    elif dash.is_single_file:
        raw_video = save_dir / f".{stem}.{row.id}.video.mp4"
        await run_dl(make_dl(dash.video.urls, raw_video, video_part))
        phase("merging")
        if final.exists():
            final = unique_path(final)
        await remux_single(raw_video, final)
        raw_video.unlink(missing_ok=True)
    else:
        raw_video = save_dir / f".{stem}.{row.id}.video.m4s"
        raw_audio = save_dir / f".{stem}.{row.id}.audio.m4s"
        video_bytes = [0]
        audio_bytes = [0]

        def v_progress(delta: int) -> None:
            video_bytes[0] += delta
            if on_progress:
                on_progress(delta)

        def a_progress(delta: int) -> None:
            audio_bytes[0] += delta
            if on_progress:
                on_progress(delta)

        video_dl = make_dl(dash.video.urls, raw_video, video_part)
        audio_task: Optional[asyncio.Task] = None
        if dash.audio is not None:
            audio_dl = make_dl(dash.audio.urls, raw_audio, audio_part)
            audio_task = asyncio.create_task(audio_dl.run(session, stop=stop, on_progress=a_progress))
        try:
            await video_dl.run(session, stop=stop, on_progress=v_progress)
            if audio_task is not None:
                await audio_task
        except BaseException:
            if audio_task is not None and not audio_task.done():
                audio_task.cancel()
                try:
                    await audio_task
                except (asyncio.CancelledError, Exception):
                    pass
            raise
        total = video_bytes[0] + audio_bytes[0]
        phase("merging")
        if final.exists():
            final = unique_path(final)
        if dash.audio is not None:
            await merge_av(raw_video, raw_audio, final)
            raw_video.unlink(missing_ok=True)
            raw_audio.unlink(missing_ok=True)
        else:
            await remux_single(raw_video, final)
            raw_video.unlink(missing_ok=True)
    await attach_extras(client, settings, task, row, final)
    return RowResult(
        file_path=str(final),
        file_size=final.stat().st_size,
        total_size=total or final.stat().st_size,
        quality=dash.quality,
        quality_label=dash.quality_label,
    )
