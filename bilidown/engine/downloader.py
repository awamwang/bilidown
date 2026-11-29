from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Callable, Optional

import aiohttp

from ..bili.errors import DownloadPaused

CHUNK_SIZE = 8 * 1024 * 1024
READ_SIZE = 64 * 1024
RETRYABLE_BACKOFF = 1.5
RETRYABLE_STATUS = {403, 404, 429, 500, 502, 503, 504}
MIN_SPEED = 200 * 1024
SPEED_GRACE = 3.0

ProgressFn = Callable[[int], None]


class Sidecar:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.done: set[int] = set()

    def load(self, total_size: int, chunk_size: int) -> None:
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if (
                    isinstance(raw, dict)
                    and int(raw.get("total_size") or 0) == total_size
                    and int(raw.get("chunk_size") or 0) == chunk_size
                ):
                    self.done = {int(i) for i in raw.get("done") or []}
            except (OSError, json.JSONDecodeError, ValueError):
                self.done = set()

    def save(self, total_size: int, chunk_size: int) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "total_size": total_size,
                    "chunk_size": chunk_size,
                    "done": sorted(self.done),
                }
            ),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)


async def _probe_size(
    session: aiohttp.ClientSession,
    url: str,
    headers: dict[str, str],
    proxy: Optional[str],
) -> tuple[int, bool]:
    probe_headers = dict(headers)
    probe_headers["Range"] = "bytes=0-0"
    async with session.get(url, headers=probe_headers, proxy=proxy) as resp:
        if resp.status == 206:
            cr = resp.headers.get("Content-Range", "")
            if "/" in cr:
                total = cr.rsplit("/", 1)[-1].strip()
                if total.isdigit() and int(total) > 0:
                    return int(total), True
        if resp.status == 200:
            length = resp.headers.get("Content-Length", "")
            if length.isdigit():
                return int(length), False
            return -1, False
        if resp.status in RETRYABLE_STATUS:
            raise aiohttp.ClientResponseError(
                resp.request_info, resp.history, status=resp.status
            )
        raise aiohttp.ClientResponseError(
            resp.request_info, resp.history, status=resp.status
        )


class ChunkedDownload:
    def __init__(
        self,
        url,
        dest: Path,
        part_path: Path,
        headers: dict[str, str],
        connections: int = 2,
        chunk_size: int = CHUNK_SIZE,
        retries: int = 5,
        proxy: Optional[str] = None,
    ) -> None:
        if isinstance(url, str):
            self.urls: list[str] = [url]
        else:
            self.urls = [u for u in url if u]
        self.url_index = 0
        self.dest = dest
        self.part_path = part_path
        self.headers = headers
        self.connections = max(1, connections)
        self.chunk_size = chunk_size
        self.retries = max(1, retries)
        self.proxy = proxy
        self.stop: Optional[asyncio.Event] = None
        self.on_progress: Optional[ProgressFn] = None
        self.total_size = -1
        self.done_bytes = 0

    @property
    def url(self) -> str:
        return self.urls[min(self.url_index, len(self.urls) - 1)]

    def rotate_url(self) -> bool:
        if self.url_index + 1 < len(self.urls):
            self.url_index += 1
            return True
        return False

    def completed(self) -> bool:
        return self.dest.is_file() and self.total_size in (self.dest.stat().st_size, -1) and self.dest.stat().st_size > 0

    async def run(
        self,
        session: aiohttp.ClientSession,
        stop: Optional[asyncio.Event] = None,
        on_progress: Optional[ProgressFn] = None,
    ) -> bool:
        self.stop = stop
        self.on_progress = on_progress
        self.total_size, ranged = await _probe_size(session, self.url, self.headers, self.proxy)
        if self.total_size == 0:
            self.dest.touch()
            self.part_path.unlink(missing_ok=True)
            return True
        if not ranged:
            return await _stream_whole(self, session)
        if self.dest.is_file() and self.dest.stat().st_size == self.total_size:
            return False
        sidecar = Sidecar(Path(str(self.part_path) + ".json"))
        sidecar.load(self.total_size, self.chunk_size)
        chunk_count = (self.total_size + self.chunk_size - 1) // self.chunk_size
        if not sidecar.done:
            with open(self.part_path, "wb") as fh:
                fh.truncate(self.total_size)
        pending = [i for i in range(chunk_count) if i not in sidecar.done]
        self.done_bytes = len(sidecar.done) * self.chunk_size
        queue: asyncio.Queue[int] = asyncio.Queue()
        for idx in pending:
            queue.put_nowait(idx)
        workers = [
            asyncio.create_task(self._worker(session, queue, sidecar, w))
            for w in range(min(self.connections, max(1, len(pending))))
        ]
        try:
            await asyncio.gather(*workers)
        except DownloadPaused:
            sidecar.save(self.total_size, self.chunk_size)
            raise
        if queue.qsize() > 0:
            sidecar.save(self.total_size, self.chunk_size)
            raise DownloadPaused()
        sidecar.path.unlink(missing_ok=True)
        if self.dest.exists():
            self.dest.unlink()
        os.replace(self.part_path, self.dest)
        return True

    async def _worker(
        self,
        session: aiohttp.ClientSession,
        queue: asyncio.Queue[int],
        sidecar: Sidecar,
        worker_id: int,
    ) -> None:
        fh = open(self.part_path, "r+b")
        try:
            while True:
                try:
                    idx = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                if self.stop is not None and self.stop.is_set():
                    raise DownloadPaused()
                start = idx * self.chunk_size
                end = min(start + self.chunk_size, self.total_size) - 1
                await self._fetch_chunk(session, fh, idx, start, end)
                sidecar.done.add(idx)
                sidecar.save(self.total_size, self.chunk_size)
                if self.on_progress:
                    self.on_progress(end - start + 1)
        finally:
            fh.close()

    async def _fetch_chunk(
        self,
        session: aiohttp.ClientSession,
        fh,
        idx: int,
        start: int,
        end: int,
    ) -> None:
        headers = dict(self.headers)
        headers["Range"] = f"bytes={start}-{end}"
        attempts = 0
        rotations = 0
        while True:
            attempts += 1
            try:
                t0 = time.monotonic()
                async with session.get(self.url, headers=headers, proxy=self.proxy) as resp:
                    if resp.status not in (200, 206):
                        if resp.status in RETRYABLE_STATUS and self.rotate_url():
                            rotations += 1
                            attempts -= 1
                            continue
                        raise aiohttp.ClientResponseError(
                            resp.request_info, resp.history, status=resp.status
                        )
                    fh.seek(start)
                    received = 0
                    async for block in resp.content.iter_chunked(READ_SIZE):
                        if self.stop is not None and self.stop.is_set():
                            raise DownloadPaused()
                        fh.write(block)
                        received += len(block)
                        if self.on_progress and len(block) > 0:
                            self.on_progress(len(block))
                        elapsed = time.monotonic() - t0
                        if (
                            elapsed > SPEED_GRACE
                            and received / elapsed < MIN_SPEED
                            and received < end - start + 1
                            and rotations < len(self.urls) - 1
                        ):
                            self.rotate_url()
                            rotations += 1
                            attempts -= 1
                            await asyncio.sleep(0)
                            break
                    else:
                        if received != end - start + 1:
                            raise aiohttp.ClientPayloadError("short chunk body")
                        return
            except DownloadPaused:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError, OSError):
                if attempts >= self.retries:
                    raise
                await asyncio.sleep(RETRYABLE_BACKOFF ** attempts)


async def _stream_whole(dl: ChunkedDownload, session: aiohttp.ClientSession) -> bool:
    received = 0
    attempts = 0
    while True:
        attempts += 1
        try:
            mode = "ab" if dl.part_path.exists() else "wb"
            with open(dl.part_path, mode) as fh:
                async with session.get(dl.url, headers=dl.headers, proxy=dl.proxy) as resp:
                    if resp.status != 200:
                        raise aiohttp.ClientResponseError(
                            resp.request_info, resp.history, status=resp.status
                        )
                    async for block in resp.content.iter_chunked(READ_SIZE):
                        if dl.stop is not None and dl.stop.is_set():
                            raise DownloadPaused()
                        fh.write(block)
                        received += len(block)
                        if dl.on_progress and len(block) > 0:
                            dl.on_progress(len(block))
            if dl.dest.exists():
                dl.dest.unlink()
            os.replace(dl.part_path, dl.dest)
            return True
        except DownloadPaused:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError, OSError):
            if attempts >= dl.retries:
                raise
            await asyncio.sleep(RETRYABLE_BACKOFF ** attempts)
