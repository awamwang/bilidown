from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from bilidown.bili.errors import DownloadPaused, RiskControlError
from bilidown.config import Settings
from bilidown.engine.batch import enqueue_batch
from bilidown.engine.engine import Engine
from bilidown.storage.models import (

    ROW_DONE,

    ROW_DOWNLOADING,

    ROW_FAILED,

    ROW_MERGING,

    ROW_PAUSED,

    ROW_QUEUED,

    DownloadTarget,

    Task,

)
from bilidown.storage.repository import Repository


def make_task(task_id: str = "t1", save_dir: str = "") -> Task:
    return Task(
        id=task_id,
        kind="video",
        root_key="BV1test00000",
        title="demo",
        save_dir=save_dir,
        batch_id="b1",
        created_at=1.0,
    )


def make_row(task_id: str, cid: int = 1, status: str = ROW_QUEUED) -> DownloadTarget:
    return DownloadTarget(
        id=0,
        task_id=task_id,
        content_id=f"BV1test00000:{cid}",
        status=status,
        bvid="BV1test00000",
        page_no=cid,
        cid=cid,
        title="demo",
        part=f"P{cid}",
    )


def make_engine(tmp_path: Path, events: list) -> Engine:
    repo = Repository(tmp_path / "db.sqlite3")
    settings = Settings(save_dir=str(tmp_path / "dl"), concurrency=2)
    engine = Engine(repo, settings, tmp_path, event_cb=lambda k, d: events.append((k, d)))
    return engine


async def wait_until(predicate, timeout: float = 5.0) -> None:
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met in time")


@pytest.fixture
def no_execute(monkeypatch):
    def fake_execute(client, settings, task, row, stop, on_progress=None, video_info=None, on_phase=None):
        async def run():
            await asyncio.sleep(0.05)
            return type("R", (), {"file_path": "x.mp4", "file_size": 10, "total_size": 10})()
        return run()

    monkeypatch.setattr("bilidown.engine.engine.execute_row", fake_execute)


async def test_engine_runs_rows_to_done(tmp_path, no_execute) -> None:
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets("t1", [make_row("t1", 1), make_row("t1", 2)])
    await engine.start()
    await wait_until(lambda: engine.repo.task_status("t1") == ROW_DONE)
    await engine.stop()
    assert engine.repo.task_counts("t1")[ROW_DONE] == 2


async def test_engine_pause_and_resume(tmp_path, no_execute) -> None:
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets("t1", [make_row("t1", 1)])
    await engine.start()
    engine.pause_task("t1")
    await wait_until(lambda: engine.repo.task_status("t1") == ROW_PAUSED)
    assert engine.repo.rows_by_status(ROW_PAUSED)
    engine.resume_task("t1")
    await wait_until(lambda: engine.repo.task_status("t1") == ROW_DONE)
    await engine.stop()


async def test_engine_retry_failed_rows(tmp_path, monkeypatch) -> None:
    events: list = []
    engine = make_engine(tmp_path, events)

    def failing_execute(client, settings, task, row, stop, on_progress=None, video_info=None, on_phase=None):
        async def run():
            raise RiskControlError(-412, "blocked")
        return run()

    monkeypatch.setattr("bilidown.engine.engine.execute_row", failing_execute)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets("t1", [make_row("t1", 1)])
    await engine.start()
    await wait_until(lambda: engine.repo.task_status("t1") == ROW_FAILED)
    assert engine.risk_paused is True
    engine.risk_paused = False
    engine.retry_task("t1")
    await wait_until(lambda: engine.repo.task_counts("t1").get(ROW_FAILED, 0) >= 1)
    await engine.stop()


async def test_verify_local_targets_requeues_missing(tmp_path) -> None:
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    gone = Path(tmp_path / "gone.mp4")
    engine.repo.add_targets(
        "t1",
        [
            DownloadTarget(
                id=0,
                task_id="t1",
                content_id="BV1test00000:1",
                status=ROW_DONE,
                bvid="BV1test00000",
                page_no=1,
                cid=1,
                title="demo",
                part="P1",
                file_path=str(gone),
                file_size=10,
            )
        ],
    )
    fixed = engine.verify_local_targets()
    assert fixed == 1
    assert engine.repo.rows_by_status(ROW_QUEUED)


async def test_retry_row_from_failed(tmp_path) -> None:
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets(
        "t1",
        [
            DownloadTarget(
                id=0,
                task_id="t1",
                content_id="BV1test00000:1",
                status=ROW_FAILED,
                bvid="BV1test00000",
                page_no=1,
                cid=1,
                title="demo",
                part="P1",
                error="boom",
            )
        ],
    )
    row = engine.repo.list_targets("t1")[0]
    assert engine.retry_row(row.id) is True
    assert engine.repo.get_target(row.id).status == ROW_QUEUED
    assert engine.retry_row(row.id) is False


async def test_delete_tasks_by_scope(tmp_path) -> None:
    events: list = []
    engine = make_engine(tmp_path, events)
    for tid in ("t-done", "t-fail", "t-queue"):
        engine.repo.add_task(make_task(task_id=tid, save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets(
        "t-done",
        [DownloadTarget(id=0, task_id="t-done", content_id="BV1test00000:1", status=ROW_DONE, bvid="BV1test00000", page_no=1, cid=1, title="demo", part="P1")],
    )
    engine.repo.add_targets(
        "t-fail",
        [DownloadTarget(id=0, task_id="t-fail", content_id="BV1test00000:1", status=ROW_FAILED, bvid="BV1test00000", page_no=1, cid=1, title="demo", part="P1")],
    )
    # 不存在的任务（DB 中无行）：task_status 派生为 ROW_QUEUED
    assert engine.repo.task_status("t-done") == ROW_DONE
    assert engine.repo.task_status("t-fail") == ROW_FAILED
    assert len(engine.repo.list_tasks()) == 3

    removed = engine.delete_tasks(ROW_DONE)
    assert removed == 1
    assert engine.repo.get_task("t-done") is None
    assert engine.repo.get_task("t-fail") is not None

    removed = engine.delete_tasks(ROW_FAILED)
    assert removed == 1
    assert engine.repo.get_task("t-fail") is None
    assert engine.repo.get_task("t-queue") is not None

    removed = engine.delete_tasks()
    assert removed == 1
    assert engine.repo.list_tasks() == []



def test_task_snapshot_total_bytes(tmp_path) -> None:
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets(
        "t1",
        [
            DownloadTarget(
                id=0, task_id="t1", content_id="BV1test00000:1", status=ROW_DONE,
                bvid="BV1test00000", page_no=1, cid=1, title="demo", part="P1",
                file_path="x", file_size=100,
            ),
            DownloadTarget(
                id=0, task_id="t1", content_id="BV1test00000:2", status=ROW_QUEUED,
                bvid="BV1test00000", page_no=2, cid=2, title="demo", part="P2",
                total_size=200,
            ),
        ],
    )
    snap = engine.task_snapshot(engine.repo.get_task("t1"))
    assert snap["total_bytes"] == 300
    assert snap["done_bytes"] == 100



def test_verify_resets_downloading_leftovers(tmp_path) -> None:
    """(P1-2) 崩溃残留自愈：启动时 downloading/merging 行复位为 queued 重新入队。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets("t1", [make_row("t1", 1), make_row("t1", 2)])
    r1, r2 = engine.repo.list_targets("t1")
    engine.repo.set_target_fields(r1.id, {"status": ROW_DOWNLOADING})
    engine.repo.set_target_fields(r2.id, {"status": ROW_MERGING})
    fixed = engine.verify_local_targets()
    assert fixed == 2
    assert all(r.status == ROW_QUEUED for r in engine.repo.list_targets("t1"))


def test_delete_task_cleans_part_files(tmp_path) -> None:
    """(P1-2) 删除任务清理 .{stem}.{row_id}.* 断点与中间文件，成品文件保留。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    dl = tmp_path / "dl"
    dl.mkdir()
    engine.repo.add_task(make_task(save_dir=str(dl)))
    engine.repo.add_targets("t1", [make_row("t1", 1)])
    row = engine.repo.list_targets("t1")[0]
    part = dl / f".demo.{row.id}.video.part"
    sidecar = dl / f".demo.{row.id}.video.part.json"
    raw = dl / f".demo.{row.id}.video.m4s"
    keep = dl / "demo final.mp4"
    for p in (part, sidecar, raw, keep):
        p.write_bytes(b"x")
    engine.delete_task("t1")
    assert not part.exists()
    assert not sidecar.exists()
    assert not raw.exists()
    assert keep.exists()
    assert engine.repo.get_task("t1") is None


def test_delete_task_with_files(tmp_path) -> None:
    """(P1-3) with_files 删除连成品文件一起删，目录空了移除。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    dl = tmp_path / "dl"
    dl.mkdir()
    engine.repo.add_task(make_task(save_dir=str(dl)))
    engine.repo.add_targets("t1", [make_row("t1", 1)])
    row = engine.repo.list_targets("t1")[0]
    f = dl / "P1_demo.mp4"
    f.write_bytes(b"final")
    engine.repo.set_target_fields(row.id, {"file_path": str(f), "status": ROW_DONE, "file_size": 5})
    engine.delete_task("t1", with_files=True)
    assert not f.exists()
    assert not dl.exists()
    assert engine.repo.get_task("t1") is None


def test_delete_task_keeps_files_by_default(tmp_path) -> None:
    """(P1-3) 默认删除保留成品文件与目录。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    dl = tmp_path / "dl"
    dl.mkdir()
    engine.repo.add_task(make_task(save_dir=str(dl)))
    engine.repo.add_targets("t1", [make_row("t1", 1)])
    row = engine.repo.list_targets("t1")[0]
    f = dl / "P1_demo.mp4"
    f.write_bytes(b"final")
    engine.repo.set_target_fields(row.id, {"file_path": str(f), "status": ROW_DONE, "file_size": 5})
    engine.delete_task("t1")
    assert f.exists()
    assert dl.exists()
    assert engine.repo.get_task("t1") is None


def test_set_row_phase_merging(tmp_path) -> None:
    """(P2-3) merging 阶段回调：downloading 行切到 merging，其他状态不动。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "dl")))
    engine.repo.add_targets("t1", [make_row("t1", 1)])
    row = engine.repo.list_targets("t1")[0]
    engine.repo.set_target_fields(row.id, {"status": ROW_DOWNLOADING})
    engine._set_row_phase(row.id, "merging")
    assert engine.repo.get_target(row.id).status == ROW_MERGING
    assert ("row", {"task_id": "t1", "row_id": row.id, "status": ROW_MERGING}) in events
    engine.repo.set_target_fields(row.id, {"status": ROW_DONE})
    engine._set_row_phase(row.id, "merging")
    assert engine.repo.get_target(row.id).status == ROW_DONE


def test_enqueue_batch_skip_existing(tmp_path) -> None:
    """(P2-1) skip_existing：成品已存在的行被跳过，其余正常入队。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    dl = tmp_path / "dl"
    (dl / "demo").mkdir(parents=True)
    (dl / "demo" / "P01_P1.mp4").write_bytes(b"old")
    task = make_task(save_dir=str(dl))
    rows = [make_row("t1", 1), make_row("t1", 2)]
    result = enqueue_batch(engine.repo, task, rows, settings=engine.settings, skip_existing=True)
    assert result.skipped == 1
    assert result.added == 1
    assert result.task_id == task.id
    saved = engine.repo.list_targets(task.id)
    assert len(saved) == 1
    assert saved[0].page_no == 2


def test_enqueue_batch_skip_existing_all(tmp_path) -> None:
    """(P2-1) skip_existing：全部已存在时不创建任务。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    dl = tmp_path / "dl"
    (dl / "demo").mkdir(parents=True)
    (dl / "demo" / "P01_P1.mp4").write_bytes(b"old")
    (dl / "demo" / "P02_P2.mp4").write_bytes(b"old")
    task = make_task(save_dir=str(dl))
    rows = [make_row("t1", 1), make_row("t1", 2)]
    result = enqueue_batch(engine.repo, task, rows, settings=engine.settings, skip_existing=True)
    assert result.task_id == ""
    assert result.skipped == 2
    assert result.task is None
    assert engine.repo.list_tasks() == []


def test_enqueue_batch_keeps_existing_by_default(tmp_path) -> None:
    """(P2-1) 默认不跳过已存在文件。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    dl = tmp_path / "dl"
    (dl / "demo").mkdir(parents=True)
    (dl / "demo" / "P01_P1.mp4").write_bytes(b"old")
    task = make_task(save_dir=str(dl))
    rows = [make_row("t1", 1), make_row("t1", 2)]
    result = enqueue_batch(engine.repo, task, rows, settings=engine.settings)
    assert result.skipped == 0
    assert result.added == 2


def test_edit_task_updates_whitelisted_fields(tmp_path) -> None:
    """(P2-4) 编辑任务：白名单字段更新并持久化，推送 updated 事件。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "old")))
    engine.repo.add_targets("t1", [make_row("t1", 1)])
    updated = engine.edit_task("t1", {
        "title": "新标题",
        "save_dir": str(tmp_path / "new"),
        "naming_template": "{title}/P{page:02d}.mp4",
        "quality": "80",
        "codec": "hevc",
        "audio_only": True,
        "audio_format": "mp3",
        "attach_danmaku": False,
    })
    assert updated is not None
    assert updated.title == "新标题"
    assert updated.save_dir == str(tmp_path / "new")
    assert updated.naming_template == "{title}/P{page:02d}.mp4"
    assert updated.quality == "80"
    assert updated.codec == "hevc"
    assert updated.audio_only is True
    assert updated.audio_format == "mp3"
    assert updated.attach_danmaku is False
    reread = engine.repo.get_task("t1")
    assert reread.title == "新标题"
    assert reread.save_dir == str(tmp_path / "new")
    assert ("task", {"task_id": "t1", "action": "updated"}) in events


def test_edit_task_ignores_unknown_and_empty(tmp_path) -> None:
    """(P2-4) 编辑任务：来源字段/未知键被忽略，空标题与空目录保持原值。"""
    events: list = []
    engine = make_engine(tmp_path, events)
    engine.repo.add_task(make_task(save_dir=str(tmp_path / "old")))
    updated = engine.edit_task("t1", {
        "root_key": "BV1hacker",
        "kind": "bangumi",
        "title": "   ",
        "save_dir": "",
        "no_such_field": 1,
        "attach_cover": False,
    })
    assert updated is not None
    assert updated.root_key == "BV1test00000"
    assert updated.kind == "video"
    assert updated.title == "demo"
    assert updated.save_dir == str(tmp_path / "old")
    assert updated.attach_cover is False
    assert engine.edit_task("missing", {"title": "x"}) is None

