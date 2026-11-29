from __future__ import annotations

from dataclasses import dataclass

from .client import BiliClient

SEASONS_LIST_URL = "https://api.bilibili.com/x/polymer/web-space/seasons_series_list"
SEASON_DETAIL_URL = "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list"
BANGUMI_SEASON_URL = "https://api.bilibili.com/pgc/view/web/season"
BANGUMI_EP_URL = "https://api.bilibili.com/pgc/view/web/season"


@dataclass
class SeasonSummary:
    season_id: int
    title: str
    count: int


@dataclass
class SeasonItem:
    bvid: str
    title: str
    pic: str = ""
    duration: int = 0


@dataclass
class Episode:
    ep_id: int
    cid: int
    title: str
    long_title: str
    index: int
    duration: int = 0
    bvid: str = ""


@dataclass
class SeasonInfo:
    season_id: int
    title: str
    cover: str
    up_name: str
    up_mid: int
    episodes: list[Episode]


async def seasons_of_up(
    client: BiliClient, mid: int, page_num: int = 1, page_size: int = 30
) -> list[SeasonSummary]:
    params = {"mid": mid, "page_num": page_num, "page_size": page_size}
    data = await client.api_get(SEASONS_LIST_URL, params, signed=True)
    seasons: list[SeasonSummary] = []
    for raw in data.get("seasons_list") or []:
        meta = raw.get("meta") or {}
        seasons.append(
            SeasonSummary(
                season_id=int(meta.get("season_id") or 0),
                title=str(meta.get("name") or ""),
                count=int(raw.get("page", {}).get("total") or 0),
            )
        )
    return seasons


async def season_archives(
    client: BiliClient, season_id: int, mid: int, page_num: int = 1, page_size: int = 30
) -> tuple[list[SeasonItem], int]:
    params = {
        "season_id": season_id,
        "mid": mid,
        "page_num": page_num,
        "page_size": page_size,
    }
    data = await client.api_get(SEASON_DETAIL_URL, params, signed=True)
    items: list[SeasonItem] = []
    for raw in data.get("archives") or []:
        items.append(
            SeasonItem(
                bvid=str(raw.get("bvid") or ""),
                title=str(raw.get("title") or ""),
                pic=str(raw.get("pic") or ""),
                duration=int(raw.get("duration") or 0),
            )
        )
    total = int(data.get("page", {}).get("total") or 0)
    return items, total


async def fetch_season(
    client: BiliClient, season_id: int = 0, ep_id: int = 0
) -> SeasonInfo:
    params: dict[str, int] = {}
    if season_id:
        params["season_id"] = season_id
    if ep_id:
        params["ep_id"] = ep_id
    data = await client.api_get(BANGUMI_SEASON_URL, params, signed=False)
    return _parse_season(data, season_id or int(data.get("season_id") or 0))


def _parse_season(data: dict, fallback_season_id: int) -> SeasonInfo:
    up_info = data.get("up_info") or {}
    episodes: list[Episode] = []
    for idx, raw in enumerate(data.get("episodes") or [], start=1):
        cid = int(raw.get("cid") or 0)
        if not cid:
            continue
        index_raw = raw.get("index", "")
        try:
            index = int(str(index_raw).split(".")[0]) if str(index_raw) else idx
        except ValueError:
            index = idx
        episodes.append(
            Episode(
                ep_id=int(raw.get("id") or 0),
                cid=cid,
                title=str(raw.get("title") or ""),
                long_title=str(raw.get("long_title") or raw.get("title") or ""),
                index=index,
                duration=int(raw.get("duration") or 0),
                bvid=str(raw.get("bvid") or ""),
            )
        )
    return SeasonInfo(
        season_id=fallback_season_id,
        title=str(data.get("title") or ""),
        cover=str(data.get("cover") or ""),
        up_name=str(up_info.get("uname") or ""),
        up_mid=int(up_info.get("mid") or 0),
        episodes=episodes,
    )
