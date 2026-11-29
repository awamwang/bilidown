from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def default_data_dir() -> Path:
    env = os.environ.get("BILIDOWN_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "BiliDown"
    return Path.home() / ".bilidown"


def default_save_dir() -> str:
    home = Path.home()
    downloads = home / "Downloads"
    if downloads.is_dir():
        return str(downloads / "BiliDown")
    return str(home / "Downloads" / "BiliDown")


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
