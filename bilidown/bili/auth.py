from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable, Optional

import aiohttp

from .client import BiliClient, UA
from .errors import BiliError

QR_GENERATE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
QR_POLL_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"

POLL_INTERVAL = 2.0
POLL_TIMEOUT = 180.0


@dataclass
class QrSession:
    url: str
    qrcode_key: str


async def qr_generate(client: BiliClient) -> QrSession:
    data = await client.api_get(QR_GENERATE_URL, {}, signed=False)
    return QrSession(url=str(data["url"]), qrcode_key=str(data["qrcode_key"]))


async def qr_poll_once(client: BiliClient, qrcode_key: str) -> dict[str, Any]:
    params = {"qrcode_key": qrcode_key}
    body = await client._get_json(QR_POLL_URL, params, signed=False,
                                  referer="https://www.bilibili.com/")
    return body


@dataclass
class LoginResult:
    uname: str
    mid: int


async def qr_login(
    client: BiliClient,
    qr: QrSession,
    on_status: Optional[Callable[[str], None]] = None,
) -> LoginResult:
    elapsed = 0.0
    while elapsed < POLL_TIMEOUT:
        body = await qr_poll_once(client, qr.qrcode_key)
        code = int(body.get("code") or 0)
        if code == 0:
            client.save_cookies()
            nav = await client.fetch_nav()
            return LoginResult(uname=nav.uname, mid=nav.mid)
        if code == 86090:
            if on_status:
                on_status("scanned")
        elif code == 86101:
            if on_status:
                on_status("waiting")
        elif code == 86038:
            raise BiliError(86038, "QR code expired")
        await asyncio.sleep(POLL_INTERVAL)
        elapsed += POLL_INTERVAL
    raise BiliError(-1, "QR login timed out")


async def fetch_nav(client: BiliClient) -> None:
    await client.fetch_nav()
