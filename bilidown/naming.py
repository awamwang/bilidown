from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

ILLEGAL = r'[<>:"/\\|?*\x00-\x1f]'
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
MAX_NAME = 120


def sanitize(name: str, max_len: int = MAX_NAME) -> str:
    cleaned = re.sub(ILLEGAL, " ", str(name or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "_"
    if cleaned.upper() in WINDOWS_RESERVED:
        cleaned = "_" + cleaned
    if len(cleaned) > max_len:
        cut = cleaned[:max_len]
        if " " in cut:
            cut = cut[: max_len].rsplit(" ", 1)[0] or cut
        cleaned = cut.strip(" .") or "_"
    return cleaned


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for n in range(2, 10000):
        candidate = path.with_name(f"{stem}_{n}{suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(str(path))


def render_template(template: str, variables: dict[str, Any]) -> str:
    def sub(match: re.Match[str]) -> str:
        key = match.group(1)
        spec = match.group(2)
        if key not in variables:
            return match.group(0)
        value = variables[key]
        if spec:
            try:
                return format(value, spec[1:])
            except (ValueError, TypeError):
                return str(value)
        return str(value)

    return re.sub(r"\{(\w+)(:[^}]*)?\}", sub, template)


def build_path(save_dir: Path, template: str, variables: dict[str, Any], ext: str) -> Path:
    rendered = render_template(template, variables)
    parts = [sanitize(p) for p in rendered.replace("\\", "/").split("/") if p.strip()]
    if not parts:
        parts = [sanitize(str(variables.get("title", "download")))]
    ext = ext if ext.startswith(".") else "." + ext
    parts[-1] = os.path.splitext(parts[-1])[0] + ext
    return Path(save_dir, *parts)


def dir_of_template(save_dir: Path, template: str, variables: dict[str, Any]) -> Path:
    """Directory chain of a rendered template: the file-name segment is dropped."""
    rendered = render_template(template, variables)
    rel = rendered.replace("\\", "/").rsplit("/", 1)[0] if "/" in rendered.replace("\\", "/") else ""
    parts = [sanitize(p) for p in rel.split("/") if p.strip()]
    return Path(save_dir, *parts)
