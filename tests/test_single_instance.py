from __future__ import annotations

import os
from pathlib import Path

from bilidown.single_instance import (
    INFO_NAME,
    SingleInstance,
    activate_existing,
    read_instance_info,
)


def test_second_instance_cannot_acquire(tmp_path: Path) -> None:
    first = SingleInstance(tmp_path)
    assert first.acquire() is True
    try:
        second = SingleInstance(tmp_path)
        assert second.acquire() is False
        assert second.acquired is False
    finally:
        first.release()


def test_lock_released_on_release(tmp_path: Path) -> None:
    first = SingleInstance(tmp_path)
    assert first.acquire() is True
    first.release()

    again = SingleInstance(tmp_path)
    assert again.acquire() is True
    again.release()


def test_release_is_idempotent(tmp_path: Path) -> None:
    guard = SingleInstance(tmp_path)
    assert guard.acquire() is True
    guard.release()
    guard.release()  # 不应抛异常


def test_publish_writes_info_and_release_removes_it(tmp_path: Path) -> None:
    guard = SingleInstance(tmp_path)
    assert guard.acquire() is True
    guard.publish(18099)

    info = read_instance_info(tmp_path)
    assert info == {"pid": os.getpid(), "port": 18099, "headless": False}
    assert (tmp_path / INFO_NAME).is_file()

    guard.release()
    assert read_instance_info(tmp_path) == {}


def test_publish_records_headless(tmp_path: Path) -> None:
    guard = SingleInstance(tmp_path)
    assert guard.acquire() is True
    guard.publish(18099, headless=True)
    assert read_instance_info(tmp_path)["headless"] is True
    guard.release()


def test_publish_ignored_without_lock(tmp_path: Path) -> None:
    guard = SingleInstance(tmp_path)
    guard.publish(18099)
    assert read_instance_info(tmp_path) == {}


def test_read_info_tolerates_garbage(tmp_path: Path) -> None:
    (tmp_path / INFO_NAME).write_text("not json", encoding="utf-8")
    assert read_instance_info(tmp_path) == {}

    (tmp_path / INFO_NAME).write_text('{"pid": 0, "port": -1}', encoding="utf-8")
    assert read_instance_info(tmp_path) == {}

    (tmp_path / INFO_NAME).write_text('["x"]', encoding="utf-8")
    assert read_instance_info(tmp_path) == {}


def test_activate_existing_without_info_is_noop(tmp_path: Path) -> None:
    assert activate_existing(tmp_path) is False


def test_activate_existing_rejects_default_ports(tmp_path: Path) -> None:
    (tmp_path / INFO_NAME).write_text('{"pid": 999999, "port": 443}', encoding="utf-8")
    assert activate_existing(tmp_path) is False


def test_activate_existing_skips_browser_for_headless(tmp_path: Path) -> None:
    (tmp_path / INFO_NAME).write_text(
        '{"pid": 999999, "port": 18099, "headless": true}', encoding="utf-8"
    )
    assert activate_existing(tmp_path) is False
