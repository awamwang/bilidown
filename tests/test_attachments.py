from __future__ import annotations

from bilidown.engine.attachments import (
    DanmakuItem,
    _ass_color,
    _ass_time,
    _read_varint,
    _srt_time,
    danmaku_to_ass,
    items_to_xml,
    json_to_srt,
    parse_danmaku_xml,
    parse_dm_seg,
)

SAMPLE_XML = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b"<i>"
    b'<d p="1.50,1,25,16777215,1660000000000000,0,abc,123">hello world</d>'
    b'<d p="3.00,4,30,16711680,1660000000000000,0,abc,124">bottom text</d>'
    b'<d p="5.00,5,25,16777215,1660000000000000,0,abc,125">top {pos} text</d>'
    b'<d p="bad,p"></d>'
    b'<d p="7.00,7,25,16777215,1660000000000000,0,abc,126">positioned</d>'
    b"<d>no attrs</d>"
    b"</i>"
)


def test_parse_danmaku_xml() -> None:
    items = parse_danmaku_xml(SAMPLE_XML)
    assert len(items) == 4
    assert items[0].time == 1.5
    assert items[0].mode == 1
    assert items[0].color == 16777215
    assert items[0].text == "hello world"
    assert items[1].mode == 4
    assert items[2].text == "top {pos} text"


def test_danmaku_to_ass_structure() -> None:
    items = parse_danmaku_xml(SAMPLE_XML)
    ass = danmaku_to_ass(items)
    assert "[Script Info]" in ass
    assert "PlayResX: 1920" in ass
    lines = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
    assert len(lines) == 3
    assert any(",Scroll,," in ln and "\\move(" in ln for ln in lines)
    assert any(",Bottom,," in ln and "\\pos(" in ln for ln in lines)
    assert any(",Top,," in ln for ln in lines)
    assert "hello world" in ass
    assert "(pos)" in ass
    assert "{pos}" not in ass
    red = [ln for ln in lines if "bottom text" in ln][0]
    assert "\\c&H000000FF&" in red


def test_danmaku_scroll_dedupe_lanes() -> None:
    items = [
        DanmakuItem(time=float(i) * 0.1, mode=1, font_size=25, color=16777215, text="x" * 10)
        for i in range(8)
    ]
    ass = danmaku_to_ass(items)
    lines = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
    assert len(lines) == 8
    ys = set()
    for ln in lines:
        parts = ln.split("\\move(1920,")[1]
        ys.add(parts.split(")")[0])
    assert len(ys) > 1


def test_ass_time_and_color() -> None:
    assert _ass_time(0) == "0:00:00.00"
    assert _ass_time(3661.5) == "1:01:01.50"
    assert _ass_time(-5) == "0:00:00.00"
    assert _ass_color(16711680) == "&H000000FF"
    assert _ass_color(16777215) == "&H00FFFFFF"


def test_srt_time() -> None:
    assert _srt_time(0) == "00:00:00,000"
    assert _srt_time(3661.5) == "01:01:01,500"


def test_json_to_srt() -> None:
    body = [
        {"from": 1.0, "to": 2.5, "content": "line one"},
        {"from": 0.0, "to": 1.0, "content": "line zero"},
        {"from": "bad", "to": 3, "content": "skip"},
    ]
    srt = json_to_srt(body)
    assert "1\n00:00:00,000 --> 00:00:01,000\nline zero" in srt
    assert "2\n00:00:01,000 --> 00:00:02,500\nline one" in srt
    assert "skip" not in srt


def test_json_to_srt_empty() -> None:
    assert json_to_srt([]) == ""


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _pb_field(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _pb_varint(field: int, value: int) -> bytes:
    return _pb_field(field, 0) + _varint(value)


def _pb_bytes(field: int, payload: bytes) -> bytes:
    return _pb_field(field, 2) + _varint(len(payload)) + payload


def test_read_varint() -> None:
    assert _read_varint(b"\x00", 0) == (0, 1)
    assert _read_varint(b"\xac\x02", 0) == (300, 2)
    assert _read_varint(b"\xff\xff\xff\xff\x07", 0) == (0x7FFFFFFF, 5)


def test_parse_dm_seg_roundtrip() -> None:
    elem = (
        _pb_varint(1, 42)
        + _pb_varint(2, 95453)
        + _pb_varint(3, 1)
        + _pb_varint(4, 25)
        + _pb_varint(5, 0xFFFFFF)
        + _pb_bytes(7, "hello 弹幕".encode("utf-8"))
    )
    msg = _pb_bytes(1, elem) + _pb_bytes(1, _pb_varint(2, 32500) + _pb_bytes(7, b"second"))
    items = parse_dm_seg(msg)
    assert len(items) == 2
    assert items[0].time == 95.453
    assert items[0].mode == 1
    assert items[0].text == "hello 弹幕"
    assert items[1].time == 32.5
    assert items[1].text == "second"


def test_parse_dm_seg_empty_and_garbage() -> None:
    assert parse_dm_seg(b"") == []
    items = parse_dm_seg(b"\x08\x96\x01")
    assert items == []


def test_items_to_xml_roundtrip() -> None:
    items = [
        DanmakuItem(time=1.5, mode=1, font_size=25, color=0xFFFFFF, text="a<b>&c"),
        DanmakuItem(time=3.0, mode=4, font_size=30, color=0xFF0000, text="x"),
    ]
    raw = items_to_xml(items)
    parsed = parse_danmaku_xml(raw)
    assert len(parsed) == 2
    assert parsed[0].text == "a<b>&c"
    assert parsed[0].time == 1.5
    assert parsed[1].mode == 4
    assert parsed[1].color == 0xFF0000
