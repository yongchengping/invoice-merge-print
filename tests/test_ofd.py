# -*- coding: utf-8 -*-
"""OFD 读取、渲染与生成器的回归测试。

所有 OFD 均由测试在临时目录内用 tools/make_ofd_samples.py 合成，不含真实发票。
"""
import os
import shutil
import sys
import tempfile
import types
import unittest
import zipfile
from decimal import Decimal
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import fitz

import invoice_core as core
import invoice_ofd
import make_ofd_samples as gen
from invoice_ofd import OfdError


def texts_page(*lines, width=210.0, height=140.0):
    """把若干行文字从上到下排成一张简单的测试页。"""
    objects = [
        gen.text_object(text, 15.0, 18.0 + 8.0 * index, 4.0)
        for index, text in enumerate(lines)
    ]
    return {"objects": objects, "width": width, "height": height}


def page_text(page):
    return page.get_text("text", sort=True) or ""


def flat_text(page):
    return "".join(page_text(page).split())


def find_chars_bbox(page, needle):
    """在 fitz rawdict 中定位 needle 的合并字符框；找不到返回 None。"""
    raw = page.get_text("rawdict")
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            chars = []
            for span in line.get("spans", []):
                chars.extend(span.get("chars", []))
            text = "".join(ch.get("c", "") for ch in chars)
            start = text.find(needle)
            if start < 0:
                continue
            picked = chars[start:start + len(needle)]
            return (
                min(ch["bbox"][0] for ch in picked),
                min(ch["bbox"][1] for ch in picked),
                max(ch["bbox"][2] for ch in picked),
                max(ch["bbox"][3] for ch in picked),
            )
    return None


def ink_stats(page, dpi=72):
    """返回 (非白像素数, 深色像素数, 红色像素数, 总像素数)。"""
    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
    samples = pixmap.samples
    channels = pixmap.n
    nonwhite = dark = red = 0
    for offset in range(0, len(samples), channels):
        r, g, b = samples[offset], samples[offset + 1], samples[offset + 2]
        if r > 246 and g > 246 and b > 246:
            continue
        nonwhite += 1
        if r + g + b < 680:
            dark += 1
        if r > g + 38 and r > b + 38:
            red += 1
    return nonwhite, dark, red, pixmap.width * pixmap.height


def mark_encrypted(source, target):
    """把 ZIP 中央目录与首个本地头的加密标志置位，返回修改的中央目录数。"""
    with open(source, "rb") as handle:
        data = bytearray(handle.read())
    count = 0
    offset = 0
    while True:
        index = data.find(b"PK\x01\x02", offset)
        if index < 0:
            break
        data[index + 8] |= 0x01
        count += 1
        offset = index + 4
    if data[:4] == b"PK\x03\x04":
        data[6] |= 0x01
    with open(target, "wb") as handle:
        handle.write(data)
    return count


class OfdTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ofdtest_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, name="test.ofd", sub=None):
        folder = self.tmp if sub is None else os.path.join(self.tmp, sub)
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, name)

    def build(self, name="test.ofd", **kwargs):
        sub = kwargs.pop("sub", None)
        return gen.build_ofd(self.path(name, sub), **kwargs)


class OfdColorTests(unittest.TestCase):
    def setUp(self):
        self.parser = types.SimpleNamespace(colors={})

    def parse(self, value, cs=None):
        return invoice_ofd._OfdDocument.parse_color(self.parser, value, cs)

    def assertRGB(self, value, expected, cs=None):
        result = self.parse(value, cs)
        self.assertIsNotNone(result, value)
        for actual, wanted in zip(result, expected):
            self.assertAlmostEqual(actual, wanted, places=5)

    def test_hex_colors_are_parsed_as_rgb_not_white(self):
        self.assertRGB("#B42318", (180 / 255.0, 35 / 255.0, 24 / 255.0))
        self.assertRGB("#1F2937", (31 / 255.0, 41 / 255.0, 55 / 255.0))
        self.assertRGB("#F00", (1.0, 0.0, 0.0))
        self.assertRGB("#0f0", (0.0, 1.0, 0.0))
        self.assertRGB("0x0000FF", (0.0, 0.0, 1.0))
        # 8 位形式忽略 alpha，只取 RGB 分量。
        self.assertRGB("#11223344", (17 / 255.0, 34 / 255.0, 51 / 255.0))
        self.assertRGB("#00000000", (0.0, 0.0, 0.0))
        self.assertRGB("#FFFFFF", (1.0, 1.0, 1.0))

    def test_legacy_color_spaces_are_unchanged(self):
        self.assertRGB("255 128 0", (1.0, 128 / 255.0, 0.0))
        self.assertRGB("0.1 0.2 0.3", (0.1, 0.2, 0.3))
        self.assertRGB("128", (128 / 255.0,) * 3)
        self.assertRGB("0.5", (0.5, 0.5, 0.5))
        self.assertRGB("128", (128 / 255.0,) * 3, cs="DeviceGray")
        self.assertRGB("0 1 1 0", (1.0, 0.0, 0.0), cs="DeviceCMYK")
        self.assertRGB("1 0 0 0", (0.0, 1.0, 1.0), cs="DeviceCMYK")
        self.assertRGB("0.5 0 0 0", (0.5, 1.0, 1.0), cs="DeviceCMYK")
        self.assertIsNone(self.parse("not-a-color"))
        self.assertIsNone(self.parse(None))
        self.assertIsNone(self.parse(""))


class OfdSampleTests(OfdTestBase):
    def test_generated_example_is_readable(self):
        path = self.path("example.ofd")
        gen.build_example_invoice(path)
        invoices = core.load_ofd(path)
        self.assertEqual(len(invoices), 1)
        invoice = invoices[0]
        self.assertEqual(invoice.source_format, "ofd")
        self.assertEqual(invoice.invoice_no, "24312000000123456801")
        self.assertEqual(invoice.invoice_date, "2026-02-03")
        self.assertEqual(invoice.amount, Decimal("636.00"))
        self.assertFalse(invoice.is_image_only)
        self.assertIn("OFD 已转换为打印页", invoice.warning)
        self.assertNotIn("续页", invoice.warning)
        self.assertEqual(invoice.page_index, 0)
        self.assertEqual(invoice.page_count, 1)
        self.assertTrue(os.path.isfile(invoice.render_path))

        pdf_bytes = invoice_ofd.ofd_to_pdf_bytes(path)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            self.assertEqual(doc.page_count, 1)
            page = doc.load_page(0)
            self.assertAlmostEqual(page.rect.width, 595.28, places=1)
            self.assertAlmostEqual(page.rect.height, 396.85, places=1)
            self.assertGreaterEqual(len(page.get_images(full=True)), 1)
            self.assertGreaterEqual(len(page.get_drawings()), 4)
            page_txt = flat_text(page)
            self.assertIn("电子发票（普通发票）", page_txt)
            self.assertIn("24312000000123456801", page_txt)
            self.assertIn("636.00", page_txt)
            nonwhite, dark, red, total = ink_stats(page)
            self.assertGreater(nonwhite, 2000, (nonwhite, total))
            self.assertGreater(dark, 500, (dark, total))
            # 红色标题、红线、价税合计与印章必须真正着色，而不是全白。
            self.assertGreater(red, 500, (red, total))
        totals = core.summarize(invoices)
        self.assertEqual(totals.count, 1)
        self.assertEqual(totals.amount, Decimal("636.00"))
        self.assertEqual(totals.missing_amount_count, 0)
        self.assertEqual(totals.duplicate_count, 0)
        self.assertEqual(totals.page_count, 1)

    def test_template_and_watermark_render(self):
        page_only = self.path("plain.ofd")
        with_template = self.path("watermark.ofd")
        gen.build_ofd(page_only, [gen.invoice_page()],
                      images={"seal.png": gen.seal_png()})
        gen.build_ofd(
            with_template, [gen.invoice_page()],
            templates={"Tpl_0": gen.invoice_template()},
            images={"seal.png": gen.seal_png()},
        )
        texts = invoice_ofd.ofd_text_pages(with_template)
        self.assertEqual(len(texts), 1)
        self.assertIn("示例 · 非真实发票", texts[0])
        self.assertIn("价税合计", texts[0])
        self.assertEqual(texts, invoice_ofd.ofd_text_pages(with_template))

        plain_bytes = invoice_ofd.ofd_to_pdf_bytes(page_only)
        tpl_bytes = invoice_ofd.ofd_to_pdf_bytes(with_template)
        with fitz.open(stream=plain_bytes, filetype="pdf") as plain_doc, \
                fitz.open(stream=tpl_bytes, filetype="pdf") as tpl_doc:
            plain_page = plain_doc.load_page(0)
            tpl_page = tpl_doc.load_page(0)
            self.assertNotIn("非真实发票", flat_text(plain_page))
            self.assertIn("非真实发票", flat_text(tpl_page))
            # 模板的边框路径确实进入了页面，而不只是多了一段提取文字。
            self.assertGreater(len(tpl_page.get_drawings()),
                               len(plain_page.get_drawings()))
            # 水印是极浅的灰蓝色，不应与正文同色，也不应盖住识别。
            self.assertIn("24312000000123456801", flat_text(tpl_page))
        invoices = core.load_ofd(with_template)
        self.assertEqual(invoices[0].invoice_no, "24312000000123456801")
        self.assertEqual(invoices[0].amount, Decimal("636.00"))

    def test_hscale_compresses_rendered_text(self):
        path = self.build(
            "hscale.ofd",
            pages=[texts_page("正常宽度文字", "压缩宽度文字")],
        )
        # 为第二行加上 HScale=0.5。
        # 重新生成，保证两行除 HScale 外完全一致。
        page = texts_page()
        page["objects"] = [
            gen.text_object("正常宽度文字", 15, 18, 5.0),
            gen.text_object("压缩宽度文字", 15, 38, 5.0, hscale=0.5),
        ]
        gen.build_ofd(path, [page])
        pdf_bytes = invoice_ofd.ofd_to_pdf_bytes(path)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            render_page = doc.load_page(0)
            normal = find_chars_bbox(render_page, "正常宽度文字")
            compressed = find_chars_bbox(render_page, "压缩宽度文字")
            self.assertIsNotNone(normal)
            self.assertIsNotNone(compressed)
            normal_width = normal[2] - normal[0]
            compressed_width = compressed[2] - compressed[0]
            self.assertGreater(normal_width, 20)
            ratio = compressed_width / normal_width
            self.assertGreater(ratio, 0.42)
            self.assertLess(ratio, 0.58)
            self.assertAlmostEqual(normal[3] - normal[1],
                                   compressed[3] - compressed[1], delta=1.0)

    def test_delta_x_and_rotation_render(self):
        path = self.build(
            "layout.ofd",
            pages=[{
                "objects": [
                    gen.text_object("定位测试", 15, 30, 4.0, delta="g 2 4"),
                    gen.text_object("旋转文字", 90, 70, 5.0,
                                    ctm=(0, 1, -1, 0, 0, 0)),
                ],
                "width": 210, "height": 140,
            }],
        )
        info = invoice_ofd._OfdDocument(path)
        try:
            layout = info.page_layout(0)
            runs = []
            for group in layout["groups"]:
                for obj in group["objects"]:
                    if invoice_ofd._local(obj.tag) == "TextObject":
                        runs.extend(info._text_runs(obj))
            located = [run for run in runs if run["text"] == "定位测试"]
            self.assertEqual(len(located), 1)
            glyph_xs = [glyph[1] for glyph in located[0]["glyphs"]]
            self.assertEqual(len(glyph_xs), 4)
            self.assertAlmostEqual(glyph_xs[0], 0.0, places=4)
            self.assertAlmostEqual(glyph_xs[1], 4.0, places=4)
            self.assertAlmostEqual(glyph_xs[2], 8.0, places=4)
            rotated = [run for run in runs if run["text"] == "旋转文字"]
            self.assertEqual(len(rotated), 1)
            self.assertIsNotNone(rotated[0]["ctm"])
        finally:
            info.close()

        pdf_bytes = invoice_ofd.ofd_to_pdf_bytes(path)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            page = doc.load_page(0)
            text = flat_text(page)
            self.assertIn("定位测试", text)
            self.assertIn("旋转文字", text)
            # 旋转后的文字框应当是竖长的，而不是仍按水平行输出。
            rotated_chars = []
            for block in page.get_text("rawdict").get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    direction = line.get("dir", (1.0, 0.0))
                    if abs(direction[0]) > 0.1 or direction[1] > -0.9:
                        continue
                    for span in line.get("spans", []):
                        rotated_chars.extend(
                            ch.get("c", "") for ch in span.get("chars", [])
                        )
            self.assertEqual("".join(rotated_chars), "旋转文字")

    def test_template_text_layout_is_extractable(self):
        path = self.build(
            "tpl_text.ofd",
            pages=[texts_page("页内正文 ¥66.00")],
            templates={"Tpl_0": {"objects": [
                gen.text_object("模板文字 ¥88.00", 15, 100, 4.0),
            ], "width": 210, "height": 140}},
        )
        texts = invoice_ofd.ofd_text_pages(path)
        self.assertEqual(len(texts), 1)
        self.assertIn("页内正文 ¥66.00", core.normalize_text(texts[0]))
        self.assertIn("模板文字 ¥88.00", core.normalize_text(texts[0]))
        with fitz.open(stream=invoice_ofd.ofd_to_pdf_bytes(path),
                       filetype="pdf") as doc:
            text = flat_text(doc.load_page(0))
            self.assertIn("页内正文¥66.00", text)
            self.assertIn("模板文字¥88.00", text)

    def test_multipage_continuation_is_not_counted_as_new_invoice(self):
        path = self.path("continuation.ofd")
        pages = [gen.invoice_page()]
        for index in range(4):
            pages.append(texts_page(
                "电子发票（普通发票）续页",
                "开票日期：2026年02月03日",
                "项目名称 数量 单价 金额 税率 税额",
                "续页服务费 %d 2600.00 2600.00 6%% 156.00" % (index + 1),
                "小计 ¥2600.00 ¥156.00",
                "总计 ¥10000.00 ¥600.00",
                "续页专用标记%d" % index,
                width=210.0, height=297.0,
            ))
        gen.build_ofd(path, pages, images={"seal.png": gen.seal_png()})
        self.assertEqual(len(invoice_ofd.ofd_text_pages(path)), 5)
        invoices = core.load_ofd(path)
        self.assertEqual(len(invoices), 5)
        self.assertEqual([item.page_index for item in invoices], [0, 1, 2, 3, 4])
        self.assertTrue(all(item.page_count == 5 for item in invoices))
        self.assertEqual(invoices[0].invoice_no, "24312000000123456801")
        self.assertEqual(invoices[0].amount, Decimal("636.00"))
        self.assertNotIn("续页", invoices[0].warning)
        for index in range(1, 5):
            item = invoices[index]
            self.assertIsNone(item.amount, "续页小计/总计不得计入总额")
            self.assertEqual(item.invoice_date, "2026-02-03")
            self.assertEqual(item.invoice_no, "")
            self.assertIn("OFD 已转换为打印页", item.warning)
            self.assertIn("续页", item.warning)
            self.assertIn("不计入合计", item.warning)
            self.assertIn("手动补录", item.warning)
            self.assertFalse(item.is_image_only)
            self.assertEqual(item.render_path, invoices[0].render_path)
        totals = core.summarize(invoices, per_page=1)
        self.assertEqual(totals.count, 5)
        self.assertEqual(totals.amount, Decimal("636.00"))
        self.assertEqual(totals.missing_amount_count, 4)
        self.assertEqual(totals.duplicate_count, 0)
        self.assertEqual(totals.page_count, 5)

        with fitz.open(invoices[0].render_path) as doc:
            self.assertEqual(doc.page_count, 5)
            self.assertAlmostEqual(doc.load_page(0).rect.height, 396.85, places=1)
            self.assertAlmostEqual(doc.load_page(1).rect.height, 841.89, places=1)
            self.assertIn("续页专用标记3", flat_text(doc.load_page(4)))

        composite = core.compose_pdf(
            invoices, core.LayoutOptions(per_page=1, footer=True)
        )
        try:
            self.assertEqual(composite.page_count, 5)
            self.assertIn("续页专用标记3",
                          flat_text(composite.document.load_page(4)))
            # 汇总页脚只应出现一次 636.00 的合计。
            footer = flat_text(composite.document.load_page(4))
            self.assertIn("636.00", footer)
            self.assertNotIn("10600.00", footer)
        finally:
            composite.close()

    def test_each_page_with_own_tax_total_is_counted(self):
        path = self.build(
            "independent_pages.ofd",
            pages=[
                texts_page(
                    "电子发票（普通发票）",
                    "发票号码：24312000000123456802",
                    "开票日期：2026年03月01日",
                    "价税合计（小写）¥100.00",
                    "第零页专用标记",
                ),
                texts_page(
                    "电子发票（普通发票）",
                    "发票号码：24312000000123456803",
                    "开票日期：2026年03月02日",
                    "价税合计（小写）¥200.00",
                    "续页专用标记",
                ),
            ],
        )
        invoices = core.load_ofd(path)
        self.assertEqual([item.amount for item in invoices],
                         [Decimal("100.00"), Decimal("200.00")])
        self.assertEqual([item.invoice_no for item in invoices],
                         ["24312000000123456802", "24312000000123456803"])
        self.assertEqual([item.invoice_date for item in invoices],
                         ["2026-03-01", "2026-03-02"])
        self.assertTrue(all("续页" not in item.warning for item in invoices))
        totals = core.summarize(invoices, per_page=1)
        self.assertEqual(totals.count, 2)
        self.assertEqual(totals.amount, Decimal("300.00"))
        self.assertEqual(totals.missing_amount_count, 0)
        self.assertEqual(totals.duplicate_count, 0)

        composite = core.compose_pdf(
            invoices, core.LayoutOptions(per_page=1, footer=True)
        )
        try:
            self.assertEqual(composite.page_count, 2)
            first = flat_text(composite.document.load_page(0))
            second = flat_text(composite.document.load_page(1))
            self.assertIn("第零页专用标记", first)
            self.assertIn("续页专用标记", second)
            self.assertIn("300.00", second)
        finally:
            composite.close()

    def test_image_with_ctm_renders_and_text_is_still_recognized(self):
        path = self.build(
            "image_text.ofd",
            pages=[{
                "objects": [
                    gen.text_object("电子发票（普通发票）", 20, 20, 5),
                    gen.text_object("发票号码：24312000000123456804", 20, 32, 3.5),
                    gen.text_object("开票日期：2026年04月01日", 20, 40, 3.5),
                    gen.text_object("价税合计（小写）¥128.00", 20, 52, 4),
                    gen.image_object("seal.png", 140, 30, 35, 35,
                                     use_ctm=True),
                ],
                "width": 210, "height": 140,
            }],
            images={"seal.png": gen.seal_png(160)},
        )
        pdf_bytes = invoice_ofd.ofd_to_pdf_bytes(path)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            page = doc.load_page(0)
            self.assertGreaterEqual(len(page.get_images(full=True)), 1)
            self.assertIn("128.00", flat_text(page))
            nonwhite, dark, red, total = ink_stats(page)
            self.assertGreater(red, 80, (red, total))
            self.assertGreater(nonwhite, 100)
        invoices = core.load_ofd(path)
        self.assertEqual(len(invoices), 1)
        self.assertFalse(invoices[0].is_image_only)
        self.assertEqual(invoices[0].invoice_no, "24312000000123456804")
        self.assertEqual(invoices[0].invoice_date, "2026-04-01")
        self.assertEqual(invoices[0].amount, Decimal("128.00"))
        self.assertNotIn("图片发票", invoices[0].warning)

    def test_image_boundary_without_ctm_renders(self):
        path = self.build(
            "image_boundary.ofd",
            pages=[{
                "objects": [
                    gen.image_object("seal.png", 30, 25, 40, 40,
                                     use_ctm=False),
                ],
                "width": 210, "height": 140,
            }],
            images={"seal.png": gen.seal_png(160)},
        )
        with fitz.open(stream=invoice_ofd.ofd_to_pdf_bytes(path),
                       filetype="pdf") as doc:
            page = doc.load_page(0)
            images = page.get_images(full=True)
            self.assertGreaterEqual(len(images), 1)
            # 图片应落在 PDF 坐标 (30mm,25mm) 起、40mm 见方的区域内。
            bbox = page.get_image_bbox(images[0])
            self.assertAlmostEqual(bbox.x0, 30 * 72 / 25.4, delta=1.0)
            self.assertAlmostEqual(bbox.y0, 25 * 72 / 25.4, delta=1.0)
            self.assertAlmostEqual(bbox.width, 40 * 72 / 25.4, delta=1.5)
            _nonwhite, _dark, red, _total = ink_stats(page)
            self.assertGreater(red, 80)

    def test_image_only_page_requires_manual_amount(self):
        path = self.build(
            "scan_only.ofd",
            pages=[{
                "objects": [gen.image_object("seal.png", 20, 20, 80, 80)],
                "width": 210, "height": 140,
            }],
            images={"seal.png": gen.seal_png(200)},
        )
        self.assertEqual(invoice_ofd.ofd_text_pages(path), [""])
        invoices = core.load_ofd(path)
        self.assertEqual(len(invoices), 1)
        invoice = invoices[0]
        self.assertTrue(invoice.is_image_only)
        self.assertIsNone(invoice.amount)
        self.assertEqual(invoice.invoice_no, "")
        self.assertIn("图片发票", invoice.warning)
        self.assertIn("手动补录", invoice.warning)
        self.assertEqual(invoice.page_count, 1)
        with fitz.open(invoice.render_path) as doc:
            self.assertGreaterEqual(
                len(doc.load_page(0).get_images(full=True)), 1
            )
        totals = core.summarize(invoices)
        self.assertEqual(totals.amount, Decimal("0.00"))
        self.assertEqual(totals.missing_amount_count, 1)

    def test_broken_or_missing_image_does_not_break_page(self):
        path = self.build(
            "broken_image.ofd",
            pages=[{
                "objects": [
                    gen.text_object("电子发票（普通发票）", 20, 20, 5),
                    gen.text_object("价税合计（小写）¥77.00", 20, 35, 4),
                    gen.image_object("broken.png", 80, 40, 30, 30),
                    gen.image_object("missing.png", 120, 40, 30, 30),
                ],
                "width": 210, "height": 140,
            }],
            images={"broken.png": b"this is not a png"},
        )
        pdf_bytes = invoice_ofd.ofd_to_pdf_bytes(path)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            page = doc.load_page(0)
            self.assertEqual(page.get_images(full=True), [])
            self.assertIn("77.00", flat_text(page))
        invoices = core.load_ofd(path)
        self.assertEqual(invoices[0].amount, Decimal("77.00"))
        self.assertFalse(invoices[0].is_image_only)

    def test_empty_page_renders_and_marks_manual_amount(self):
        path = self.build("empty.ofd", pages=[{"objects": []}])
        pdf_bytes = invoice_ofd.ofd_to_pdf_bytes(path)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            self.assertEqual(doc.page_count, 1)
            self.assertEqual(flat_text(doc.load_page(0)), "")
        invoices = core.load_ofd(path)
        self.assertEqual(len(invoices), 1)
        self.assertTrue(invoices[0].is_image_only)
        self.assertIsNone(invoices[0].amount)
        self.assertIn("图片发票", invoices[0].warning)

    def test_paths_and_degenerate_ctm_do_not_crash(self):
        path = self.build(
            "paths.ofd",
            pages=[{
                "objects": [
                    gen.rect_object(12, 12, 120, 40, fill="#E2E8F0",
                                    stroke="#334155", line_width=0.5),
                    gen.line_object(15, 60, 180, 60, color="#B42318", width=0.8),
                    gen.path_object(
                        "M 20 75 L 60 75 L 40 100 C", fill="#DC2626"),
                    gen.text_object("退化矩阵文字", 20, 115, 4.0,
                                    ctm=(0, 0, 0, 0, 0, 0)),
                    gen.path_object("M 10 10 L 40 30", fill="#000000",
                                    ctm=(0, 0, 0, 0, 0, 0)),
                ],
                "width": 210, "height": 140,
            }],
        )
        self.assertIn("退化矩阵文字",
                      core.normalize_text(invoice_ofd.ofd_text_pages(path)[0]))
        pdf_bytes = invoice_ofd.ofd_to_pdf_bytes(path)
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            page = doc.load_page(0)
            self.assertEqual(doc.page_count, 1)
            self.assertGreaterEqual(len(page.get_drawings()), 2)
            self.assertIn("退化矩阵文字", flat_text(page))
            _nonwhite, _dark, red, _total = ink_stats(page)
            self.assertGreater(red, 80)

    def test_archive_paths_are_read_case_insensitively(self):
        path = self.build(
            "upper.ofd",
            pages=[{
                "objects": [
                    gen.text_object("电子发票（普通发票）", 20, 20, 5),
                    gen.text_object("发票号码：24312000000123456805", 20, 32, 3.5),
                    gen.text_object("开票日期：2026年05月01日", 20, 40, 3.5),
                    gen.text_object("价税合计（小写）¥210.00", 20, 52, 4),
                    gen.image_object("seal.png", 140, 30, 30, 30),
                ],
                "width": 210, "height": 140,
            }],
            images={"seal.png": gen.seal_png(120)},
            upper_names=True,
        )
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            self.assertIn("OFD.XML", names)
            self.assertIn("DOC_0/DOCUMENT.XML", names)
            self.assertTrue(all(name == name.upper() for name in names))
        invoices = core.load_ofd(path)
        self.assertEqual(invoices[0].invoice_no, "24312000000123456805")
        self.assertEqual(invoices[0].amount, Decimal("210.00"))
        with fitz.open(invoices[0].render_path) as doc:
            self.assertGreaterEqual(
                len(doc.load_page(0).get_images(full=True)), 1
            )

    def test_invalid_missing_and_encrypted_archives_are_rejected(self):
        bad = self.path("bad.ofd")
        with open(bad, "wb") as handle:
            handle.write(b"this is not a zip archive")
        with self.assertRaises(OfdError) as caught:
            invoice_ofd.ofd_to_pdf_bytes(bad)
        self.assertIn("不是有效的 OFD", str(caught.exception))
        with self.assertRaises(core.InvoiceError) as caught:
            core.load_ofd(bad)
        self.assertIn("不是有效的 OFD", str(caught.exception))

        missing = self.path("does_not_exist.ofd")
        with self.assertRaises(OfdError) as caught:
            invoice_ofd.ofd_to_pdf_bytes(missing)
        self.assertIn("不存在", str(caught.exception))
        with self.assertRaises(core.InvoiceError) as caught:
            core.load_ofd(missing)
        self.assertIn("不存在", str(caught.exception))

        plain = self.build("plain.ofd", pages=[gen.invoice_page()],
                           images={"seal.png": gen.seal_png()})
        locked = self.path("locked.ofd")
        changed = mark_encrypted(plain, locked)
        self.assertGreater(changed, 0)
        with self.assertRaises(OfdError) as caught:
            invoice_ofd.ofd_to_pdf_bytes(locked)
        self.assertIn("已加密", str(caught.exception))
        with self.assertRaises(core.InvoiceError) as caught:
            core.load_ofd(locked)
        self.assertIn("已加密", str(caught.exception))

    def test_archive_resource_limits_are_enforced(self):
        path = self.build("limits.ofd", pages=[gen.invoice_page()],
                          images={"seal.png": gen.seal_png()})
        with mock.patch.object(invoice_ofd, "MAX_ARCHIVE_ENTRIES", 2):
            with self.assertRaises(OfdError) as caught:
                invoice_ofd.ofd_to_pdf_bytes(path)
            self.assertIn("过多条目", str(caught.exception))
            with self.assertRaises(core.InvoiceError) as caught:
                core.load_ofd(path)
            self.assertIn("过多条目", str(caught.exception))
        with mock.patch.object(invoice_ofd, "MAX_ARCHIVE_TOTAL_BYTES", 100):
            with self.assertRaises(OfdError) as caught:
                invoice_ofd.ofd_to_pdf_bytes(path)
            self.assertIn("解压后内容过大", str(caught.exception))
            with self.assertRaises(core.InvoiceError) as caught:
                core.load_ofd(path)
            self.assertIn("解压后内容过大", str(caught.exception))

    def test_unsafe_xml_declarations_are_rejected(self):
        declarations = [
            '<!DOCTYPE Document [<!ELEMENT Document ANY>]>',
            '<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">',
        ]
        for index, declaration in enumerate(declarations):
            with self.subTest(declaration=declaration[:15]):
                path = self.build(
                    "unsafe%d.ofd" % index,
                    pages=[texts_page("价税合计（小写）¥88.00")],
                    doc_doctype=declaration,
                )
                with self.assertRaises(OfdError) as caught:
                    invoice_ofd.ofd_to_pdf_bytes(path)
                self.assertIn("不安全", str(caught.exception))
                with self.assertRaises(core.InvoiceError) as caught:
                    core.load_ofd(path)
                self.assertIn("不安全", str(caught.exception))

    def test_zip_path_traversal_members_are_never_written(self):
        path = self.build(
            "traversal.ofd",
            pages=[texts_page("价税合计（小写）¥55.00")],
            extra_files={
                "../../escape_from_ofd_test.txt": b"outside",
                "../escape2_from_ofd_test.txt": b"outside2",
            },
            sub="nested",
        )
        invoices = core.load_ofd(path)
        self.assertEqual(invoices[0].amount, Decimal("55.00"))
        self.assertFalse(os.path.exists(
            os.path.join(os.path.dirname(self.tmp), "escape_from_ofd_test.txt")
        ))
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp, "escape_from_ofd_test.txt")
        ))
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp, "escape2_from_ofd_test.txt")
        ))
        self.assertEqual(invoice_ofd._norm_rel("Doc_0/Res/../../evil.txt"),
                         "evil.txt")
        self.assertEqual(invoice_ofd._norm_rel("/absolute/evil.txt"),
                         "absolute/evil.txt")
        self.assertEqual(invoice_ofd._join_rel("Doc_0/Pages",
                                               "../../../evil.txt"),
                         "evil.txt")


def _bundled_example():
    return os.path.join(ROOT, "示例发票（虚构）", gen.EXAMPLE_NAME)


@unittest.skipUnless(os.path.isfile(_bundled_example()),
                     "示例 OFD 尚未生成")
class OfdBundledSampleTests(unittest.TestCase):
    def test_bundled_example_is_current_and_fictional(self):
        path = _bundled_example()
        invoices = core.load_ofd(path)
        self.assertEqual(len(invoices), 1)
        invoice = invoices[0]
        self.assertEqual(invoice.invoice_no, "24312000000123456801")
        self.assertEqual(invoice.amount, Decimal("636.00"))
        self.assertFalse(invoice.is_image_only)
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            document = archive.read("Doc_0/Document.xml").decode("utf-8")
            page = archive.read("Doc_0/Pages/Page_0/Content.xml").decode("utf-8")
            self.assertIn("TemplatePage", document)
            self.assertIn("<ofd:Template", page) if "ofd:" in page else \
                self.assertIn("<Template", page)
        with fitz.open(invoice.render_path) as doc:
            page = doc.load_page(0)
            self.assertEqual(doc.page_count, 1)
            self.assertGreaterEqual(len(page.get_images(full=True)), 1)
            self.assertGreaterEqual(len(page.get_drawings()), 4)
            _nonwhite, _dark, red, _total = ink_stats(page)
            self.assertGreater(red, 500)
            self.assertIn("非真实发票", flat_text(page))
            self.assertNotIn("真实发票", flat_text(page).replace("非真实发票", ""))


if __name__ == "__main__":
    unittest.main()
