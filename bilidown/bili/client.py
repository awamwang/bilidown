from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

import aiohttp

from .errors import (
    AuthRequiredError,
    BiliError,
    ContentGoneError,
    RiskControlError,
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

RISK_CODES = {-412, -352}
AUTH_CODES = {-101, -111}
GONE_CODES = {-404, 62002, 62012}

NAV_URL = "https://api.bilibili.com/x/web-interface/nav"


def _wbi_keys(img_url: str, sub_url: str) -> str:
    img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
    sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
    raw = img_key + sub_key
    return "".join(raw[i] for i in MIXIN_TAB if i < len(raw))[:32]


def wbi_sign(params: dict[str, Any], mixin_key: str) -> dict[str, Any]:
    signed = {k: str(v) for k, v in params.items()}
    signed["wts"] = str(round(time.time()))
    signed = dict(sorted(signed.items()))
    for k in list(signed):
        signed[k] = "".join(ch for ch in signed[k] if ch not in "!'()*")
    query = urlencode(signed)
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode()).hexdigest()
    return signed


class NavInfo:
    def __init__(self, raw: dict[str, Any]) -> None:
        self.is_login: bool = bool(raw.get("isLogin"))
        self.mid: int = int(raw.get("mid") or 0)
        self.uname: str = str(raw.get("uname") or "")
        self.vip_status: bool = bool(raw.get("vipStatus"))
        self.vip_type: int = int(raw.get("vipType") or 0)
        wbi = raw.get("wbi_img") or {}
        self.img_url: str = str(wbi.get("img_url") or "")
        self.sub_url: str = str(wbi.get("sub_url") or "")


class BiliClient:
    def __init__(
        self,
        data_dir: Path,
        throttle_ms: int = 300,
        proxy: str = "",
    ) -> None:
        self._data_dir = data_dir
        self._cookie_file = data_dir / "cookies.json"
        self._throttle = max(0.0, throttle_ms / 1000.0)
        self._proxy = proxy or None
        self._session: Optional[aiohttp.ClientSession] = None
        self._api_lock = asyncio.Lock()
        self._last_request = 0.0
        self._mixin_key: str = ""
        self._mixin_at = 0.0
        self.cookies: dict[str, str] = {}
        self.profile: dict[str, Any] = {"uname": "", "mid": 0, "vip": False}
        self.nav: Optional[NavInfo] = None
        self.load_cookies()

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"User-Agent": UA},
                trust_env=True,
            )
        return self._session

    def load_cookies(self) -> None:
        if self._cookie_file.is_file():
            try:
                raw = json.loads(self._cookie_file.read_text(encoding="utf-8-sig"))
                if isinstance(raw, dict):
                    stored = raw.get("cookies")
                    cookies = stored if isinstance(stored, dict) else raw
                    self.cookies = {str(k): str(v) for k, v in cookies.items()}
                    prof = raw.get("profile")
                    if isinstance(prof, dict):
                        self.profile = {
                            "uname": str(prof.get("uname") or ""),
                            "mid": int(prof.get("mid") or 0),
                            "vip": bool(prof.get("vip")),
                        }
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                self.cookies = {}

    def save_cookies(self) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._cookie_file.with_suffix(".json.tmp")
        payload = {"cookies": self.cookies, "profile": self.profile}
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._cookie_file)

    def clear_cookies(self) -> None:
        self.cookies = {}
        self.nav = None
        self.profile = {"uname": "", "mid": 0, "vip": False}
        if self._cookie_file.is_file():
            self._cookie_file.unlink()

    def import_cookie_string(self, text: str) -> None:
        for pair in text.split(";"):
            if "=" not in pair:
                continue
            name, _, value = pair.strip().partition("=")
            name = name.strip()
            value = value.strip().strip('"')
            if name:
                self.cookies[name] = value
        self.save_cookies()

    def cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    def is_logged_in(self) -> bool:
        return bool(self.cookies.get("SESSDATA")) and (
            self.nav.is_login if self.nav else bool(self.cookies.get("SESSDATA"))
        )

    async def _throttle_wait(self) -> None:
        async with self._api_lock:
            now = time.monotonic()
            wait = self._throttle - (now - self._last_request)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    async def _ensure_mixin_key(self) -> str:
        now = time.monotonic()
        if self._mixin_key and now - self._mixin_at < 3600:
            return self._mixin_key
        raw = await self._get_json(NAV_URL, {}, allow_auth_error=True)
        self.nav = NavInfo(raw)
        if self.nav.img_url and self.nav.sub_url:
            self._mixin_key = _wbi_keys(self.nav.img_url, self.nav.sub_url)
            self._mixin_at = now
            return self._mixin_key
        return ""

    async def _get_json(
        self,
        url: str,
        params: dict[str, Any],
        headers: Optional[dict[str, str]] = None,
        signed: bool = False,
        referer: str = "https://www.bilibili.com/",
        allow_auth_error: bool = False,
    ) -> dict[str, Any]:
        await self._throttle_wait()
        if signed:
            key = await self._ensure_mixin_key()
            if key:
                params = wbi_sign(params, key)
        hdrs = {"Referer": referer}
        if self.cookies:
            hdrs["Cookie"] = self.cookie_header()
        if headers:
            hdrs.update(headers)
        session = await self.session()
        async with session.get(url, params=params, headers=hdrs, proxy=self._proxy) as resp:
            if resp.status == 412:
                raise RiskControlError(-412, "HTTP 412 blocked")
            body: dict[str, Any] = {}
            try:
                body = await resp.json(content_type=None)
            except (json.JSONDecodeError, aiohttp.ContentTypeError):
                raise RiskControlError(-412, "non-JSON response (risk control?)") from None
            for name in resp.cookies:
                morsel = resp.cookies[name]
                value = morsel.value or ""
                if name in ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid"):
                    self.cookies[name] = value
            code = int(body.get("code") or 0)
            if code == 0:
                return body.get("data") or body.get("result") or {}
            if code in RISK_CODES:
                raise RiskControlError(code, str(body.get("message") or ""))
            if code in AUTH_CODES:
                if allow_auth_error:
                    return body.get("data") or body.get("result") or {}
                raise AuthRequiredError(str(body.get("message") or ""))
            if code in GONE_CODES:
                raise ContentGoneError(str(body.get("message") or ""))
            raise BiliError(code, str(body.get("message") or ""))

    async def fetch_nav(self) -> NavInfo:
        raw = await self._get_json(NAV_URL, {}, signed=False, allow_auth_error=True)
        self.nav = NavInfo(raw)
        if self.nav.is_login:
            self.profile = {
                "uname": self.nav.uname,
                "mid": self.nav.mid,
                "vip": bool(self.nav.vip_status),
            }
            self.save_cookies()
        return self.nav

    async def api_get(
        self,
        url: str,
        params: dict[str, Any],
        signed: bool = True,
        referer: str = "https://www.bilibili.com/",
    ) -> dict[str, Any]:
        return await self._get_json(url, params, signed=signed, referer=referer)

    async def signed_get_raw(
        self,
        url: str,
        params: dict[str, Any],
        referer: str = "https://www.bilibili.com/",
    ) -> bytes:
        await self._throttle_wait()
        key = await self._ensure_mixin_key()
        if key:
            params = wbi_sign(params, key)
        hdrs = {"Referer": referer}
        if self.cookies:
            hdrs["Cookie"] = self.cookie_header()
        session = await self.session()
        async with session.get(url, params=params, headers=hdrs, proxy=self._proxy) as resp:
            if resp.status != 200:
                raise BiliError(-1, f"HTTP {resp.status} for {url}")
            return await resp.read()

    async def cdn_headers(self, referer: str = "https://www.bilibili.com/") -> dict[str, str]:
        hdrs = {
            "User-Agent": UA,
            "Referer": referer,
            "Origin": "https://www.bilibili.com",
        }
        if self.cookies:
            hdrs["Cookie"] = self.cookie_header()
        return hdrs
