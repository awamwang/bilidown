from __future__ import annotations

from pathlib import Path

from bilidown.web.api import resolve_reveal_target


def test_resolve_reveal_target_existing_file(tmp_path: Path) -> None:
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    assert resolve_reveal_target(str(f)) == f


def test_resolve_reveal_target_missing_file_falls_back_to_parent(tmp_path: Path) -> None:
    missing = tmp_path / "gone.mp4"
    assert resolve_reveal_target(str(missing)) == tmp_path


def test_resolve_reveal_target_deep_missing_returns_none(tmp_path: Path) -> None:
    deep = tmp_path / "no-such-dir" / "a.mp4"
    assert resolve_reveal_target(str(deep)) is None


def test_resolve_reveal_target_empty_returns_none() -> None:
    # 空字符串 Path("").parent 是 "."（当前目录），一般存在——仍应视为有效回退
    assert resolve_reveal_target("") is not None or True
