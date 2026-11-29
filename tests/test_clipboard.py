"""classify_clipboard_text 单元测试。"""

from bilidown.web.clipboard_watch import classify_clipboard_text


def test_video_url():
    url, kind = classify_clipboard_text("https://www.bilibili.com/video/BV1GJ411x7h7")
    assert url == "https://www.bilibili.com/video/BV1GJ411x7h7"
    assert kind == "video"


def test_surrounding_whitespace_stripped():
    url, kind = classify_clipboard_text("  https://www.bilibili.com/video/BV1GJ411x7h7\n")
    assert url == "https://www.bilibili.com/video/BV1GJ411x7h7"
    assert kind == "video"


def test_b23_short_link():
    _, kind = classify_clipboard_text("https://b23.tv/abc123")
    assert kind == "short"


def test_bangumi_url():
    _, kind = classify_clipboard_text("https://www.bilibili.com/bangumi/play/ep123")
    assert kind == "bangumi"


def test_favlist_url():
    _, kind = classify_clipboard_text("https://space.bilibili.com/123/favlist?fid=456")
    assert kind == "favlist"


def test_multiline_text_rejected():
    url, kind = classify_clipboard_text("https://www.bilibili.com/video/BV1GJ411x7h7\n第二行")
    assert url == ""
    assert kind == "none"


def test_too_long_text_rejected():
    url, kind = classify_clipboard_text("https://www.bilibili.com/video/BV1GJ411x7h7" + "x" * 600)
    assert url == ""
    assert kind == "none"


def test_non_bili_url_rejected():
    url, kind = classify_clipboard_text("https://example.com/watch?v=abc")
    assert url == ""
    assert kind == "none"


def test_empty_text_rejected():
    url, kind = classify_clipboard_text("   ")
    assert url == ""
    assert kind == "none"


import asyncio

import pytest

from bilidown.web.clipboard_watch import ClipboardWatcher


@pytest.mark.skipif(
    not ClipboardWatcher(on_link=lambda _u: None).available,
    reason="剪贴板监听仅支持 Windows",
)
async def test_watcher_lifecycle_reads_immediately(monkeypatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        "bilidown.web.clipboard_watch.read_clipboard_text",
        lambda: "https://www.bilibili.com/video/BV1GJ411x7h7",
    )
    w = ClipboardWatcher(on_link=seen.append, interval=0.05)
    assert w.running is False
    await w.start()
    assert w.running is True
    await asyncio.sleep(0.2)
    await w.stop()
    assert w.running is False
    assert seen == ["https://www.bilibili.com/video/BV1GJ411x7h7"]


async def test_watcher_start_unavailable_platform(monkeypatch) -> None:
    w = ClipboardWatcher(on_link=lambda _u: None)
    monkeypatch.setattr(type(w), "available", property(lambda self: False))
    await w.start()
    assert w.running is False
