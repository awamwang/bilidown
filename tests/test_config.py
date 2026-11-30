from __future__ import annotations

import sys
from pathlib import Path

import pytest

from bilidown.config import default_data_dir, default_save_dir, expand_path


def test_expand_path_tilde(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    assert expand_path("~/a/b") == tmp_path / "a" / "b"


def test_expand_path_env_var(monkeypatch) -> None:
    monkeypatch.setenv("BILIDOWN_TEST_DIR", "/tmp/bilidown-xyz")
    assert expand_path("$BILIDOWN_TEST_DIR/a") == Path("/tmp/bilidown-xyz/a")


def test_expand_path_plain() -> None:
    assert expand_path("/data/videos") == Path("/data/videos")


def test_default_data_dir_respects_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BILIDOWN_HOME", str(tmp_path / "home"))
    assert default_data_dir() == tmp_path / "home"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS 专用路径")
def test_default_data_dir_macos_standard(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("BILIDOWN_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    expected = tmp_path / "Library" / "Application Support" / "BiliDown"
    assert default_data_dir() == expected


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS 专用路径")
def test_default_data_dir_macos_legacy_fallback(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("BILIDOWN_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".bilidown").mkdir()
    # 旧数据存在且标准目录不存在时，继续沿用旧目录
    assert default_data_dir() == tmp_path / ".bilidown"


def test_default_save_dir_under_downloads() -> None:
    assert Path(default_save_dir()) == Path.home() / "Downloads" / "BiliDown"
