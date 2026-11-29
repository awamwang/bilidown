from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .client import BiliClient
from .errors import BiliError

PLAYURL_URL = "https://api.bilibili.com/x/player/playurl"
BANGUMI_PLAYURL_URL = "https://api.bilibili.com/pgc/player/web/playurl"

QUALITY_NAMES: dict[int, str] = {
    127: "8K",
    126: "Dolby Vision",
    125: "HDR",
    120: "4K",
    116: "1080P60",
    112: "1080P+",
    80: "1080P",
    74: "720P60",
    64: "720P",
    32: "480P",
    16: "360P",
}

QUALITY_ORDER = [127, 126, 125, 120, 116, 112, 80, 74, 64, 32, 16]

DOLBY_AUDIO_ID = 30250


def quality_name(qn: int) -> str:
    return QUALITY_NAMES.get(qn, str(qn))


@dataclass
class DashStream:
    base_url: str
    backup_urls: list[str] = field(default_factory=list)
    codecs: str = ""
    bandwidth: int = 0
    stream_id: int = 0

    @property
    def urls(self) -> list[str]:
        return [self.base_url] + list(self.backup_urls)


@dataclass
class DashResult:
    quality: int
    quality_label: str
    duration_s: int
    video: DashStream
    audio: Optional[DashStream]
    accept_quality: list[int] = field(default_factory=list)
    is_single_file: bool = False


def parse_target_qn(preferred: str) -> int:
    label = (preferred or "max").strip().lower()
    if label in ("max", "best", "最高", ""):
        return 127
    for qn, name in QUALITY_NAMES.items():
        if label == str(qn) or label == name.lower():
            return qn
    alias = {
        "8k": 127, "dolby": 126, "杜比": 126, "hdr": 125, "4k": 120,
        "1080p60": 116, "1080p+": 112, "1080p": 80, "720p60": 74,
        "720p": 64, "480p": 32, "360p": 16,
    }
    return alias.get(label, 127)


def _parse_stream(raw: dict[str, Any]) -> DashStream:
    return DashStream(
        base_url=str(raw.get("baseUrl") or raw.get("base_url") or ""),
        backup_urls=[str(u) for u in (raw.get("backupUrl") or raw.get("backup_url") or [])],
        codecs=str(raw.get("codecs") or ""),
        bandwidth=int(raw.get("bandwidth") or 0),
        stream_id=int(raw.get("id") or 0),
    )


def _pick_video_stream(streams: list[DashStream], codec: str) -> DashStream:
    if not streams:
        raise BiliError(-1, "no video stream")
    prefix = {"avc": "avc", "hevc": "hev", "av1": "av01"}.get(codec, "avc")
    preferred = [s for s in streams if s.codecs.lower().startswith(prefix)]
    pool = preferred or streams
    return max(pool, key=lambda s: (s.stream_id, s.bandwidth))


def _pick_audio_stream(
    streams: list[DashStream], preference: str = "best"
) -> Optional[DashStream]:
    if not streams:
        return None
    if preference == "dolby":
        dolby = [s for s in streams if s.stream_id == DOLBY_AUDIO_ID]
        if dolby:
            return dolby[0]
    non_dolby = [s for s in streams if s.stream_id != DOLBY_AUDIO_ID]
    pool = non_dolby or streams
    return max(pool, key=lambda s: (s.bandwidth, s.stream_id))


async def fetch_playurl(
    client: BiliClient,
    bvid: str,
    cid: int,
    target_qn: int = 127,
    codec: str = "avc",
    audio_preference: str = "best",
) -> DashResult:
    params = {
        "bvid": bvid,
        "cid": cid,
        "qn": target_qn,
        "fnval": 16,
        "fnver": 0,
        "fourk": 1,
    }
    data = await client.api_get(PLAYURL_URL, params)
    return _parse_playurl(data, target_qn, codec, audio_preference)


async def fetch_bangumi_playurl(
    client: BiliClient,
    cid: int,
    ep_id: int,
    target_qn: int = 127,
    codec: str = "avc",
    audio_preference: str = "best",
) -> DashResult:
    params = {
        "cid": cid,
        "ep_id": ep_id,
        "qn": target_qn,
        "fnval": 16,
        "fnver": 0,
        "fourk": 1,
    }
    data = await client.api_get(BANGUMI_PLAYURL_URL, params)
    return _parse_playurl(data, target_qn, codec, audio_preference)


def _parse_playurl(
    data: dict[str, Any],
    target_qn: int,
    codec: str,
    audio_preference: str,
) -> DashResult:
    accept = [int(q) for q in (data.get("accept_quality") or [])]
    dash = data.get("dash")
    if dash:
        duration = int(dash.get("duration") or 0)
        video_raw = dash.get("video") or []
        audio_raw = dash.get("audio") or []
        video = _pick_video_stream([_parse_stream(v) for v in video_raw], codec)
        audio = _pick_audio_stream(
            [_parse_stream(a) for a in audio_raw], audio_preference
        )
        actual_qn = int(data.get("quality") or video.stream_id or 0)
        return DashResult(
            quality=actual_qn,
            quality_label=quality_name(actual_qn),
            duration_s=duration,
            video=video,
            audio=audio,
            accept_quality=accept,
        )
    durl = data.get("durl")
    if durl:
        first = durl[0]
        size = sum(int(u.get("size") or 0) for u in durl)
        url = str(first.get("url") or "")
        if not url:
            raise BiliError(-1, "empty durl")
        actual_qn = int(data.get("quality") or 0)
        return DashResult(
            quality=actual_qn,
            quality_label=quality_name(actual_qn),
            duration_s=int(data.get("timelength") or 0) // 1000,
            video=DashStream(
                base_url=url,
                backup_urls=[str(u) for u in (first.get("backup_url") or [])],
                bandwidth=0,
            ),
            audio=None,
            accept_quality=accept,
            is_single_file=True,
        )
    raise BiliError(-1, "no dash and no durl in playurl response")
