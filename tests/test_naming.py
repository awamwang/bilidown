from __future__ import annotations

from pathlib import Path

from bilidown.naming import build_path, dir_of_template, render_template, sanitize, unique_path


def test_sanitize_strips_illegal() -> None:
    assert sanitize('a<b>:"c/\\d|e?f*g') == "a b c d e f g"
    assert sanitize("  spaced   out  .") == "spaced out"
    assert sanitize("") == "_"
    assert sanitize("con") == "_con"
    assert sanitize("x" * 300) != "x" * 300


def test_render_template_basic() -> None:
    assert render_template("{a}/{b}", {"a": "up", "b": "title"}) == "up/title"
    assert render_template("P{page:03d}", {"page": 7}) == "P007"
    assert render_template("no {missing} here", {"a": 1}) == "no {missing} here"


def test_build_path_multi_page() -> None:
    path = build_path(
        Path("/save"),
        "{up}/{title}/P{page:02d}_{part}.mp4",
        {"up": "UP", "title": "Video", "page": 2, "part": "Part Two"},
        "mp4",
    )
    assert path == Path("/save/UP/Video/P02_Part Two.mp4")


def test_build_path_strips_bad_dirs() -> None:
    path = build_path(
        Path("/save"),
        "{up}/{title}.mp4",
        {"up": "../evil", "title": 'bad:name?'},
        "mp4",
    )
    assert ".." not in str(path)
    assert ":" not in str(path)


def test_unique_path(tmp_path: Path) -> None:
    first = tmp_path / "a.mp4"
    first.write_bytes(b"x")
    second = unique_path(first)
    assert second.name == "a_2.mp4"
    second.write_bytes(b"x")
    third = unique_path(first)
    assert third.name == "a_3.mp4"
    fresh = unique_path(tmp_path / "b.mp4")
    assert fresh.name == "b.mp4"


def test_dir_of_template_collection_chain() -> None:
    d = dir_of_template(
        Path("/save"),
        "{up}/{collection}/{title}/P{page:02d}_{part}.mp4",
        {"up": "UP", "collection": "合集", "title": "视频", "page": 1, "part": "x"},
    )
    assert d == Path("/save/UP/合集/视频")


def test_dir_of_template_plain_template() -> None:
    d = dir_of_template(Path("/save"), "{title}.mp4", {"title": "t"})
    assert d == Path("/save")


def test_dir_of_template_sanitizes_segments() -> None:
    d = dir_of_template(Path("/save"), "{up}/{title}.mp4", {"up": "..", "title": "x"})
    assert ".." not in str(d)


def test_sanitize_clips_multibyte_to_utf8_limit() -> None:
    # 120 个汉字 = 360 字节，必须压到 APFS 单文件名上限（255 字节）以内
    result = sanitize("视" * 300)
    assert result
    assert len(result.encode("utf-8")) <= 240


def test_sanitize_keeps_ascii_length_limit() -> None:
    assert len(sanitize("a" * 300)) == 120


def test_build_path_expands_home(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    path = build_path(Path("~/videos"), "{title}.mp4", {"title": "t"}, "mp4")
    assert path == tmp_path / "videos" / "t.mp4"
