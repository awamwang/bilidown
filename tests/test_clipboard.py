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
