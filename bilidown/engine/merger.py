from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


def bundled_ffmpeg() -> Path:
    root = Path(__file__).resolve().parent.parent.parent
    name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    return root / "tools" / "ffmpeg" / name


def find_ffmpeg(configured: str = "") -> Optional[str]:
    if configured:
        p = Path(configured)
        if p.is_file():
            return str(p)
    found = shutil.which("ffmpeg")
    if found:
        return found
    bundled = bundled_ffmpeg()
    if bundled.is_file():
        return str(bundled)
    return None


async def run_ffmpeg(args: list[str], timeout: float = 600.0) -> bytes:
    exe = find_ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg not found")
    proc = await asyncio.create_subprocess_exec(
        exe,
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    try:
        _out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError("ffmpeg timed out") from None
    if proc.returncode != 0:
        tail = err.decode("utf-8", "replace")[-800:] if err else ""
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {tail}")
    return err or b""


async def merge_av(video: Path, audio: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [
        "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video),
        "-i", str(audio),
        "-c", "copy",
        "-movflags", "+faststart",
        str(out),
    ]
    await run_ffmpeg(args)


async def remux_single(src: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [
        "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src),
        "-c", "copy",
        "-movflags", "+faststart",
        str(out),
    ]
    await run_ffmpeg(args)


async def extract_audio(src: Path, out: Path, mp3: bool = False) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    args = ["-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
    if mp3:
        args += ["-c:a", "libmp3lame", "-b:a", "320k", str(out)]
    else:
        args += ["-c", "copy", str(out)]
    await run_ffmpeg(args)
