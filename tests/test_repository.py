from __future__ import annotations

from pathlib import Path

import pytest

from bilidown.storage.models import (
    ROW_DONE,
    ROW_FAILED,
    ROW_PAUSED,
    ROW_QUEUED,
    DownloadTarget,
    Task,
    derive_task_status,
)
from bilidown.storage.repository import Repository


def make_task(task_id: str = "t1", root_key: str = "BV1xx411c7mD") -> Task:
    return Task(
        id=task_id,
        kind="video",
        root_key=root_key,
        title="demo",
        save_dir="/tmp/x",
        batch_id="b1",
        created_at=1000.0,
    )


def make_row(task_id: str, content_id: str, status: str = ROW_QUEUED) -> DownloadTarget:
    return DownloadTarget(
        id=0,
        task_id=task_id,
        content_id=content_id,
        status=status,
        bvid="BV1xx411c7mD",
        page_no=1,
        cid=1,
        title="demo",
        part="P1",
    )


def test_derive_priority(tmp_path: Path) -> None:
    assert derive_task_status([ROW_QUEUED, ROW_DONE]) == ROW_QUEUED
    assert derive_task_status([ROW_DONE, ROW_FAILED]) == ROW_FAILED
    assert derive_task_status([ROW_PAUSED, ROW_DONE]) == ROW_PAUSED
    assert derive_task_status([ROW_QUEUED]) == ROW_QUEUED
    assert derive_task_status([ROW_DONE]) == ROW_DONE
    assert derive_task_status([]) == ROW_DONE


def test_add_task_and_targets(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "db.sqlite3")
    repo.add_task(make_task())
    added = repo.add_targets("t1", [make_row("t1", "BV1xx411c7mD:1")])
    assert added == 1
    dup = repo.add_targets("t1", [make_row("t1", "BV1xx411c7mD:1")])
    assert dup == 0
    rows = repo.list_targets("t1")
    assert len(rows) == 1
    assert rows[0].status == ROW_QUEUED
    assert repo.has_target("t1", "BV1xx411c7mD:1")
    assert not repo.has_target("t1", "BV1xx411c7mD:2")


def test_find_task_by_root_and_merge_key(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "db.sqlite3")
    repo.add_task(make_task("t1", "BV123"))
    found = repo.find_task_by_root("BV123", "/tmp/x")
    assert found is not None and found.id == "t1"
    assert repo.find_task_by_root("BV123", "/other") is None


def test_set_targets_status_bulk(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "db.sqlite3")
    repo.add_task(make_task())
    repo.add_targets(
        "t1",
        [
            make_row("t1", "a:1", ROW_FAILED),
            make_row("t1", "a:2", ROW_FAILED),
            make_row("t1", "a:3", ROW_QUEUED),
        ],
    )
    changed = repo.set_targets_status("t1", [ROW_FAILED], ROW_QUEUED)
    assert changed == 2
    assert repo.task_status("t1") == ROW_QUEUED


def test_task_counts_and_status(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "db.sqlite3")
    repo.add_task(make_task())
    repo.add_targets(
        "t1",
        [
            make_row("t1", "a:1", ROW_DONE),
            make_row("t1", "a:2", ROW_FAILED),
            make_row("t1", "a:3", ROW_PAUSED),
        ],
    )
    counts = repo.task_counts("t1")
    assert counts["total"] == 3
    assert counts[ROW_DONE] == 1
    assert repo.task_status("t1") == ROW_FAILED


def test_delete_task_cascades(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "db.sqlite3")
    repo.add_task(make_task())
    repo.add_targets("t1", [make_row("t1", "a:1")])
    repo.delete_task("t1")
    assert repo.list_targets("t1") == []
    assert repo.get_task("t1") is None
