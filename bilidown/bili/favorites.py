from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .client import BiliClient
from .errors import BiliError

FAV_FOLDERS_URL = "https://api.bilibili.com/x/v3/fav/folder/created/list-all"
FAV_LIST_URL = "https://api.bilibili.com/x/v3/fav/resource/list"


@dataclass
class FavFolder:
    id: int
    title: str
    media_count: int


@dataclass
class FavItem:
    bvid: str
    title: str
    pic: str = ""
    upper_name: str = ""
    duration: int = 0
    kind: int = 2
    fav_time: int = 0


async def fav_folders(client: BiliClient) -> list[FavFolder]:
    mid = client.nav.mid if client.nav and client.nav.is_login else 0
    if not mid:
        raise BiliError(-101, "登录后才能查看收藏夹")
    data = await client.api_get(FAV_FOLDERS_URL, {"up_mid": mid}, signed=True)
    folders: list[FavFolder] = []
    for raw in data.get("list") or []:
        folders.append(
            FavFolder(
                id=int(raw.get("id") or 0),
                title=str(raw.get("title") or ""),
                media_count=int(raw.get("media_count") or 0),
            )
        )
    return folders


async def fav_list(
    client: BiliClient, media_id: int, pn: int = 1, ps: int = 20
) -> tuple[list[FavItem], int]:
    params = {
        "media_id": media_id,
        "pn": pn,
        "ps": ps,
        "keyword": "",
        "order": "mtime",
        "type": 0,
        "tid": 0,
        "platform": "web",
    }
    data = await client.api_get(FAV_LIST_URL, params, signed=True)
    items: list[FavItem] = []
    for raw in data.get("medias") or []:
        upper = raw.get("upper") or {}
        items.append(
            FavItem(
                bvid=str(raw.get("bvid") or ""),
                title=str(raw.get("title") or ""),
                pic=str(raw.get("cover") or ""),
                upper_name=str(upper.get("name") or ""),
                duration=int(raw.get("duration") or 0),
                kind=int(raw.get("type") or 2),
                fav_time=int(raw.get("fav_time") or 0),
            )
        )
    return items, int(data.get("info", {}).get("media_count") or 0)
