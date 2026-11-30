# -*- coding: utf-8 -*-
"""生成 BiliDown 应用图标。

设计：哔哩哔哩粉圆角方块背景 + 白色小电视（含双天线）+ 粉色下载箭头。
绘制在 2048 画布上（2x 超采样）再缩到 1024，保证边缘平滑。

输出：
- assets/icon.png          1024x1024 母版
- assets/icon.ico          多尺寸 Windows 图标（16~256）
- assets/icon.icns         macOS 图标（仅 macOS，需 iconutil/sips）
- bilidown/web/static/favicon.png  64x64 浏览器标签图标

用法：Windows 用 .venv/Scripts/python.exe，macOS 用 .venv/bin/python
依赖：Pillow（仅生成时需要，非运行时依赖）。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent

# 哔哩哔哩品牌色系
PINK_LIGHT = (255, 147, 182)
PINK = (251, 114, 153)
PINK_DEEP = (240, 79, 132)
WHITE = (255, 255, 255)

SS = 2048  # 超采样画布
FINAL = 1024


def _rounded_gradient_bg(size: int) -> Image.Image:
    """粉色垂直渐变 + 圆角方块的完整背景。"""
    grad = Image.new("RGB", (size, size))
    px = grad.load()
    for y in range(size):
        t = y / (size - 1)
        r = round(PINK_LIGHT[0] + (PINK_DEEP[0] - PINK_LIGHT[0]) * t)
        g = round(PINK_LIGHT[1] + (PINK_DEEP[1] - PINK_LIGHT[1]) * t)
        b = round(PINK_LIGHT[2] + (PINK_DEEP[2] - PINK_LIGHT[2]) * t)
        for x in range(size):
            px[x, y] = (r, g, b)

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=int(size * 0.225), fill=255
    )
    bg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bg.paste(grad, (0, 0), mask)
    return bg


def _line_round_cap(
    draw: ImageDraw.ImageDraw, p1: tuple[int, int], p2: tuple[int, int], width: int, fill
) -> None:
    draw.line([p1, p2], fill=fill, width=width)
    r = width // 2
    for x, y in (p1, p2):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def build_icon(size: int = FINAL) -> Image.Image:
    ss = size * 2  # 简化：直接按目标尺寸 2x 超采样
    img = _rounded_gradient_bg(ss)
    d = ImageDraw.Draw(img)

    # ---- 白色小电视 ----
    tv_l, tv_t, tv_r, tv_b = int(ss * 0.25), int(ss * 0.34), int(ss * 0.75), int(ss * 0.78)
    d.rounded_rectangle((tv_l, tv_t, tv_r, tv_b), radius=int(ss * 0.07), fill=WHITE)

    # 双天线：从电视顶部两角斜向上向外
    ant_w = int(ss * 0.028)
    left_top = (int(ss * 0.235), int(ss * 0.17))
    left_base = (int(tv_l + ss * 0.075), int(tv_t + ss * 0.02))
    right_top = (int(ss * 0.765), int(ss * 0.17))
    right_base = (int(tv_r - ss * 0.075), int(tv_t + ss * 0.02))
    _line_round_cap(d, left_base, left_top, ant_w, WHITE)
    _line_round_cap(d, right_base, right_top, ant_w, WHITE)

    # ---- 粉色下载箭头（屏幕中央）----
    cx = ss // 2
    shaft_w = int(ss * 0.065)
    shaft_top = int(ss * 0.44)
    shaft_bot = int(ss * 0.585)
    head_half = int(ss * 0.115)
    head_top = int(ss * 0.555)
    apex = int(ss * 0.695)
    d.rectangle((cx - shaft_w // 2, shaft_top, cx + shaft_w // 2, shaft_bot), fill=PINK)
    d.polygon(
        [(cx - head_half, head_top), (cx + head_half, head_top), (cx, apex)], fill=PINK
    )

    # 托盘线
    tray_w = int(ss * 0.045)
    tray_y = int(ss * 0.755)
    tray_half = int(ss * 0.105)
    _line_round_cap(d, (cx - tray_half, tray_y), (cx + tray_half, tray_y), tray_w, PINK)

    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)

    master = build_icon(FINAL)

    png_path = assets / "icon.png"
    master.save(png_path)
    print(f"wrote {png_path}")

    ico_path = assets / "icon.ico"
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(ico_path, sizes=ico_sizes)
    print(f"wrote {ico_path} (sizes: {[s[0] for s in ico_sizes]})")

    favicon = master.resize((64, 64), Image.LANCZOS)
    fav_path = ROOT / "bilidown" / "web" / "static" / "favicon.png"
    favicon.save(fav_path)
    print(f"wrote {fav_path}")

    # macOS .icns：借助系统 iconutil/sips，无需额外 Python 依赖
    if sys.platform == "darwin":
        iconset = assets / "icon.iconset"
        if iconset.exists():
            shutil.rmtree(iconset)
        iconset.mkdir()
        icon_sizes = {
            "icon_16x16.png": 16,
            "icon_16x16@2x.png": 32,
            "icon_32x32.png": 32,
            "icon_32x32@2x.png": 64,
            "icon_128x128.png": 128,
            "icon_128x128@2x.png": 256,
            "icon_256x256.png": 256,
            "icon_256x256@2x.png": 512,
            "icon_512x512.png": 512,
            "icon_512x512@2x.png": 1024,
        }
        for name, size in icon_sizes.items():
            subprocess.run(
                ["sips", "-s", "format", "png", "-z", str(size), str(size),
                 str(png_path), "--out", str(iconset / name)],
                check=True, stdout=subprocess.DEVNULL,
            )
        icns_path = assets / "icon.icns"
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True
        )
        shutil.rmtree(iconset)
        print(f"wrote {icns_path}")


if __name__ == "__main__":
    main()
