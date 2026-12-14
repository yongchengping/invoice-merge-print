# -*- coding: utf-8 -*-
"""Generate Microsoft Store / MSIX logo assets from assets/icon.png."""

import os

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "store", "Assets")
ICON = os.path.join(ROOT, "assets", "icon.png")
BACKGROUND = (235, 242, 255, 255)


def square(size):
    icon = Image.open(ICON).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(icon)
    return canvas


def wide(width, height):
    canvas = Image.new("RGBA", (width, height), BACKGROUND)
    # 商店宽磁贴只显示居中图标，不截断应用名称，也无需随语言替换。
    icon_size = int(height * 0.78)
    canvas.alpha_composite(square(icon_size), ((width - icon_size) // 2, (height - icon_size) // 2))
    return canvas


def main():
    os.makedirs(ASSETS, exist_ok=True)
    for name, size in (
        ("StoreLogo.png", 50),
        ("Square44x44Logo.png", 44),
        ("Square71x71Logo.png", 71),
        ("Square150x150Logo.png", 150),
        ("Square310x310Logo.png", 310),
    ):
        square(size).save(os.path.join(ASSETS, name))
    wide(310, 150).save(os.path.join(ASSETS, "Wide310x150Logo.png"))
    square(300).save(os.path.join(ROOT, "docs", "store_icon_300x300.png"))
    print("store assets saved:", ASSETS)


if __name__ == "__main__":
    main()
