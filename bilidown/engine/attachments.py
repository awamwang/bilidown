from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..bili.client import BiliClient
from ..config import Settings

DANMAKU_SEG_URL = "https://api.bilibili.com/x/v2/dm/web/seg.so"
PLAYER_V2_URL = "https://api.bilibili.com/x/player/wbi/v2"

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Scroll,Microsoft YaHei,{font},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,10,10,10,1
Style: Top,Microsoft YaHei,{font},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,8,10,10,10,1
Style: Bottom,Microsoft YaHei,{font},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


@dataclass
class DanmakuItem:
    time: float
    mode: int
    font_size: int
    color: int
    text: str


@dataclass
class SubtitleTrack:
    lan: str
    lan_doc: str
    url: str


def _ass_time(sec: float) -> str:
    if sec < 0:
        sec = 0.0
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _srt_time(sec: float) -> str:
    if sec < 0:
        sec = 0.0
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    ms = int(round((sec - int(sec)) * 1000))
    return f"{h:02d}:{m:02d}:{int(s):02d},{ms:03d}"


def _ass_color(color: int) -> str:
    r = (color >> 16) & 255
    g = (color >> 8) & 255
    b = color & 255
    return f"&H00{b:02X}{g:02X}{r:02X}"


def _ass_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _text_width(text: str, font_size: int) -> int:
    width = 0
    for ch in text:
        width += font_size if ord(ch) > 0x2E7F else int(font_size * 0.55)
    return width


def parse_danmaku_xml(data: bytes) -> list[DanmakuItem]:
    root = ET.fromstring(data)
    items: list[DanmakuItem] = []
    for node in root.iter("d"):
        parts = str(node.get("p") or "").split(",")
        if len(parts) < 5:
            continue
        text = (node.text or "").strip()
        if not text:
            continue
        try:
            items.append(
                DanmakuItem(
                    time=float(parts[0]),
                    mode=int(parts[1]),
                    font_size=int(parts[2]),
                    color=int(parts[3]),
                    text=text,
                )
            )
        except ValueError:
            continue
    return items


def danmaku_to_ass(
    items: list[DanmakuItem],
    width: int = 1920,
    height: int = 1080,
    font: int = 44,
    scroll_speed: float = 220.0,
    fixed_dur: float = 5.0,
    margin_v: int = 6,
) -> str:
    line_h = font + 6
    lanes = max(1, (height - 2 * margin_v) // line_h)
    scroll_free = [0.0] * lanes
    top_free = [0.0] * lanes
    bottom_free = [0.0] * lanes
    lines: list[str] = []
    for item in items:
        text = _ass_escape(item.text)
        size = item.font_size if item.font_size > 0 else font
        overrides = ""
        if item.color and item.color != 0xFFFFFF:
            overrides += f"\\c{_ass_color(item.color)}&"
        if size != font:
            overrides += f"\\fs{size}"
        mode = item.mode
        if mode in (4, 5):
            lane_pool = bottom_free if mode == 4 else top_free
            style = "Bottom" if mode == 4 else "Top"
            lane = min(range(lanes), key=lambda i: lane_pool[i])
            if lane_pool[lane] > item.time:
                lane = lane_pool.index(min(lane_pool))
                if lane_pool[lane] > item.time:
                    continue
            y = 0
            if mode == 5:
                y = margin_v + lane * line_h + size
            else:
                y = height - margin_v - lane * line_h - 6
            lane_pool[lane] = item.time + fixed_dur
            start = _ass_time(item.time)
            end = _ass_time(item.time + fixed_dur)
            pos = f"\\pos({width // 2},{y})"
            lines.append(
                f"Dialogue: 0,{start},{end},{style},,0,0,0,,{{{pos}{overrides}}}{text}"
            )
        elif mode in (1, 2, 3, 6):
            tw = _text_width(item.text, size)
            dur = max(6.0, min(16.0, (width + tw) / scroll_speed))
            lane = min(range(lanes), key=lambda i: scroll_free[i])
            if scroll_free[lane] > item.time:
                candidates = [i for i in range(lanes) if scroll_free[i] <= item.time]
                if not candidates:
                    lane = min(range(lanes), key=lambda i: scroll_free[i])
                else:
                    lane = min(candidates, key=lambda i: scroll_free[i])
            y = margin_v + lane * line_h + size
            scroll_free[lane] = item.time + dur
            x2 = -tw
            start = _ass_time(item.time)
            end = _ass_time(item.time + dur)
            move = f"\\move({width},{y},{x2},{y})"
            lines.append(
                f"Dialogue: 0,{start},{end},Scroll,,0,0,0,,{{{move}{overrides}}}{text}"
            )
    header = ASS_HEADER.format(width=width, height=height, font=font)
    return header + "\n".join(lines) + "\n"


def json_to_srt(body: list[dict[str, Any]]) -> str:
    entries = []
    for raw in body:
        try:
            start = float(raw.get("from") or 0.0)
            end = float(raw.get("to") or 0.0)
        except (TypeError, ValueError):
            continue
        content = str(raw.get("content") or "").strip()
        if not content:
            continue
        entries.append((start, end, content))
    entries.sort(key=lambda e: e[0])
    chunks: list[str] = []
    for idx, (start, end, content) in enumerate(entries, start=1):
        chunks.append(
            f"{idx}\n{_srt_time(start)} --> {_srt_time(end)}\n{content}\n"
        )
    return "\n".join(chunks)


def _read_varint(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7
    return value, pos


def parse_dm_seg(data: bytes) -> list[DanmakuItem]:
    items: list[DanmakuItem] = []
    pos = 0
    while pos < len(data):
        tag, pos = _read_varint(data, pos)
        field, wire = tag >> 3, tag & 7
        if field == 1 and wire == 2:
            length, pos = _read_varint(data, pos)
            elem = data[pos : pos + length]
            pos += length
            item = _parse_dm_elem(elem)
            if item:
                items.append(item)
        elif wire == 0:
            _, pos = _read_varint(data, pos)
        elif wire == 1:
            pos += 8
        elif wire == 2:
            length, pos = _read_varint(data, pos)
            pos += length
        elif wire == 5:
            pos += 4
        else:
            break
    return items


def _parse_dm_elem(elem: bytes) -> Optional[DanmakuItem]:
    progress = 0
    mode = 1
    font_size = 25
    color = 0xFFFFFF
    ctime = 0
    row_id = 0
    content = ""
    pos = 0
    while pos < len(elem):
        tag, pos = _read_varint(elem, pos)
        field, wire = tag >> 3, tag & 7
        if wire == 0:
            value, pos = _read_varint(elem, pos)
        elif wire == 2:
            length, pos = _read_varint(elem, pos)
            value = elem[pos : pos + length]
            pos += length
        elif wire == 5:
            value = int.from_bytes(elem[pos : pos + 4], "little")
            pos += 4
        elif wire == 1:
            value = int.from_bytes(elem[pos : pos + 8], "little")
            pos += 8
        else:
            return None
        if field == 2 and wire == 0:
            progress = value
        elif field == 3 and wire == 0:
            mode = value
        elif field == 4 and wire == 0:
            font_size = value
        elif field == 5 and wire == 0:
            color = value
        elif field == 8 and wire == 0:
            ctime = value
        elif field == 1 and wire == 0:
            row_id = value
        elif field == 7 and wire == 2:
            content = bytes(value).decode("utf-8", "replace")
    if not content:
        return None
    return DanmakuItem(
        time=progress / 1000.0,
        mode=mode,
        font_size=font_size,
        color=color,
        text=content,
    )


def items_to_xml(items: list[DanmakuItem]) -> bytes:
    parts = ['<?xml version="1.0" encoding="UTF-8"?><i>']
    for idx, item in enumerate(items, start=1):
        text = (
            item.text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        p = f"{item.time:.2f},{item.mode},{item.font_size},{item.color},0,0,0,{idx}"
        parts.append(f'<d p="{p}">{text}</d>')
    parts.append("</i>")
    return "".join(parts).encode("utf-8")


async def fetch_danmaku(
    client: BiliClient, cid: int, duration_s: int = 0
) -> list[DanmakuItem]:
    if duration_s > 0:
        segments = max(1, min(200, (int(duration_s) + 359) // 360))
    else:
        segments = 1
    items: list[DanmakuItem] = []
    for index in range(1, segments + 1):
        raw = await client.signed_get_raw(
            DANMAKU_SEG_URL,
            {"type": 1, "oid": cid, "segment_index": index},
        )
        items.extend(parse_dm_seg(raw))
    return items


async def fetch_subtitle_tracks(
    client: BiliClient, bvid: str, cid: int
) -> list[SubtitleTrack]:
    data = await client.api_get(PLAYER_V2_URL, {"bvid": bvid, "cid": cid}, signed=True)
    raw_tracks = ((data.get("subtitle") or {}).get("subtitles")) or []
    tracks: list[SubtitleTrack] = []
    for raw in raw_tracks:
        url = str(raw.get("subtitle_url") or "")
        if url.startswith("//"):
            url = "https:" + url
        if not url:
            continue
        tracks.append(
            SubtitleTrack(
                lan=str(raw.get("lan") or ""),
                lan_doc=str(raw.get("lan_doc") or ""),
                url=url,
            )
        )
    return tracks


async def download_subtitle_json(
    client: BiliClient, url: str, settings: Settings
) -> list[dict[str, Any]]:
    session = await client.session()
    headers = await client.cdn_headers()
    async with session.get(
        url, headers=headers, proxy=settings.proxy or None
    ) as resp:
        if resp.status != 200:
            return []
        payload = await resp.json(content_type=None)
    if not isinstance(payload, dict):
        return []
    body = payload.get("body")
    if not isinstance(body, list):
        return []
    return [x for x in body if isinstance(x, dict)]


async def save_cover(
    client: BiliClient, url: str, dest: Path, settings: Settings
) -> bool:
    if not url:
        return False
    session = await client.session()
    headers = await client.cdn_headers()
    async with session.get(
        url, headers=headers, proxy=settings.proxy or None
    ) as resp:
        if resp.status != 200:
            return False
        data = await resp.read()
    if not data:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return True


async def attach_extras(
    client: BiliClient,
    settings: Settings,
    task: Any,
    row: Any,
    final: Path,
) -> dict[str, int]:
    saved = {"cover": 0, "danmaku": 0, "danmaku_xml": 0, "subtitle": 0}
    if getattr(task, "attach_cover", False) and task.cover:
        try:
            if await save_cover(client, task.cover, final.with_suffix(".jpg"), settings):
                saved["cover"] = 1
        except Exception:
            pass
    if getattr(task, "attach_danmaku", False) and row.cid:
        try:
            items = await fetch_danmaku(
                client, row.cid, int(getattr(row, "duration", 0) or 0)
            )
            if items:
                final.with_suffix(".ass").write_text(
                    danmaku_to_ass(items), encoding="utf-8"
                )
                saved["danmaku"] = 1
            if settings.keep_danmaku_xml and items:
                final.with_suffix(".xml").write_bytes(items_to_xml(items))
                saved["danmaku_xml"] = 1
        except Exception:
            pass
    if getattr(task, "attach_subtitle", False) and row.bvid and row.cid:
        try:
            tracks = await fetch_subtitle_tracks(client, row.bvid, row.cid)
            for track in tracks:
                body = await download_subtitle_json(client, track.url, settings)
                if not body:
                    continue
                suffix = f".{track.lan}.srt" if track.lan else ".srt"
                final.with_suffix(suffix).write_text(
                    json_to_srt(body), encoding="utf-8"
                )
                saved["subtitle"] += 1
        except Exception:
            pass
    return saved
