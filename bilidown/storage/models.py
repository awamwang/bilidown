from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

ROW_QUEUED = "queued"
ROW_DOWNLOADING = "downloading"
ROW_MERGING = "merging"
ROW_DONE = "done"
ROW_PAUSED = "paused"
ROW_FAILED = "failed"
ROW_SKIPPED = "skipped"

ROW_STATUSES = (
    ROW_QUEUED,
    ROW_DOWNLOADING,
    ROW_MERGING,
    ROW_DONE,
    ROW_PAUSED,
    ROW_FAILED,
    ROW_SKIPPED,
)

DERIVE_ORDER = (
    ROW_DOWNLOADING,
    ROW_MERGING,
    ROW_FAILED,
    ROW_PAUSED,
    ROW_QUEUED,
    ROW_DONE,
)

TASK_VIDEO = "video"
TASK_COLLECTION = "collection"
TASK_BANGUMI = "bangumi"


@dataclass
class Task:
    id: str
    kind: str
    root_key: str
    title: str
    save_dir: str
    batch_id: str
    created_at: float = 0.0
    cover: str = ""
    up_name: str = ""
    up_mid: int = 0
    collection_name: str = ""
    season_title: str = ""
    naming_template: str = ""
    quality: str = "max"
    codec: str = "avc"
    audio_only: bool = False
    audio_format: str = "m4a"
    attach_cover: bool = True
    attach_danmaku: bool = True
    attach_subtitle: bool = True
    status: str = ROW_QUEUED


@dataclass
class DownloadTarget:
    id: int
    task_id: str
    content_id: str
    status: str = ROW_QUEUED
    bvid: str = ""
    page_no: int = 1
    cid: int = 0
    ep_id: int = 0
    title: str = ""
    part: str = ""
    ep_index: int = 0
    duration: int = 0
    file_path: str = ""
    file_size: int = 0
    total_size: int = 0
    error: str = ""
    retry_count: int = 0
    created_at: float = 0.0
    updated_at: float = 0.0

    def make_content_id(self) -> str:
        if self.ep_id:
            return f"ep:{self.ep_id}"
        return f"{self.bvid}:{self.page_no}"


def derive_task_status(row_statuses: list[str]) -> str:
    present = set(row_statuses)
    for status in DERIVE_ORDER:
        if status in present:
            return status
    return ROW_DONE
