from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from .models import (
    DownloadTarget,
    Task,
    derive_task_status,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS task (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    root_key TEXT NOT NULL,
    title TEXT NOT NULL,
    save_dir TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    cover TEXT DEFAULT '',
    up_name TEXT DEFAULT '',
    up_mid INTEGER DEFAULT 0,
    collection_name TEXT DEFAULT '',
    season_title TEXT DEFAULT '',
    naming_template TEXT DEFAULT '',
    quality TEXT DEFAULT 'max',
    codec TEXT DEFAULT 'avc',
    audio_only INTEGER DEFAULT 0,
    audio_format TEXT DEFAULT 'm4a',
    attach_cover INTEGER DEFAULT 1,
    attach_danmaku INTEGER DEFAULT 1,
    attach_subtitle INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_task_root ON task(root_key, save_dir);
CREATE TABLE IF NOT EXISTS download_target (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    content_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    bvid TEXT DEFAULT '',
    page_no INTEGER DEFAULT 1,
    cid INTEGER DEFAULT 0,
    ep_id INTEGER DEFAULT 0,
    title TEXT DEFAULT '',
    part TEXT DEFAULT '',
    ep_index INTEGER DEFAULT 0,
    duration INTEGER DEFAULT 0,
    file_path TEXT DEFAULT '',
    file_size INTEGER DEFAULT 0,
    total_size INTEGER DEFAULT 0,
    error TEXT DEFAULT '',
    retry_count INTEGER DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(task_id, content_id)
);
CREATE INDEX IF NOT EXISTS idx_target_task ON download_target(task_id);
CREATE INDEX IF NOT EXISTS idx_target_status ON download_target(status);
"""


def _now() -> float:
    return time.time()


class Repository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def _task_from_row(self, row: sqlite3.Row) -> Task:
        return Task(
            id=row["id"],
            kind=row["kind"],
            root_key=row["root_key"],
            title=row["title"],
            save_dir=row["save_dir"],
            batch_id=row["batch_id"],
            created_at=row["created_at"],
            cover=row["cover"],
            up_name=row["up_name"],
            up_mid=row["up_mid"],
            collection_name=row["collection_name"],
            season_title=row["season_title"],
            naming_template=row["naming_template"],
            quality=row["quality"],
            codec=row["codec"],
            audio_only=bool(row["audio_only"]),
            audio_format=row["audio_format"],
            attach_cover=bool(row["attach_cover"]),
            attach_danmaku=bool(row["attach_danmaku"]),
            attach_subtitle=bool(row["attach_subtitle"]),
        )

    def _target_from_row(self, row: sqlite3.Row) -> DownloadTarget:
        return DownloadTarget(
            id=row["id"],
            task_id=row["task_id"],
            content_id=row["content_id"],
            status=row["status"],
            bvid=row["bvid"],
            page_no=row["page_no"],
            cid=row["cid"],
            ep_id=row["ep_id"],
            title=row["title"],
            part=row["part"],
            ep_index=row["ep_index"],
            duration=row["duration"],
            file_path=row["file_path"],
            file_size=row["file_size"],
            total_size=row["total_size"],
            error=row["error"],
            retry_count=row["retry_count"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def add_task(self, task: Task) -> None:
        self.conn.execute(
            """INSERT INTO task (id, kind, root_key, title, save_dir, batch_id, created_at,
               cover, up_name, up_mid, collection_name, season_title, naming_template,
               quality, codec, audio_only, audio_format, attach_cover, attach_danmaku, attach_subtitle)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                task.id, task.kind, task.root_key, task.title, task.save_dir,
                task.batch_id, task.created_at, task.cover, task.up_name, task.up_mid,
                task.collection_name, task.season_title, task.naming_template,
                task.quality, task.codec, int(task.audio_only), task.audio_format,
                int(task.attach_cover), int(task.attach_danmaku), int(task.attach_subtitle),
            ),
        )
        self.conn.commit()

    def get_task(self, task_id: str) -> Optional[Task]:
        row = self.conn.execute(
            "SELECT * FROM task WHERE id=?", (task_id,)
        ).fetchone()
        return self._task_from_row(row) if row else None

    def find_task_by_root(self, root_key: str, save_dir: str) -> Optional[Task]:
        row = self.conn.execute(
            "SELECT * FROM task WHERE root_key=? AND save_dir=? ORDER BY created_at DESC LIMIT 1",
            (root_key, save_dir),
        ).fetchone()
        return self._task_from_row(row) if row else None

    def list_tasks(self) -> list[Task]:
        rows = self.conn.execute(
            "SELECT * FROM task ORDER BY created_at DESC"
        ).fetchall()
        return [self._task_from_row(r) for r in rows]

    def update_task_fields(self, task_id: str, fields: dict[str, Any]) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        values = list(fields.values()) + [task_id]
        self.conn.execute(f"UPDATE task SET {cols} WHERE id=?", values)
        self.conn.commit()

    def delete_task(self, task_id: str) -> None:
        self.conn.execute("DELETE FROM download_target WHERE task_id=?", (task_id,))
        self.conn.execute("DELETE FROM task WHERE id=?", (task_id,))
        self.conn.commit()

    def add_targets(self, task_id: str, targets: list[DownloadTarget]) -> int:
        added = 0
        now = _now()
        for t in targets:
            cur = self.conn.execute(
                """INSERT OR IGNORE INTO download_target
                   (task_id, content_id, status, bvid, page_no, cid, ep_id, title, part,
                    ep_index, duration, file_path, file_size, total_size, error,
                    retry_count, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    task_id, t.content_id, t.status, t.bvid, t.page_no, t.cid, t.ep_id,
                    t.title, t.part, t.ep_index, t.duration, t.file_path, t.file_size,
                    t.total_size, t.error, t.retry_count, now, now,
                ),
            )
            added += cur.rowcount
        self.conn.commit()
        return added

    def get_target(self, target_id: int) -> Optional[DownloadTarget]:
        row = self.conn.execute(
            "SELECT * FROM download_target WHERE id=?", (target_id,)
        ).fetchone()
        return self._target_from_row(row) if row else None

    def list_targets(self, task_id: str) -> list[DownloadTarget]:
        rows = self.conn.execute(
            "SELECT * FROM download_target WHERE task_id=? ORDER BY id", (task_id,)
        ).fetchall()
        return [self._target_from_row(r) for r in rows]

    def rows_by_status(self, status: str, limit: int = 0) -> list[DownloadTarget]:
        sql = "SELECT * FROM download_target WHERE status=? ORDER BY task_id, id"
        if limit:
            sql += f" LIMIT {int(limit)}"
        rows = self.conn.execute(sql, (status,)).fetchall()
        return [self._target_from_row(r) for r in rows]

    def set_target_fields(self, target_id: int, fields: dict[str, Any]) -> None:
        if not fields:
            return
        fields = dict(fields)
        fields["updated_at"] = _now()
        cols = ", ".join(f"{k}=?" for k in fields)
        values = list(fields.values()) + [target_id]
        self.conn.execute(f"UPDATE download_target SET {cols} WHERE id=?", values)
        self.conn.commit()

    def set_targets_status(self, task_id: str, statuses: list[str], new_status: str) -> int:
        if not statuses:
            return 0
        marks = ",".join("?" for _ in statuses)
        cur = self.conn.execute(
            f"UPDATE download_target SET status=?, updated_at=? WHERE task_id=? AND status IN ({marks})",
            (new_status, _now(), task_id, *statuses),
        )
        self.conn.commit()
        return cur.rowcount

    def task_row_statuses(self, task_id: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT status FROM download_target WHERE task_id=?", (task_id,)
        ).fetchall()
        return [r["status"] for r in rows]

    def task_status(self, task_id: str) -> str:
        return derive_task_status(self.task_row_statuses(task_id))

    def task_counts(self, task_id: str) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT status, COUNT(*) AS n FROM download_target WHERE task_id=? GROUP BY status",
            (task_id,),
        ).fetchall()
        counts = {r["status"]: r["n"] for r in rows}
        counts["total"] = sum(counts.values())
        return counts

    def task_done_bytes(self, task_id: str) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(file_size),0) AS s FROM download_target WHERE task_id=? AND status='done'",
            (task_id,),
        ).fetchone()
        return int(row["s"] or 0)

    def has_target(self, task_id: str, content_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM download_target WHERE task_id=? AND content_id=?",
            (task_id, content_id),
        ).fetchone()
        return row is not None
