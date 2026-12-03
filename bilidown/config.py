from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def expand_path(raw: str | Path) -> Path:
    """展开 ``~`` 与环境变量（``$HOME`` / ``%USERPROFILE%``），返回 Path。

    空输入返回当前目录；调用方应自行判断是否需要默认值。
    ``~`` 展开优先用 ``HOME``（Windows 上 ``Path.expanduser`` 只认 ``USERPROFILE``），
    未设置时回退 ``Path.expanduser``。
    """
    text = str(raw or "").strip()
    text = os.path.expandvars(text)
    norm = text.replace("\\", "/")
    home = os.environ.get("HOME")
    if home and (norm == "~" or norm.startswith("~/")):
        return Path(home, *[p for p in norm[2:].split("/") if p])
    return Path(text).expanduser()


def default_data_dir() -> Path:
    env = os.environ.get("BILIDOWN_HOME")
    if env:
        return expand_path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "BiliDown"
        return Path.home() / "AppData" / "Local" / "BiliDown"
    if sys.platform == "darwin":
        # macOS 规范位置；兼容旧版本写在 ~/.bilidown 的数据
        legacy = Path.home() / ".bilidown"
        standard = Path.home() / "Library" / "Application Support" / "BiliDown"
        if standard.exists() or not legacy.is_dir():
            return standard
        return legacy
    # Linux / 其它类 Unix 沿用原位置，避免破坏已有用户
    return Path.home() / ".bilidown"


def default_save_dir() -> str:
    return str(Path.home() / "Downloads" / "BiliDown")


@dataclass
class Settings:
    save_dir: str = default_save_dir()
    language: str = "zh_CN"
    concurrency: int = 3
    connections_per_file: int = 2
    retries: int = 5
    api_throttle_ms: int = 300
    preferred_quality: str = "max"
    video_codec: str = "avc"
    audio_track: str = "best"
    ffmpeg_path: str = ""
    proxy: str = ""
    cover: bool = True
    danmaku: bool = True
    keep_danmaku_xml: bool = False
    subtitle: bool = True
    audio_format: str = "m4a"
    naming_video: str = "{up}/{title}/P{page:02d}_{part}.mp4"
    naming_collection: str = "{up}/{collection}/{title}/P{page:02d}_{part}.mp4"
    naming_bangumi: str = "{season}/{ep_index:02d}_{ep_title}.mp4"
    check_updates: bool = True
    clipboard_monitor: bool = False

    @classmethod
    def known_keys(cls) -> set[str]:
        return {f.name for f in fields(cls)}

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> "Settings":
        known = cls.known_keys()
        data = {k: v for k, v in raw.items() if k in known}
        return cls(**data)

    @classmethod
    def load(cls, data_dir: Path) -> "Settings":
        path = data_dir / "settings.json"
        if not path.is_file():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        return cls.from_dict(raw)

    def save(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / "settings.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
