from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field, fields as dataclass_fields
from pathlib import Path
from typing import Any, Callable, Optional

import aiohttp

from ..bili.client import BiliClient
from ..bili.errors import (
    AuthRequiredError,
    BiliError,
    ContentGoneError,
    DownloadPaused,
    RiskControlError,
)
from ..bili.video import VideoInfo, fetch_video
from ..config import Settings, expand_path
from ..storage.models import (
    ROW_DONE,
    ROW_DOWNLOADING,
    ROW_FAILED,
    ROW_MERGING,
    ROW_PAUSED,
    ROW_QUEUED,
    ROW_SKIPPED,
    DownloadTarget,
    Task,
)
from ..storage.repository import Repository
from .dash_runner import RowResult, execute_row

EventCb = Callable[[str, dict[str, Any]], None]

RETRYABLE_EXCEPTIONS = (
    aiohttp.ClientError,
    asyncio.TimeoutError,
    ConnectionError,
    OSError,
)

ROW_MAX_ATTEMPTS = 3


def new_batch_id() -> str:
    return uuid.uuid4().hex[:8]


def new_task_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class RowProgress:
    bytes_done: int = 0
    total_size: int = 0
    speed: float = 0.0
    started_at: float = field(default_factory=time.monotonic)
    _last_t: float = field(default_factory=time.monotonic)
    _last_b: int = 0

    def update(self, delta: int) -> None:
        self.bytes_done += delta
        now = time.monotonic()
        dt = now - self._last_t
        if dt >= 1.0:
            inst = (self.bytes_done - self._last_b) / dt
            self.speed = self.speed * 0.5 + inst * 0.5 if self.speed else inst
            self._last_t = now
            self._last_b = self.bytes_done


class Engine:
    def __init__(
        self,
        repo: Repository,
        settings: Settings,
        data_dir: Path,
        event_cb: Optional[EventCb] = None,
    ) -> None:
        self.repo = repo
        self.settings = settings
        self.data_dir = data_dir
        self.client = BiliClient(
            data_dir, throttle_ms=settings.api_throttle_ms, proxy=settings.proxy
        )
        self.event_cb = event_cb
        self.semaphore: Optional[asyncio.Semaphore] = None
        self.loop_task: Optional[asyncio.Task] = None
        self.auth_task: Optional[asyncio.Task] = None
        self.active: dict[int, asyncio.Task] = {}
        self.stop_events: dict[int, asyncio.Event] = {}
        self.progress: dict[int, RowProgress] = {}
        self.video_cache: dict[str, VideoInfo] = {}
        self.risk_paused = False
        self._wake = asyncio.Event()

    def emit(self, kind: str, data: Optional[dict[str, Any]] = None) -> None:
        if self.event_cb:
            self.event_cb(kind, data or {})

    async def start(self) -> None:
        self.semaphore = asyncio.Semaphore(max(1, self.settings.concurrency))
        self.verify_local_targets()
        self.loop_task = asyncio.create_task(self._loop())
        self.auth_task = asyncio.create_task(self._verify_auth())
        self.emit("engine_started", {})

    async def _verify_auth(self) -> None:
        """Re-validate persisted cookies in the background after restart.

        The cached profile keeps the UI meaningful even when this fails
        (offline, slow network); a silent return preserves that fallback.
        """
        if not self.client.cookies.get("SESSDATA"):
            return
        try:
            nav = await self.client.fetch_nav()
        except Exception:
            return
        if nav.is_login:
            self.emit("auth", {"logged_in": True, "uname": nav.uname})

    async def stop(self) -> None:
        if self.auth_task:
            self.auth_task.cancel()
            try:
                await self.auth_task
            except asyncio.CancelledError:
                pass
            self.auth_task = None
        if self.loop_task:
            self.loop_task.cancel()
            try:
                await self.loop_task
            except asyncio.CancelledError:
                pass
        for row_id, task in list(self.active.items()):
            task.cancel()
        for row_id, task in list(self.active.items()):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        await self.client.close()

    def wake(self) -> None:
        self._wake.set()

    async def _loop(self) -> None:
        while True:
            try:
                free = max(1, self.settings.concurrency) - len(self.active)
                if not self.risk_paused and free > 0:
                    rows = self.repo.rows_by_status(ROW_QUEUED, limit=free)
                    for row in rows:
                        if row.id in self.active:
                            continue
                        if self.risk_paused:
                            break
                        stop = asyncio.Event()
                        self.stop_events[row.id] = stop
                        self.progress[row.id] = RowProgress()
                        self.active[row.id] = asyncio.create_task(
                            self._run_row(row.id, stop)
                        )
                await asyncio.wait_for(self._wake.wait(), timeout=0.25)
                self._wake.clear()
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                raise

    async def _expand_row(self, row: DownloadTarget) -> Optional[VideoInfo]:
        if row.ep_id or row.page_no != 0:
            return None
        info = self.video_cache.get(row.bvid)
        if info is None:
            info = await fetch_video(self.client, row.bvid)
            self.video_cache[row.bvid] = info
        page1 = info.page_by_number(1)
        row.page_no = 1
        row.cid = page1.cid
        if not row.part:
            row.part = page1.part or info.title
        if not row.title:
            row.title = info.title
        row.duration = row.duration or page1.duration
        extra: list[DownloadTarget] = []
        for page in info.pages:
            if page.page <= 1:
                continue
            extra.append(
                DownloadTarget(
                    id=0,
                    task_id=row.task_id,
                    content_id=f"{row.bvid}:{page.page}",
                    bvid=row.bvid,
                    page_no=page.page,
                    cid=page.cid,
                    title=info.title,
                    part=page.part,
                    duration=page.duration,
                )
            )
        if extra:
            self.repo.add_targets(row.task_id, extra)
            self.emit(
                "task",
                {"task_id": row.task_id, "action": "expand", "added": len(extra)},
            )
        fields: dict[str, Any] = {
            "page_no": 1,
            "cid": row.cid,
            "part": row.part,
            "title": row.title,
            "duration": row.duration,
        }
        new_content_id = f"{row.bvid}:1"
        if not self.repo.has_target(row.task_id, new_content_id):
            fields["content_id"] = new_content_id
            row.content_id = new_content_id
        self.repo.set_target_fields(row.id, fields)
        self.wake()
        return info

    def _set_row_phase(self, row_id: int, phase: str) -> None:
        """execute_row 阶段回调：下载完成进入封装/合并前把行切到 merging。"""
        row = self.repo.get_target(row_id)
        if row is None or row.status != ROW_DOWNLOADING:
            return
        if phase == "merging":
            self.repo.set_target_fields(row_id, {"status": ROW_MERGING})
            self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_MERGING})

    async def _run_row(self, row_id: int, stop: asyncio.Event) -> None:
        assert self.semaphore is not None
        async with self.semaphore:
            row = self.repo.get_target(row_id)
            if row is None or row.status != ROW_QUEUED:
                self._cleanup_row(row_id)
                return
            task = self.repo.get_task(row.task_id)
            if task is None:
                self._cleanup_row(row_id)
                return
            self.repo.set_target_fields(row_id, {"status": ROW_DOWNLOADING, "error": ""})
            self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_DOWNLOADING})
            try:
                info: Optional[VideoInfo] = self.video_cache.get(row.bvid) if row.bvid else None
                if not row.ep_id and row.page_no == 0:
                    if self.repo.has_target(row.task_id, f"{row.bvid}:1"):
                        self.repo.set_target_fields(
                            row_id, {"status": ROW_SKIPPED, "error": "already in task"}
                        )
                        self.emit(
                            "row",
                            {"task_id": row.task_id, "row_id": row_id, "status": ROW_SKIPPED},
                        )
                        self._cleanup_row(row_id)
                        return
                    info = await self._expand_row(row) or info
                progress = self.progress.get(row_id)

                def on_progress(delta: int) -> None:
                    if progress is not None:
                        progress.update(delta)

                def on_phase(name: str) -> None:
                    self._set_row_phase(row_id, name)

                result = await execute_row(
                    self.client,
                    self.settings,
                    task,
                    row,
                    stop,
                    on_progress=on_progress,
                    video_info=info,
                    on_phase=on_phase,
                )
                if result.file_size and progress:
                    progress.total_size = result.total_size
                self.repo.set_target_fields(
                    row_id,
                    {
                        "status": ROW_DONE,
                        "file_path": result.file_path,
                        "file_size": result.file_size,
                        "total_size": result.total_size,
                        "error": "",
                    },
                )
                self.emit(
                    "row",
                    {"task_id": row.task_id, "row_id": row_id, "status": ROW_DONE},
                )
            except DownloadPaused:
                self.repo.set_target_fields(row_id, {"status": ROW_PAUSED})
                self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_PAUSED})
            except RiskControlError as exc:
                self.repo.set_target_fields(
                    row_id, {"status": ROW_FAILED, "error": f"risk control: {exc}"}
                )
                self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_FAILED})
                self._risk_pause()
            except (AuthRequiredError, ContentGoneError) as exc:
                self.repo.set_target_fields(row_id, {"status": ROW_FAILED, "error": str(exc)})
                self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_FAILED})
            except RETRYABLE_EXCEPTIONS as exc:
                attempts = row.retry_count + 1
                if attempts < ROW_MAX_ATTEMPTS:
                    await asyncio.sleep(2.0 * attempts)
                    if stop.is_set():
                        self.repo.set_target_fields(row_id, {"status": ROW_PAUSED, "retry_count": attempts})
                        self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_PAUSED})
                    else:
                        self.repo.set_target_fields(
                            row_id, {"status": ROW_QUEUED, "retry_count": attempts}
                        )
                        self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_QUEUED})
                        self.wake()
                else:
                    self.repo.set_target_fields(
                        row_id, {"status": ROW_FAILED, "error": str(exc) or type(exc).__name__}
                    )
                    self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_FAILED})
            except BiliError as exc:
                self.repo.set_target_fields(row_id, {"status": ROW_FAILED, "error": str(exc)})
                self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_FAILED})
            except Exception as exc:
                self.repo.set_target_fields(
                    row_id, {"status": ROW_FAILED, "error": f"{type(exc).__name__}: {exc}"}
                )
                self.emit("row", {"task_id": row.task_id, "row_id": row_id, "status": ROW_FAILED})
            finally:
                self._cleanup_row(row_id)

    def _cleanup_row(self, row_id: int) -> None:
        self.active.pop(row_id, None)
        self.stop_events.pop(row_id, None)
        keep = {k: v for k, v in self.progress.items() if k in self.active}
        self.progress = keep

    def _risk_pause(self) -> None:
        self.risk_paused = True
        for ev in self.stop_events.values():
            ev.set()
        self.emit("risk_control", {})

    def verify_local_targets(self) -> int:
        fixed = 0
        for row in self.repo.rows_by_status(ROW_DONE):
            if not row.file_path:
                continue
            path = Path(row.file_path)
            if not path.is_file() or (row.file_size and path.stat().st_size != row.file_size):
                self.repo.set_target_fields(row.id, {"status": ROW_QUEUED, "error": ""})
                fixed += 1
        # 崩溃残留自愈：start() 在调度循环前调用，此时不存在活跃下载，
        # 仍处于 downloading/merging 的行一定是上次进程异常退出的遗留——
        # 复位为 queued 重新入队；.part 断点与 sidecar 仍在，可续传
        for status in (ROW_DOWNLOADING, ROW_MERGING):
            for row in self.repo.rows_by_status(status):
                self.repo.set_target_fields(row.id, {"status": ROW_QUEUED, "error": ""})
                fixed += 1
        return fixed

    def pause_task(self, task_id: str) -> int:
        count = 0
        for row in self.repo.list_targets(task_id):
            if row.status == ROW_QUEUED:
                self.repo.set_target_fields(row.id, {"status": ROW_PAUSED})
                count += 1
            elif row.id in self.stop_events and row.status == ROW_DOWNLOADING:
                self.stop_events[row.id].set()
                count += 1
        self.emit("task", {"task_id": task_id, "action": "pause"})
        return count

    def resume_task(self, task_id: str) -> int:
        count = self.repo.set_targets_status(task_id, [ROW_PAUSED], ROW_QUEUED)
        self.wake()
        self.emit("task", {"task_id": task_id, "action": "resume"})
        return count

    def retry_task(self, task_id: str) -> int:
        count = self.repo.set_targets_status(task_id, [ROW_FAILED], ROW_QUEUED)
        self.wake()
        self.emit("task", {"task_id": task_id, "action": "retry"})
        return count

    def retry_row(self, row_id: int) -> bool:
        row = self.repo.get_target(row_id)
        if row is None:
            return False
        if row.status in (ROW_FAILED, ROW_PAUSED):
            self.repo.set_target_fields(
                row_id, {"status": ROW_QUEUED, "error": "", "retry_count": 0}
            )
            self.wake()
            return True
        return False

    def skip_row(self, row_id: int) -> bool:
        row = self.repo.get_target(row_id)
        if row is None or row.status in (ROW_DOWNLOADING, ROW_MERGING, ROW_DONE):
            return False
        if row.id in self.stop_events:
            self.stop_events[row_id].set()
        self.repo.set_target_fields(row_id, {"status": ROW_SKIPPED})
        return True

    def pause_all(self) -> None:
        for task in self.repo.list_tasks():
            self.pause_task(task.id)
        self.risk_paused = False
        self.emit("engine", {"action": "pause_all"})

    def resume_all(self) -> None:
        self.risk_paused = False
        for task in self.repo.list_tasks():
            self.resume_task(task.id)
        self.emit("engine", {"action": "resume_all"})

    EDITABLE_TASK_FIELDS = frozenset({
        "title",
        "save_dir",
        "naming_template",
        "quality",
        "codec",
        "audio_only",
        "audio_format",
        "attach_cover",
        "attach_danmaku",
        "attach_subtitle",
    })

    def edit_task(self, task_id: str, patch: dict[str, Any]) -> Optional[Task]:
        """编辑任务：只改对未来还成立的字段（白名单），返回更新后的任务。

        已完成/进行中的行不受影响：save_dir 与命名模板只对之后开始的下载生效，
        已下载文件保留在原目录。来源（root_key/kind）与行集合不可改。
        """
        task = self.repo.get_task(task_id)
        if task is None:
            return None
        fields: dict[str, Any] = {}
        current: dict[str, Any] = {
            f.name: getattr(task, f.name)
            for f in dataclass_fields(Task)
        }
        for key, value in patch.items():
            if key not in self.EDITABLE_TASK_FIELDS:
                continue
            ref = current.get(key)
            if isinstance(ref, bool):
                fields[key] = bool(value)
            elif isinstance(ref, int):
                try:
                    fields[key] = int(value)
                except (TypeError, ValueError):
                    continue
            else:
                text = str(value or "")
                if key in ("title", "save_dir") and not text.strip():
                    continue
                fields[key] = text
        if not fields:
            return task
        self.repo.update_task_fields(task_id, fields)
        self.emit("task", {"task_id": task_id, "action": "updated"})
        return self.repo.get_task(task_id)

    def delete_task(self, task_id: str, with_files: bool = False) -> None:
        task = self.repo.get_task(task_id)
        rows = self.repo.list_targets(task_id)
        for row in rows:
            if row.id in self.stop_events:
                self.stop_events[row.id].set()
        if task is not None:
            self._clean_task_temp_files(task, rows)
            if with_files:
                self._delete_task_files(task, rows)
        self.repo.delete_task(task_id)
        self.emit("task", {"task_id": task_id, "action": "delete"})

    def _delete_task_files(self, task: Task, rows: list[DownloadTarget]) -> int:
        """with_files 删除：清掉行的成品文件；任务自己的保存目录空了就一并移除。

        只删除行 file_path 指向的成品，不递归删目录；共享目录只在完全为空时 rmdir。
        """
        removed = 0
        for row in rows:
            if not row.file_path:
                continue
            try:
                p = Path(row.file_path)
                if p.is_file():
                    p.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                pass
        try:
            sd = expand_path(task.save_dir) if str(task.save_dir or "").strip() else None
            if sd is not None and sd.is_dir() and not any(sd.iterdir()):
                sd.rmdir()
                removed += 1
        except (OSError, ValueError):
            pass
        return removed

    def _clean_task_temp_files(self, task: Task, rows: list[DownloadTarget]) -> int:
        """删除行级下载临时文件（.{stem}.{row_id}.* 的 .part 断点与分轨中间件）。

        临时文件一律以点开头且名字含行 ID；成品文件不以点开头、
        名字里也没有行 ID，不会误删。
        """
        removed = 0
        if not str(task.save_dir or "").strip():
            return 0
        save_dir = expand_path(task.save_dir)
        if not save_dir.is_dir():
            return 0
        for row in rows:
            for p in save_dir.glob(f".*.{row.id}.*"):
                try:
                    p.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
        return removed

    def delete_tasks(self, status: Optional[str] = None) -> int:
        """按派生任务状态批量删除；status 为 None 时删除全部。返回删除条数。

        注意：Task.status 落库后不回写，真实状态由行状态派生（repo.task_status）。
        """
        removed = 0
        for task in self.repo.list_tasks():
            if status is None:
                self.delete_task(task.id)
                removed += 1
            elif self.repo.list_targets(task.id) and self.repo.task_status(task.id) == status:
                # 守卫：零行任务派生状态为 done（derive_task_status 空集语义），不参与按状态清理
                self.delete_task(task.id)
                removed += 1
        return removed

    def task_snapshot(self, task: Task) -> dict[str, Any]:
        rows = self.repo.list_targets(task.id)
        counts = self.repo.task_counts(task.id)
        done_bytes = self.repo.task_done_bytes(task.id)
        active_bytes = 0
        speed = 0.0
        total_bytes = 0
        for row in rows:
            if row.total_size:
                total_bytes += row.total_size
            elif row.file_size:
                total_bytes += row.file_size
            prog = self.progress.get(row.id)
            if prog:
                active_bytes += prog.bytes_done
                speed += prog.speed
        status = self.repo.task_status(task.id)
        return {
            "id": task.id,
            "kind": task.kind,
            "root_key": task.root_key,
            "title": task.title,
            "cover": task.cover,
            "up_name": task.up_name,
            "up_mid": task.up_mid,
            "collection_name": task.collection_name,
            "season_title": task.season_title,
            "save_dir": task.save_dir,
            "batch_id": task.batch_id,
            "created_at": task.created_at,
            "quality": task.quality,
            "codec": task.codec,
            "audio_only": task.audio_only,
            "audio_format": task.audio_format,
            "naming_template": task.naming_template,
            "attach_cover": task.attach_cover,
            "attach_danmaku": task.attach_danmaku,
            "attach_subtitle": task.attach_subtitle,
            "status": status,
            "counts": counts,
            "done_bytes": done_bytes,
            "active_bytes": active_bytes,
            "total_bytes": total_bytes,
            "speed": round(speed, 1),
            "row_count": len(rows),
        }

    def row_snapshot(self, row: DownloadTarget) -> dict[str, Any]:
        prog = self.progress.get(row.id)
        return {
            "id": row.id,
            "task_id": row.task_id,
            "content_id": row.content_id,
            "status": row.status,
            "bvid": row.bvid,
            "page_no": row.page_no,
            "title": row.title,
            "part": row.part,
            "ep_index": row.ep_index,
            "duration": row.duration,
            "file_path": row.file_path,
            "file_size": row.file_size,
            "error": row.error,
            "retry_count": row.retry_count,
            "bytes_done": prog.bytes_done if prog else row.file_size,
            "total_size": prog.total_size if prog else row.total_size,
            "speed": round(prog.speed, 1) if prog else 0.0,
        }
