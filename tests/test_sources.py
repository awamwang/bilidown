from __future__ import annotations

import asyncio
import sys

import pytest

from bilidown.bili.collection import Episode, SeasonInfo
from bilidown.bili.video import ParsedLink, VideoInfo, VideoPage, parse_url
from bilidown.engine.batch import (
    targets_from_season,
    targets_from_video,
)
from bilidown.storage.models import DownloadTarget, Task
from bilidown.storage.repository import Repository


def make_video(pages: int = 2) -> VideoInfo:
    return VideoInfo(
        bvid="BV1test00000",
        aid=1,
        title="demo",
        pic="p.jpg",
        up_name="up",
        up_mid=42,
        duration=100,
        pages=[
            VideoPage(cid=i, page=i, part=f"P{i}", duration=50) for i in range(1, pages + 1)
        ],
    )


def make_season(eps: int = 3) -> SeasonInfo:
    return SeasonInfo(
        season_id=123,
        title="番剧",
        cover="c.jpg",
        up_name="studio",
        up_mid=7,
        episodes=[
            Episode(ep_id=1000 + i, cid=2000 + i, title=f"第{i}话", long_title=f"话{i}", index=i)
            for i in range(1, eps + 1)
        ],
    )


def test_parse_url_kinds() -> None:
    assert parse_url("https://www.bilibili.com/video/BV1GJ411x7h7?p=3").kind == "video"
    assert parse_url("https://www.bilibili.com/video/BV1GJ411x7h7?p=3").page == 3
    assert parse_url("https://www.bilibili.com/bangumi/play/ss123").kind == "bangumi"
    assert parse_url("https://www.bilibili.com/bangumi/play/ss123").season_id == 123
    assert parse_url("https://www.bilibili.com/bangumi/play/ep456").episode_id == 456
    assert parse_url("https://space.bilibili.com/123/collectiondetail?sid=9&mid=123").kind == "collection"
    col = parse_url("https://space.bilibili.com/123/lists/468?type=season")
    assert col.kind == "collection"
    assert col.season_id == 468
    assert col.mid == 123
    assert parse_url("https://space.bilibili.com/123/favlist?fid=99&ftype=create").kind == "favlist"
    assert parse_url("https://b23.tv/abcd123").kind == "short"
    assert parse_url("https://example.com/nope").kind == "unknown"


def test_targets_from_video_filters_pages() -> None:
    targets = targets_from_video(make_video(3), [2])
    assert len(targets) == 1
    assert targets[0].page_no == 2
    assert targets[0].content_id == "BV1test00000:2"


def test_targets_from_season_selects_eps() -> None:
    season = make_season(4)
    all_rows = targets_from_season(season)
    assert len(all_rows) == 4
    assert all_rows[0].content_id == "ep:1001"
    assert all_rows[0].ep_id == 1001
    assert all_rows[0].ep_index == 1
    subset = targets_from_season(season, [1002, 1003])
    assert [r.ep_id for r in subset] == [1002, 1003]


def test_parsed_link_describe() -> None:
    link = ParsedLink(kind="bangumi", season_id=5, episode_id=6)
    assert "ss5" in link.describe()


async def test_expand_row_multi_pages(tmp_path) -> None:
    repo = Repository(tmp_path / "db.sqlite3")
    task = Task(
        id="t1", kind="collection", root_key="col9", title="合集",
        save_dir=str(tmp_path), batch_id="b1", created_at=1.0,
    )
    repo.add_task(task)
    repo.add_targets("t1", [DownloadTarget(
        id=0, task_id="t1", content_id="BV1test00000:0",
        bvid="BV1test00000", page_no=0, title="demo",
    )])
    from bilidown.config import Settings
    from bilidown.engine.engine import Engine

    engine = Engine(repo, Settings(save_dir=str(tmp_path)), tmp_path)
    engine.video_cache["BV1test00000"] = make_video(3)
    row = repo.list_targets("t1")[0]
    info = await engine._expand_row(row)
    assert info is not None
    rows = repo.list_targets("t1")
    assert len(rows) == 3
    page_numbers = sorted(r.page_no for r in rows)
    assert page_numbers == [1, 2, 3]
    updated = repo.get_target(row.id)
    assert updated.page_no == 1
    assert updated.cid == 1
    assert updated.status != "failed"


async def test_expand_row_skips_when_page1_exists(tmp_path) -> None:
    repo = Repository(tmp_path / "db.sqlite3")
    task = Task(
        id="t1", kind="video", root_key="BV1test00000", title="demo",
        save_dir=str(tmp_path), batch_id="b1", created_at=1.0,
    )
    repo.add_task(task)
    repo.add_targets("t1", [DownloadTarget(
        id=0, task_id="t1", content_id="BV1test00000:1",
        bvid="BV1test00000", page_no=1, cid=1, title="demo", part="P1",
    )])
    assert repo.has_target("t1", "BV1test00000:1") is True
    assert repo.has_target("t1", "BV1test00000:2") is False


async def test_clipboard_watcher_gates_text(monkeypatch) -> None:
    if sys.platform != "win32":
        pytest.skip("windows only")
    import bilidown.web.clipboard_watch as cw

    link = "https://www.bilibili.com/video/BV1GJ411x7h7"
    seen: list[str] = []
    w = cw.ClipboardWatcher(on_link=seen.append, interval=0.05)

    monkeypatch.setattr(cw, "read_clipboard_text", lambda: "普通文本，不是链接")
    await w.start()
    await asyncio.sleep(0.15)
    await w.stop()
    assert seen == []

    monkeypatch.setattr(cw, "read_clipboard_text", lambda: link)
    w2 = cw.ClipboardWatcher(on_link=seen.append, interval=0.05)
    await w2.start()
    await asyncio.sleep(0.15)
    await w2.stop()
    assert seen == [link]
