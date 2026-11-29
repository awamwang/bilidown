from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

LOCALES_DIR = Path(__file__).parent / "locales"
SUPPORTED = ("zh_CN",)
FALLBACK = "zh_CN"

_cache: dict[str, dict[str, str]] = {}


def load(locale: str) -> dict[str, str]:
    name = locale if locale in SUPPORTED else FALLBACK
    if name in _cache:
        return _cache[name]
    module = importlib.import_module(f"bilidown.locales.{name}")
    strings = getattr(module, "STRINGS")
    _cache[name] = strings
    return strings


def t(locale: str, key: str, **kwargs: Any) -> str:
    strings = load(locale)
    text = strings.get(key, key)
    if kwargs:
        for k, v in kwargs.items():
            text = text.replace("{" + k + "}", str(v))
    return text
