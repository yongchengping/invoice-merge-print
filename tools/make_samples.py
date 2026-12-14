# -*- coding: utf-8 -*-
"""生成一组“虚构示例发票”，仅用于演示/测试软件功能。"""

import os
from decimal import Decimal, ROUND_HALF_UP

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "示例发票（虚构）")
FONT_FILE = r"C:\Windows\Fonts\msyh.ttc"
FONT = "cn"
TOTAL_MM = 72.0 / 25.4


def money(value):
    return "{:,.2f}".format(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def draw_right(page, y, text, size=8.5, x1=566):
    rect = fitz.Rect(300, y - 12, x1, y + 6)
    page.insert_textbox(
        rect, text, fontsize=size, fontname=FONT, align=fitz.TEXT_ALIGN_RIGHT
    )


def draw_invoice(path, no, date, total, buyer, seller, item, duplicate_tag=False):
    total = Decimal(str(total))
    pre = (total / Decimal("1.06")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tax = total - pre
    doc = fitz.open()
    page = doc.new_page(width=595, height=420)
    page.insert_font(fontname=FONT, fontfile=FONT_FILE)

    # 水印（先画，后续内容覆盖在上面）
    page.insert_text(
        (150, 255),
        "示例 · 非真实发票",
        fontsize=32,
        fontname=FONT,
        color=(0.91, 0.93, 0.96),
    )

    border = fitz.Rect(16, 16, 579, 404)
    page.draw_rect(border, color=(0.78, 0.84, 0.92), width=0.8)

    page.insert_text((34, 52), "电子发票（普通发票）", fontsize=19, fontname=FONT, color=(0.72, 0.16, 0.14))
    draw_right(page, 42, "发票号码：" + no, 8.5)
    draw_right(page, 60, "开票日期：" + date, 8.5)
    page.draw_line(fitz.Point(34, 74), fitz.Point(562, 74), color=(0.72, 0.16, 0.14), width=0.8)

    page.insert_text((34, 96), "购买方名称：" + buyer, fontsize=8.8, fontname=FONT)
    page.insert_text((34, 113), "统一社会信用代码：91330200MA2C示例01", fontsize=7.8, fontname=FONT, color=(0.35, 0.4, 0.48))
    page.insert_text((34, 138), "销售方名称：" + seller, fontsize=8.8, fontname=FONT)
    page.insert_text((34, 155), "统一社会信用代码：91330100MA2D示例02", fontsize=7.8, fontname=FONT, color=(0.35, 0.4, 0.48))
    page.draw_line(fitz.Point(34, 168), fitz.Point(562, 168), color=(0.82, 0.86, 0.92), width=0.6)

    # 项目表格
    top = 186
    row_h = 30
    cols = (34, 260, 315, 395, 465, 520, 562)
    page.draw_rect(fitz.Rect(34, top, 562, top + row_h), color=(0.80, 0.85, 0.91), width=0.6)
    headers = ("项目名称", "数量", "单价", "金额", "税率", "税额")
    positions = (40, 270, 325, 402, 472, 527)
    for header, x in zip(headers, positions):
        page.insert_text((x, top + 19), header, fontsize=8.2, fontname=FONT, color=(0.35, 0.4, 0.48))
    page.draw_line(fitz.Point(34, top + row_h), fitz.Point(562, top + row_h), color=(0.80, 0.85, 0.91), width=0.6)
    row_y = top + row_h + 20
    values = (item, "1", money(pre), money(pre), "6%", money(tax))
    for value, x in zip(values, positions):
        page.insert_text((x, row_y), value, fontsize=8.2, fontname=FONT)
    page.draw_line(fitz.Point(34, row_y + 12), fitz.Point(562, row_y + 12), color=(0.82, 0.86, 0.92), width=0.5)

    # 合计
    page.insert_text((380, 302), "合计", fontsize=8.6, fontname=FONT, color=(0.35, 0.4, 0.48))
    page.insert_text((455, 302), "¥" + money(pre), fontsize=8.6, fontname=FONT)
    page.insert_text((500, 302), "¥" + money(tax), fontsize=8.6, fontname=FONT)
    page.draw_line(fitz.Point(34, 314), fitz.Point(562, 314), color=(0.82, 0.86, 0.92), width=0.6)
    page.insert_text((34, 340), "价税合计（大写）", fontsize=9, fontname=FONT, color=(0.35, 0.4, 0.48))
    page.insert_text((145, 340), "（大写金额略）", fontsize=8.2, fontname=FONT, color=(0.6, 0.64, 0.7))
    page.insert_text((410, 340), "（小写）¥" + money(total), fontsize=10.5, fontname=FONT, color=(0.72, 0.16, 0.14))

    page.insert_text((34, 380), "开票人：示例", fontsize=8.2, fontname=FONT, color=(0.4, 0.45, 0.52))
    page.insert_text(
        (230, 396),
        "本文件为软件演示用虚构发票，不是真实票据，不能用于报销或入账。",
        fontsize=6.8,
        fontname=FONT,
        color=(0.62, 0.66, 0.72),
    )
    if duplicate_tag:
        page.insert_text((34, 364), "（重复发票示例：与 01 号发票号码相同）", fontsize=7.2, fontname=FONT, color=(0.72, 0.16, 0.14))
    try:
        doc.subset_fonts()
    except Exception:
        pass
    doc.save(path, garbage=4, deflate=True)
    doc.close()


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    records = [
        ("01_云启科技_1130.00.pdf", "24312000000123456789", "2026年01月06日", "1130.00",
         "宁波恒达贸易有限公司", "杭州云启科技有限公司", "信息技术服务费", False),
        ("02_辰光信息_2260.00.pdf", "24312000000123456790", "2026年01月08日", "2260.00",
         "宁波恒达贸易有限公司", "上海辰光信息技术有限公司", "软件开发服务费", False),
        ("03_蓝海咨询_565.00.pdf", "24312000000123456791", "2026年01月12日", "565.00",
         "宁波恒达贸易有限公司", "杭州蓝海企业管理咨询有限公司", "咨询服务费", False),
        ("04_星河网络_3390.00.pdf", "24312000000123456792", "2026年01月15日", "3390.00",
         "宁波恒达贸易有限公司", "南京星河网络科技有限公司", "云服务年费", False),
        ("05_恒信服务_848.00.pdf", "24312000000123456793", "2026年01月20日", "848.00",
         "宁波恒达贸易有限公司", "苏州恒信商务服务有限公司", "代理记账服务费", False),
        ("06_重复发票示例_1130.00.pdf", "24312000000123456789", "2026年01月06日", "1130.00",
         "宁波恒达贸易有限公司", "杭州云启科技有限公司", "信息技术服务费", True),
    ]
    for filename, no, date, total, buyer, seller, item, tag in records:
        draw_invoice(
            os.path.join(OUT_DIR, filename), no, date, total, buyer, seller, item, tag
        )
        print("generated:", filename)
    print("output:", OUT_DIR)


if __name__ == "__main__":
    main()
