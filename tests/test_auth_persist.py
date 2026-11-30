from __future__ import annotations

import json
from pathlib import Path

from bilidown.bili.client import BiliClient


def make_client(tmp_path: Path) -> BiliClient:
    return BiliClient(data_dir=tmp_path)


def test_save_load_roundtrip_keeps_profile(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    c.cookies = {"SESSDATA": "abc", "bili_jct": "xyz"}
    c.profile = {"uname": "测试用户", "mid": 42, "vip": True}
    c.save_cookies()

    c2 = make_client(tmp_path)
    assert c2.cookies == {"SESSDATA": "abc", "bili_jct": "xyz"}
    assert c2.profile == {"uname": "测试用户", "mid": 42, "vip": True}


def test_load_legacy_plain_dict_format(tmp_path: Path) -> None:
    legacy = {"SESSDATA": "old", "DedeUserID": "1"}
    (tmp_path / "cookies.json").write_text(
        json.dumps(legacy, ensure_ascii=False), encoding="utf-8"
    )
    c = make_client(tmp_path)
    assert c.cookies == {"SESSDATA": "old", "DedeUserID": "1"}
    assert c.profile == {"uname": "", "mid": 0, "vip": False}
    # optimistic login keeps working on legacy files
    assert c.is_logged_in() is True


def test_clear_cookies_resets_profile(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    c.cookies = {"SESSDATA": "abc"}
    c.profile = {"uname": "u", "mid": 1, "vip": True}
    c.save_cookies()
    c.clear_cookies()
    assert c.cookies == {}
    assert c.profile == {"uname": "", "mid": 0, "vip": False}
    assert not (tmp_path / "cookies.json").exists()


def test_corrupt_cookie_file_falls_back_empty(tmp_path: Path) -> None:
    (tmp_path / "cookies.json").write_text("{not json", encoding="utf-8")
    c = make_client(tmp_path)
    assert c.cookies == {}
    assert c.profile == {"uname": "", "mid": 0, "vip": False}


def test_snapshot_falls_back_to_cached_profile(tmp_path: Path) -> None:
    from bilidown.web.hub import AuthStatus

    c = make_client(tmp_path)
    c.cookies = {"SESSDATA": "abc"}
    c.profile = {"uname": "缓存用户", "mid": 7, "vip": True}
    snapshot = AuthStatus(c).snapshot("zh_CN")
    assert snapshot["logged_in"] is True
    assert snapshot["uname"] == "缓存用户"
    assert snapshot["mid"] == 7
    assert snapshot["vip"] is True
    assert snapshot["guest_tip"] == ""


def test_snapshot_guest_has_no_profile_leak(tmp_path: Path) -> None:
    from bilidown.web.hub import AuthStatus

    c = make_client(tmp_path)
    snapshot = AuthStatus(c).snapshot("zh_CN")
    assert snapshot["logged_in"] is False
    assert snapshot["uname"] == ""
    assert snapshot["vip"] is False
    assert snapshot["guest_tip"] != ""
