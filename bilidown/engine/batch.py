from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ..bili.client import BiliClient
from ..bili.collection import (
    SeasonInfo,
    SeasonItem,
    fetch_season,
    season_archives,
)
from ..bili.errors import BiliError
from ..bili.video import VideoInfo, fetch_video
from ..config import Settings
from ..engine.engine import new_batch_id, new_task_id
from ..storage.models import (
    ROW_QUEUED,
    DownloadTarget,
    Task,
)
from ..storage.repository import Repository


@dataclass
class EnqueueOptions:
    save_dir: str
    quality: str = "max"
    codec: str = "avc"
    audio_only: bool = False
    audio_format: str = "m4a"
    cover: bool = True
    danmaku: bool = True
    subtitle: bool = True
    naming_template: str = ""
    page_numbers: Optional[list[int]] = None
    ep_ids: Optional[list[int]] = None
    bvids: Optional[list[str]] = None
    batch_id: str = ""
    skip_existing: bool = False


@dataclass
class BatchResult:
    task_id: str
    merged: bool
    added: int
    duplicate: int
    task: Optional[Task] = None
    skipped: int = 0


def targets_from_video(info: VideoInfo, page_numbers: Optional[list[int]]) -> list[DownloadTarget]:
    targets: list[DownloadTarget] = []
    wanted = set(page_numbers) if page_numbers else None
    for page in info.pages:
        if wanted is not None and page.page not in wanted:
            continue
        row = DownloadTarget(
            id=0,
            task_id="",
            content_id=f"{info.bvid}:{page.page}",
            bvid=info.bvid,
            page_no=page.page,
            cid=page.cid,
            title=info.title,
            part=page.part,
            duration=page.duration,
        )
        targets.append(row)
    return targets


def task_from_video(info: VideoInfo, opts: EnqueueOptions, batch_id: str) -> Task:
    return Task(
        id=new_task_id(),
        kind="video",
        root_key=info.bvid,
        title=info.title,
        save_dir=opts.save_dir,
        batch_id=batch_id,
        created_at=time.time(),
        cover=info.pic,
        up_name=info.up_name,
        up_mid=info.up_mid,
        naming_template=opts.naming_template,
        quality=opts.quality,
        codec=opts.codec,
        audio_only=opts.audio_only,
        audio_format=opts.audio_format,
        attach_cover=opts.cover,
        attach_danmaku=opts.danmaku,
        attach_subtitle=opts.subtitle,
    )


def enqueue_batch(
    repo: Repository,
    task: Task,
    targets: list[DownloadTarget],
    settings: Optional[Settings] = None,
    skip_existing: bool = False,
) -> BatchResult:
    batch_id = task.batch_id or new_batch_id()
    task.batch_id = batch_id
    skipped = 0
    existing = repo.find_task_by_root(task.root_key, task.save_dir)
    if skip_existing and settings is not None:
        from ..engine.dash_runner import final_path

        kept = [
            row
            for row in targets
            if not final_path(task, row, settings, None).exists()
        ]
        skipped = len(targets) - len(kept)
        targets = kept
        if not targets and existing is None:
            return BatchResult(
                task_id="",
                merged=False,
                added=0,
                duplicate=0,
                skipped=skipped,
            )
    if existing is not None:
        added = repo.add_targets(existing.id, targets)
        duplicate = len(targets) - added
        return BatchResult(
            task_id=existing.id,
            merged=True,
            added=added,
            duplicate=duplicate,
            task=existing,
            skipped=skipped,
        )
    repo.add_task(task)
    added = repo.add_targets(task.id, targets)
    return BatchResult(
        task_id=task.id,
        merged=False,
        added=added,
        duplicate=len(targets) - added,
        task=task,
        skipped=skipped,
    )


async def build_video_batch(
    client: BiliClient,
    settings: Settings,
    bvid: str,
    opts: EnqueueOptions,
) -> tuple[Task, list[DownloadTarget]]:
    info = await fetch_video(client, bvid)
    task = task_from_video(info, opts, opts.batch_id)
    targets = targets_from_video(info, opts.page_numbers)
    return task, targets


def _apply_opts(task: Task, opts: EnqueueOptions) -> Task:
    task.naming_template = opts.naming_template
    task.quality = opts.quality
    task.codec = opts.codec
    task.audio_only = opts.audio_only
    task.audio_format = opts.audio_format
    task.attach_cover = opts.cover
    task.attach_danmaku = opts.danmaku
    task.attach_subtitle = opts.subtitle
    return task


def task_from_season(season: SeasonInfo, opts: EnqueueOptions, batch_id: str) -> Task:
    task = Task(
        id=new_task_id(),
        kind="bangumi",
        root_key=f"ss{season.season_id}",
        title=season.title,
        save_dir=opts.save_dir,
        batch_id=batch_id,
        created_at=time.time(),
        cover=season.cover,
        up_name=season.up_name,
        up_mid=season.up_mid,
        season_title=season.title,
    )
    return _apply_opts(task, opts)


def targets_from_season(
    season: SeasonInfo, ep_ids: Optional[list[int]] = None
) -> list[DownloadTarget]:
    wanted = set(ep_ids) if ep_ids else None
    targets: list[DownloadTarget] = []
    for ep in season.episodes:
        if wanted is not None and ep.ep_id not in wanted:
            continue
        targets.append(
            DownloadTarget(
                id=0,
                task_id="",
                content_id=f"ep:{ep.ep_id}",
                ep_id=ep.ep_id,
                cid=ep.cid,
                bvid=ep.bvid,
                title=season.title,
                part=ep.long_title or ep.title,
                ep_index=ep.index,
                duration=ep.duration,
            )
        )
    return targets


async def build_bangumi_batch(
    client: BiliClient,
    settings: Settings,
    season_id: int = 0,
    ep_id: int = 0,
    opts: Optional[EnqueueOptions] = None,
) -> tuple[Task, list[DownloadTarget]]:
    if opts is None:
        raise BiliError(-1, "enqueue options required")
    season = await fetch_season(client, season_id=season_id, ep_id=ep_id)
    if not season.episodes:
        raise BiliError(-1, "season has no episodes")
    task = task_from_season(season, opts, opts.batch_id)
    targets = targets_from_season(season, opts.ep_ids)
    return task, targets


async def build_collection_batch(
    client: BiliClient,
    settings: Settings,
    season_id: int,
    mid: int,
    opts: Optional[EnqueueOptions] = None,
) -> tuple[Task, list[DownloadTarget]]:
    if opts is None:
        raise BiliError(-1, "enqueue options required")
    items: list[SeasonItem] = []
    page_num = 1
    while True:
        chunk, total = await season_archives(
            client, season_id, mid, page_num=page_num, page_size=30
        )
        items.extend(chunk)
        if not chunk or (total and len(items) >= total) or page_num >= 50:
            break
        page_num += 1
    if not items:
        raise BiliError(-1, "collection is empty")
    if opts.bvids:
        wanted = set(opts.bvids)
        items = [it for it in items if it.bvid in wanted] or items
    first = await fetch_video(client, items[0].bvid)
    collection_name = first.ugc_season_title or f"合集{season_id}"
    task = Task(
        id=new_task_id(),
        kind="collection",
        root_key=f"col{season_id}",
        title=collection_name,
        save_dir=opts.save_dir,
        batch_id=opts.batch_id,
        created_at=time.time(),
        cover=first.pic,
        up_name=first.up_name,
        up_mid=first.up_mid,
        collection_name=collection_name,
    )
    task = _apply_opts(task, opts)
    targets: list[DownloadTarget] = []
    for item in items:
        targets.append(
            DownloadTarget(
                id=0,
                task_id="",
                content_id=f"{item.bvid}:0",
                bvid=item.bvid,
                page_no=0,
                title=item.title,
                duration=item.duration,
            )
        )
    return task, targets


async def build_quick_video_batch(
    client: BiliClient,
    settings: Settings,
    bvid: str,
    opts: EnqueueOptions,
) -> tuple[Task, list[DownloadTarget]]:
    info = await fetch_video(client, bvid)
    task = task_from_video(info, opts, opts.batch_id)
    row = DownloadTarget(
        id=0,
        task_id="",
        content_id=f"{info.bvid}:0",
        bvid=info.bvid,
        page_no=0,
        title=info.title,
        duration=info.duration,
    )
    return task, [row]
