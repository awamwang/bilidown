from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

import aiohttp

from .client import BiliClient
from .errors import BiliError

VIEW_URL = "https://api.bilibili.com/x/web-interface/view"

BVID_RE = re.compile(r"(BV[0-9A-Za-z]{10})")
AVID_RE = re.compile(r"\bav(\d+)\b", re.IGNORECASE)


@dataclass
class VideoPage:
    cid: int
    page: int
    part: str
    duration: int


@dataclass
class VideoInfo:
    bvid: str
    aid: int
    title: str
    pic: str
    up_name: str
    up_mid: int
    duration: int
    pages: list[VideoPage] = field(default_factory=list)
    ugc_season_id: int = 0
    ugc_season_title: str = ""

    def page_by_number(self, number: int) -> VideoPage:
        for p in self.pages:
            if p.page == number:
                return p
        if self.pages:
            return self.pages[0]
        raise BiliError(-1, f"page {number} not found")


def _to_pages(raw: list[dict[str, Any]]) -> list[VideoPage]:
    pages: list[VideoPage] = []
    for item in raw:
        pages.append(
            VideoPage(
                cid=int(item.get("cid") or 0),
                page=int(item.get("page") or 0),
                part=str(item.get("part") or ""),
                duration=int(item.get("duration") or 0),
            )
        )
    return pages


async def fetch_video(client: BiliClient, bvid: str) -> VideoInfo:
    data = await client.api_get(VIEW_URL, {"bvid": bvid})
    return _parse_view(data)


async def fetch_video_by_aid(client: BiliClient, aid: int) -> VideoInfo:
    data = await client.api_get(VIEW_URL, {"aid": aid})
    return _parse_view(data)


def _parse_view(data: dict[str, Any]) -> VideoInfo:
    bvid = str(data.get("bvid") or "")
    if not bvid:
        raise BiliError(-1, "view response missing bvid")
    owner = data.get("owner") or {}
    raw_pages = data.get("pages") or []
    if not raw_pages:
        raw_pages = [
            {
                "cid": data.get("cid"),
                "page": 1,
                "part": data.get("title") or bvid,
                "duration": data.get("duration") or 0,
            }
        ]
    ugc_season = data.get("ugc_season") or {}
    return VideoInfo(
        bvid=bvid,
        aid=int(data.get("aid") or 0),
        title=str(data.get("title") or bvid),
        pic=str(data.get("pic") or ""),
        up_name=str(owner.get("name") or ""),
        up_mid=int(owner.get("mid") or 0),
        duration=int(data.get("duration") or 0),
        pages=_to_pages(raw_pages),
        ugc_season_id=int(ugc_season.get("id") or 0),
        ugc_season_title=str(ugc_season.get("title") or ""),
    )


async def resolve_redirect(url: str, proxy: str = "") -> str:
    proxy_arg = proxy or None
    async with aiohttp.ClientSession(
        headers={"User-Agent": "Mozilla/5.0"}, trust_env=True
    ) as session:
        async with session.get(
            url, allow_redirects=True, proxy=proxy_arg
        ) as resp:
            return str(resp.url)


@dataclass
class ParsedLink:
    kind: str
    bvid: str = ""
    aid: int = 0
    page: int = 0
    season_id: int = 0
    episode_id: int = 0
    mid: int = 0
    media_id: int = 0

    def describe(self) -> str:
        if self.kind == "video":
            return f"video {self.bvid or self.aid}" + (
                f" p{self.page}" if self.page else ""
            )
        if self.kind == "bangumi":
            return f"bangumi ss{self.season_id} ep{self.episode_id}"
        if self.kind == "space":
            return f"space uid={self.mid}"
        if self.kind == "favlist":
            return f"favlist media_id={self.media_id} uid={self.mid}"
        if self.kind == "collection":
            return f"collection season_id={self.season_id} mid={self.mid}"
        return self.kind


PAGE_PARAM_RE = re.compile(r"[?&]p=(\d+)")


def parse_url(url: str) -> ParsedLink:
    text = url.strip()
    if "b23.tv" in text:
        return ParsedLink(kind="short", )
    if "/bangumi/play/" in text or "/cheese/play/" in text:
        link = ParsedLink(kind="bangumi")
        m = re.search(r"season_id=(\d+)", text)
        if m:
            link.season_id = int(m.group(1))
        sm = re.search(r"/ss(\d+)", text)
        if sm:
            link.season_id = int(sm.group(1))
        em = re.search(r"/ep(\d+)", text)
        if em:
            link.episode_id = int(em.group(1))
        return link
    if "/favlist" in text or "/medialist" in text:
        link = ParsedLink(kind="favlist")
        fm = re.search(r"fid=(\d+)", text)
        um = re.search(r"mid=(\d+)", text)
        if fm:
            link.media_id = int(fm.group(1))
        elif um:
            link.media_id = int(um.group(1))
        if um:
            link.mid = int(um.group(1))
        return link
    if "/collectiondetail" in text or "/seriesdetail" in text or "/lists/" in text:
        link = ParsedLink(kind="collection")
        sm = (
            re.search(r"[?&]sid=(\d+)", text)
            or re.search(r"season_id=(\d+)", text)
            or re.search(r"/lists/(\d+)", text)
        )
        um = re.search(r"/space(?:\.bilibili\.com)?/(\d+)", text)
        if sm:
            link.season_id = int(sm.group(1))
        if um:
            link.mid = int(um.group(1))
        return link
    m = re.search(r"season_id=(\d+)", text)
    if m:
        return ParsedLink(kind="bangumi", season_id=int(m.group(1)))
    if "/space.bilibili.com" in text or "/space/" in text:
        link = ParsedLink(kind="space")
        um = re.search(r"/space(?:\.bilibili\.com)?/(\d+)", text)
        if um:
            link.mid = int(um.group(1))
        return link
    bm = BVID_RE.search(text)
    if bm:
        link = ParsedLink(kind="video", bvid=bm.group(1))
        pm = PAGE_PARAM_RE.search(text)
        if pm:
            link.page = int(pm.group(1))
        return link
    am = AVID_RE.search(text)
    if am:
        link = ParsedLink(kind="video", aid=int(am.group(1)))
        pm = PAGE_PARAM_RE.search(text)
        if pm:
            link.page = int(pm.group(1))
        return link
    return ParsedLink(kind="unknown")
