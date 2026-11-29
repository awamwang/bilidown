from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .client import BiliClient
from .errors import BiliError

UPLOADS_URL = "https://api.bilibili.com/x/space/wbi/arc/search"


@dataclass
class UploadItem:
    bvid: str
    title: str
    pic: str = ""
    created: int = 0
    length: str = ""
    play: int = 0


def _require_login(client: BiliClient) -> None:
    if not (client.nav and client.nav.is_login):
        raise BiliError(-101, "登录后才能查看UP主投稿")


async def uploads(
    client: BiliClient, mid: int, pn: int = 1, ps: int = 30
) -> tuple[list[UploadItem], int]:
    _require_login(client)
    params = {
        "mid": mid,
        "pn": pn,
        "ps": ps,
        "tid": 0,
        "keyword": "",
        "order": "pubdate",
        "platform": "web",
        "web_location": "1550101",
    }
    data = await client.api_get(UPLOADS_URL, params, signed=True)
    items: list[UploadItem] = []
    for raw in data.get("list", {}).get("vlist") or []:
        items.append(
            UploadItem(
                bvid=str(raw.get("bvid") or ""),
                title=str(raw.get("title") or ""),
                pic=str(raw.get("pic") or ""),
                created=int(raw.get("created") or 0),
                length=str(raw.get("length") or ""),
                play=int(raw.get("play") or 0),
            )
        )
    total = int(data.get("page", {}).get("count") or 0)
    return items, total
