# -*- coding: utf-8 -*-
"""生成应用图标 assets/icon.ico。"""

import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"


def build_icon(size=256):
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # 背景圆角方块：蓝色渐变
    radius = int(size * 0.22)
    for y in range(size):
        ratio = y / float(size - 1)
        r = int(61 + (24 - 61) * ratio)
        g = int(130 + (78 - 130) * ratio)
        b = int(255 + (205 - 255) * ratio)
        draw.line([(0, y), (size, y)], fill=(r, g, b, 255))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=radius, fill=255
    )
    image.putalpha(mask)

    # 两张叠放的发票
    def invoice_card(box, shadow=False):
        x0, y0, x1, y1 = box
        if shadow:
            draw.rounded_rectangle(
                [x0 + 3, y0 + 4, x1 + 3, y1 + 4],
                radius=int(size * 0.045),
                fill=(6, 20, 38, 90),
            )
        draw.rounded_rectangle(
            box, radius=int(size * 0.045), fill="#d8e8ff" if shadow else "white"
        )
        if shadow:
            return
        # 折角
        fold = int(size * 0.11)
        draw.polygon(
            [(x1 - fold, y0), (x1, y0), (x1, y0 + fold)],
            fill=(219, 231, 245, 255),
        )
        # 文字线条
        line_x0 = x0 + int(size * 0.07)
        line_x1 = x1 - int(size * 0.07)
        start_y = y0 + int(size * 0.16)
        for index in range(3):
            y = start_y + index * int(size * 0.08)
            width = int((line_x1 - line_x0) * (0.82 if index != 1 else 0.58))
            draw.rounded_rectangle(
                [line_x0, y, line_x0 + width, y + max(2, int(size * 0.02))],
                radius=max(1, int(size * 0.01)),
                fill=(117, 157, 220, 255),
            )

    invoice_card(
        (int(size * 0.18), int(size * 0.17), int(size * 0.76), int(size * 0.62)),
        shadow=True,
    )
    invoice_card(
        (int(size * 0.25), int(size * 0.28), int(size * 0.84), int(size * 0.75))
    )

    # 红色“票”印章
    seal_box = [
        int(size * 0.58),
        int(size * 0.56),
        int(size * 0.90),
        int(size * 0.88),
    ]
    draw.ellipse(seal_box, fill=(226, 62, 74, 255))
    draw.ellipse(
        [
            seal_box[0] + int(size * 0.035),
            seal_box[1] + int(size * 0.035),
            seal_box[2] - int(size * 0.035),
            seal_box[3] - int(size * 0.035),
        ],
        outline=(255, 255, 255, 235),
        width=max(1, int(size * 0.012)),
    )
    try:
        font = ImageFont.truetype(FONT_BOLD, int(size * 0.17))
    except Exception:
        font = ImageFont.load_default()
    text = "票"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    cx = (seal_box[0] + seal_box[2]) // 2
    cy = (seal_box[1] + seal_box[3]) // 2
    draw.text((cx - tw / 2, cy - th / 2 - bbox[1]), text, font=font, fill=(255, 255, 255, 255))
    return image


def main():
    os.makedirs(ASSETS, exist_ok=True)
    icon = build_icon(512)
    icon.save(
        os.path.join(ASSETS, "icon.ico"),
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    icon.save(os.path.join(ASSETS, "icon.png"))
    print("icon saved")


if __name__ == "__main__":
    main()
