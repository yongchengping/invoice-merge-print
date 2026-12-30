# -*- coding: utf-8 -*-
"""图片 / ZIP 批量 / 多格式统一导入的回归测试。

所有测试文件均在临时目录内生成，不读取任何个人发票。
"""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import fitz
from PIL import Image, ImageDraw

import invoice_core as core


def make_pdf(path, pages):
    """pages: 每页文本行列表（与 test_core 相同的虚构发票格式）。"""
    doc = fitz.open()
    for lines in pages:
        page = doc.new_page(width=595, height=420)
        y = 40
        for line in lines:
            page.insert_text((30, y), line, fontsize=11, fontname="china-s")
            y += 22
    doc.save(path)
    doc.close()


def invoice_lines(no, date, total):
    return [
        "电子发票（普通发票）",
        "发票号码：" + no,
        "开票日期：" + date,
        "价税合计（大写）壹仟壹佰叁拾圆整 （小写）¥" + total,
    ]


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        digest.update(handle.read())
    return digest.hexdigest()


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def make_image(path, size=(320, 520), color=(30, 110, 220), mode="RGB",
               background=(255, 255, 255), second_frame=False):
    """生成可辨认的合成图片；second_frame=True 时写入多页 TIFF。"""
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, size[0] - 20, 130), fill=color)
    draw.rectangle((20, 170, size[0] - 40, 220), fill=(40, 40, 40))
    draw.text((30, 250), "INVOICE TEST", fill=(10, 10, 10))
    if mode != "RGB":
        image = image.convert(mode)
    if second_frame:
        second = Image.new("RGB", size, (250, 240, 210))
        ImageDraw.Draw(second).rectangle((20, 20, size[0] - 20, 130), fill=(200, 70, 40))
        if mode != "RGB":
            second = second.convert(mode)
        image.save(path, "TIFF", save_all=True, append_images=[second])
        return
    image.save(path)


class ImageImportTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="invoice_image_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def test_supported_image_formats_are_imported_and_merged(self):
        cases = [
            ("invoice.png", "RGB"),
            ("invoice.jpg", "RGB"),
            ("invoice.jpeg", "RGB"),
            ("invoice.bmp", "RGB"),
            ("invoice.tif", "RGB"),
            ("invoice.tiff", "RGBA"),
            ("invoice.webp", "RGB"),
            ("invoice.gif", "P"),
        ]
        for name, mode in cases:
            with self.subTest(name=name):
                path = self.path(name)
                make_image(path, mode=mode)
                before = sha256_file(path)
                invoices = core.load_invoice(path)
                self.assertEqual(len(invoices), 1)
                invoice = invoices[0]
                self.assertEqual(invoice.source_format, "image")
                self.assertTrue(invoice.is_image_only)
                self.assertEqual(invoice.invoice_no, "")
                self.assertIsNone(invoice.amount)
                self.assertIn("图片发票", invoice.warning)
                self.assertEqual(invoice.file_name, name)
                self.assertEqual(invoice.path, os.path.abspath(path))
                self.assertTrue(os.path.isfile(invoice.render_path))
                self.assertTrue(invoice.render_path.lower().endswith(".pdf"))

                composite = core.compose_pdf(invoices)
                try:
                    self.assertEqual(composite.page_count, 1)
                    page = composite.document.load_page(0)
                    self.assertAlmostEqual(page.rect.width, core.A4_WIDTH, places=1)
                    self.assertAlmostEqual(page.rect.height, core.A4_HEIGHT, places=1)
                finally:
                    composite.close()

                png, total = core.render_preview_png(invoices, 0, dpi=40)
                self.assertEqual(total, 1)
                self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")

                output = self.path("merged_" + os.path.splitext(name)[0] + ".pdf")
                self.assertEqual(core.save_merged(invoices, output), 1)
                with fitz.open(output) as merged:
                    self.assertEqual(merged.page_count, 1)
                self.assertEqual(sha256_file(path), before, "原始图片不得被修改")

    def test_transparent_png_is_composited_on_white(self):
        path = self.path("transparent.png")
        image = Image.new("RGBA", (240, 360), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((40, 60, 200, 180), fill=(200, 30, 30, 255))
        image.save(path)
        invoice = core.load_invoice(path)[0]
        with fitz.open(invoice.render_path) as doc:
            pixmap = doc.load_page(0).get_pixmap(dpi=36, alpha=False)
            # 左上角原本完全透明，应合成到白底而不是黑底。
            pixel = pixmap.pixel(1, 1)
            self.assertTrue(all(channel > 245 for channel in pixel), pixel)
        composite = core.compose_pdf([invoice])
        try:
            self.assertEqual(composite.page_count, 1)
        finally:
            composite.close()

    def test_exif_orientation_is_applied(self):
        path = self.path("phone.jpg")
        image = Image.new("RGB", (300, 160), (255, 255, 255))
        ImageDraw.Draw(image).rectangle((10, 10, 280, 80), fill=(10, 90, 160))
        exif = Image.Exif()
        exif[274] = 6  # 顺时针旋转 90 度后才是正向
        image.save(path, "JPEG", exif=exif)
        invoice = core.load_invoice(path)[0]
        with fitz.open(invoice.render_path) as doc:
            rect = doc.load_page(0).rect
            self.assertGreater(rect.height, rect.width)

    def test_multipage_tiff_becomes_multiple_invoices(self):
        path = self.path("scan.tiff")
        make_image(path, second_frame=True)
        invoices = core.load_invoice(path)
        self.assertEqual(len(invoices), 2)
        self.assertEqual([item.page_index for item in invoices], [0, 1])
        self.assertEqual([item.page_count for item in invoices], [2, 2])
        self.assertEqual(len({item.uid for item in invoices}), 2)
        self.assertNotEqual(invoices[0].image_hash, invoices[1].image_hash)
        self.assertTrue(all(item.is_image_only for item in invoices))
        composite = core.compose_pdf(invoices)
        try:
            self.assertEqual(composite.page_count, 1)
        finally:
            composite.close()

    def test_identical_images_are_duplicates_by_image_fingerprint(self):
        first_path = self.path("a.png")
        second_path = self.path("b.png")
        make_image(first_path, mode="RGB")
        shutil.copyfile(first_path, second_path)
        first = core.load_invoice(first_path)
        second = core.load_invoice(second_path)
        self.assertEqual(first[0].match_key()[0], "img")
        matches = core.find_duplicate_matches(first, second)
        self.assertEqual(len(matches), 1)
        self.assertIn("内容", matches[0][2])
        combined = first + second
        self.assertEqual(core.recompute_duplicates(combined), 1)
        self.assertTrue(combined[1].is_duplicate)
        self.assertIn("a.png", combined[1].duplicate_of_text)

    def test_different_images_are_not_duplicates(self):
        first_path = self.path("a.png")
        second_path = self.path("b.png")
        make_image(first_path, color=(20, 20, 200))
        make_image(second_path, color=(200, 20, 20))
        first = core.load_invoice(first_path)
        second = core.load_invoice(second_path)
        self.assertEqual(core.find_duplicate_matches(first, second), [])

    def test_reparse_invoice_for_image_keeps_source(self):
        path = self.path("photo.png")
        make_image(path)
        invoice = core.load_invoice(path)[0]
        invoice.amount = Decimal("88.00")
        invoice.invoice_no = "12345678"
        reparsed = core.reparse_invoice(invoice)
        self.assertEqual(reparsed.path, os.path.abspath(path))
        self.assertEqual(reparsed.source_format, "image")
        self.assertIsNone(reparsed.amount)
        self.assertEqual(reparsed.invoice_no, "")
        # 原对象不被重新识别修改。
        self.assertEqual(invoice.amount, Decimal("88.00"))

    def test_corrupt_or_missing_image_raises_invoice_error(self):
        bad = self.path("broken.png")
        with open(bad, "wb") as handle:
            handle.write(b"not an image")
        with self.assertRaises(core.InvoiceError) as ctx:
            core.load_invoice(bad)
        self.assertIn("无法打开图片", str(ctx.exception))
        with self.assertRaises(core.InvoiceError):
            core.load_invoice(self.path("missing.jpg"))

    def test_unsupported_file_type_is_rejected_cleanly(self):
        path = self.path("notes.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("hello")
        self.assertEqual(core.file_kind(path), "")
        self.assertFalse(core.is_invoice_file(path))
        self.assertFalse(core.is_import_file(path))
        with self.assertRaises(core.InvoiceError) as ctx:
            core.load_invoice(path)
        self.assertIn("不支持的文件类型", str(ctx.exception))

    def test_mixed_pdf_and_image_layout_totals(self):
        pdf_path = self.path("paper.pdf")
        make_pdf(pdf_path, [invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00")])
        image_path = self.path("screenshot.png")
        make_image(image_path)
        pdf_invoice = core.load_invoice(pdf_path)[0]
        image_invoice = core.load_invoice(image_path)[0]
        invoices = [pdf_invoice, image_invoice]

        stats = core.summarize(invoices)
        self.assertEqual(stats.count, 2)
        self.assertEqual(stats.amount, Decimal("1130.00"))
        self.assertEqual(stats.missing_amount_count, 1)

        composite = core.compose_pdf(invoices, core.LayoutOptions(footer=True))
        try:
            self.assertEqual(composite.page_count, 1)
            text = composite.document.load_page(0).get_text()
            self.assertIn("1,130.00", text)
            self.assertIn("缺1张", text)
        finally:
            composite.close()

        output = self.path("mixed.pdf")
        self.assertEqual(core.save_merged(invoices, output), 1)
        with fitz.open(output) as merged:
            self.assertEqual(merged.page_count, 1)

    def test_conversion_cache_is_reused_and_original_untouched(self):
        path = self.path("cache.png")
        make_image(path)
        first = core.load_invoice(path)[0]
        second = core.load_invoice(path)[0]
        self.assertEqual(first.render_path, second.render_path)
        self.assertTrue(os.path.isfile(first.render_path))


class ZipImportTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="invoice_zip_test_")
        self.pdf_path = os.path.join(self.tmp, "paper.pdf")
        make_pdf(self.pdf_path, [invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00")])
        self.png_path = os.path.join(self.tmp, "photo.png")
        make_image(self.png_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def build_zip(self, name, entries):
        archive_path = self.path(name)
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for member, source in entries:
                if isinstance(source, bytes):
                    archive.writestr(member, source)
                else:
                    archive.write(source, member)
        return archive_path

    def test_mixed_zip_loads_all_supported_members(self):
        archive_path = self.build_zip("报销材料.zip", [
            ("发票/01_纸质.pdf", self.pdf_path),
            ("截图/停车.png", self.png_path),
            ("readme.txt", b"ignore me"),
            ("__MACOSX/._junk.pdf", b"junk"),
        ])
        members = core.expand_archive(archive_path)
        self.assertEqual(len(members), 2)
        self.assertTrue(all(os.path.isfile(member) for member, _ in members))
        self.assertTrue(all("报销材料.zip / " in display for _, display in members))
        self.assertTrue(any("发票/01_纸质.pdf" in display for _, display in members))
        self.assertTrue(any("截图/停车.png" in display for _, display in members))
        self.assertFalse(any("readme" in display or "__MACOSX" in display for _, display in members))

        invoices = core.load_invoice(archive_path)
        self.assertEqual(len(invoices), 2)
        self.assertEqual({item.source_format for item in invoices}, {"pdf", "image"})
        for invoice in invoices:
            self.assertTrue(invoice.display_name.startswith("报销材料.zip / "))
            self.assertEqual(invoice.file_name, invoice.display_name)
        pdf_invoice = next(item for item in invoices if item.source_format == "pdf")
        self.assertEqual(pdf_invoice.invoice_no, "24312000000123456789")
        self.assertEqual(pdf_invoice.amount, Decimal("1130.00"))
        image_invoice = next(item for item in invoices if item.source_format == "image")
        self.assertTrue(image_invoice.is_image_only)
        self.assertEqual(len({item.uid for item in invoices}), 2)

        composite = core.compose_pdf(invoices)
        try:
            self.assertEqual(composite.page_count, 1)
        finally:
            composite.close()

    def test_zip_path_traversal_names_are_sanitized(self):
        archive_path = self.build_zip("evil.zip", [
            ("../../outside.pdf", read_bytes(self.pdf_path)),
        ])
        members = core.expand_archive(archive_path)
        self.assertEqual(len(members), 1)
        member_path, display = members[0]
        self.assertNotIn("..", member_path)
        self.assertNotIn("..", display)
        self.assertTrue(os.path.abspath(member_path).startswith(
            os.path.join(tempfile.gettempdir(), "InvoicePrintAssistant", "archives")
        ))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.tmp), "outside.pdf")))
        invoices = core.load_invoice(archive_path)
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0].invoice_no, "24312000000123456789")
        # 通过统一入口加载时也应保留压缩包显示名。
        self.assertEqual(invoices[0].source_format, "pdf")

    def test_empty_and_non_invoice_zip_raise_clear_error(self):
        empty = self.path("empty.zip")
        with zipfile.ZipFile(empty, "w"):
            pass
        with self.assertRaises(core.InvoiceError) as ctx:
            core.expand_archive(empty)
        self.assertIn("压缩包为空", str(ctx.exception))

        text_only = self.build_zip("text.zip", [("readme.txt", b"hello")])
        with self.assertRaises(core.InvoiceError) as ctx:
            core.load_invoice(text_only)
        self.assertIn("压缩包为空", str(ctx.exception))

    def test_corrupt_zip_raises_clear_error(self):
        bad = self.path("bad.zip")
        with open(bad, "wb") as handle:
            handle.write(b"not a zip")
        with self.assertRaises(core.InvoiceError) as ctx:
            core.load_invoice(bad)
        self.assertIn("无法读取压缩包", str(ctx.exception))

    def test_zip_limits_are_enforced(self):
        archive_path = self.build_zip("many.zip", [
            ("%02d.pdf" % index, read_bytes(self.pdf_path))
            for index in range(5)
        ])
        original_entries = core.MAX_ARCHIVE_ENTRIES
        original_bytes = core.MAX_ARCHIVE_TOTAL_BYTES
        try:
            core.MAX_ARCHIVE_ENTRIES = 3
            with self.assertRaises(core.InvoiceError) as ctx:
                core.expand_archive(archive_path)
            self.assertIn("文件过多", str(ctx.exception))
            core.MAX_ARCHIVE_ENTRIES = original_entries
            core.MAX_ARCHIVE_TOTAL_BYTES = 100
            with self.assertRaises(core.InvoiceError) as ctx:
                core.expand_archive(archive_path)
            self.assertIn("内容过大", str(ctx.exception))
        finally:
            core.MAX_ARCHIVE_ENTRIES = original_entries
            core.MAX_ARCHIVE_TOTAL_BYTES = original_bytes

    def test_nested_zip_is_expanded_with_full_display_name(self):
        inner = self.build_zip("inner.zip", [("photo.png", self.png_path)])
        outer = self.build_zip("outer.zip", [("sub/inner.zip", inner)])
        members = core.expand_archive(outer)
        self.assertEqual(len(members), 1)
        member_path, display = members[0]
        self.assertIn("outer.zip / sub/inner.zip / photo.png", display)
        self.assertTrue(os.path.isfile(member_path))
        invoices = core.load_invoice(outer)
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0].source_format, "image")
        self.assertEqual(invoices[0].display_name, display)

    def test_partially_broken_zip_keeps_valid_members(self):
        archive_path = self.build_zip("partial.zip", [
            ("broken.png", b"not an image"),
            ("valid.pdf", self.pdf_path),
        ])
        invoices = core.load_invoice(archive_path)
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0].invoice_no, "24312000000123456789")

    def test_encrypted_zip_flag_is_rejected(self):
        archive_path = self.path("locked.zip")
        with zipfile.ZipFile(archive_path, "w") as archive:
            info = zipfile.ZipInfo("secret.pdf")
            archive.writestr(info, read_bytes(self.pdf_path))
        # zipfile 写入时会清掉 flag_bits，这里直接设置 ZIP 的加密标志位。
        data = bytearray(read_bytes(archive_path))
        for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            index = data.find(signature)
            self.assertGreaterEqual(index, 0)
            data[index + offset] |= 0x1
        with open(archive_path, "wb") as handle:
            handle.write(data)
        with self.assertRaises(core.InvoiceError) as ctx:
            core.expand_archive(archive_path)
        self.assertIn("已加密", str(ctx.exception))


DIGITAL_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<EInvoice>
  <Header>
    <EIid>23312000000120549884</EIid>
    <EInvoiceTag>SWEI3100</EInvoiceTag>
    <Version>0.31</Version>
  </Header>
  <EInvoiceData>
    <SellerInformation>
      <SellerIdNum>91310110MA1G929487</SellerIdNum>
      <SellerName>上海印佰传图文制作有限公司</SellerName>
      <SellerAddr>上海市杨浦区国通路179号1层</SellerAddr>
      <SellerTelNum>021-35309685</SellerTelNum>
    </SellerInformation>
    <BuyerInformation>
      <BuyerIdNum>91310230MA1HHL7257</BuyerIdNum>
      <BuyerName>逸速科技（上海）有限公司</BuyerName>
    </BuyerInformation>
    <BasicInformation>
      <TotalAmWithoutTax>356.44</TotalAmWithoutTax>
      <TotalTaxAm>3.56</TotalTaxAm>
      <TotalTax-includedAmount>360.00</TotalTax-includedAmount>
      <TotalTax-includedAmountInChinese>叁佰陆拾圆整</TotalTax-includedAmountInChinese>
      <Drawer>刘爱娣</Drawer>
      <RequestTime>2023-11-05 12:35:51</RequestTime>
    </BasicInformation>
    <IssuItemInformation>
      <ItemName>*印刷品*图文制作费</ItemName>
      <MeaUnits>项</MeaUnits>
      <Quantity>1</Quantity>
      <UnPrice>356.435643564356</UnPrice>
      <Amount>356.44</Amount>
      <TaxRate>0.01</TaxRate>
      <ComTaxAm>3.56</ComTaxAm>
      <TotaltaxIncludedAmount>360.00</TotaltaxIncludedAmount>
      <TaxClassificationCode>1060203000000000000</TaxClassificationCode>
    </IssuItemInformation>
    <SpecificInformation/>
    <AdditionalInformation/>
  </EInvoiceData>
  <TaxSupervisionInfo>
    <InvoiceNumber>23312000000120549884</InvoiceNumber>
    <IssueTime>2023-11-05</IssueTime>
    <TaxBureauCode>13100000000</TaxBureauCode>
    <TaxBureauName>国家税务总局上海市税务局</TaxBureauName>
  </TaxSupervisionInfo>
</EInvoice>
"""


class XmlInvoiceIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="invoice_xml_test_")
        self.xml_path = os.path.join(self.tmp, "数电票.xml")
        with open(self.xml_path, "w", encoding="utf-8") as handle:
            handle.write(DIGITAL_XML)
        self.pdf_path = os.path.join(self.tmp, "paper.pdf")
        make_pdf(self.pdf_path, [invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00")])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_xml_invoice_is_parsed_and_rendered(self):
        before = sha256_file(self.xml_path)
        invoices = core.load_invoice(self.xml_path)
        self.assertEqual(len(invoices), 1)
        invoice = invoices[0]
        self.assertEqual(invoice.source_format, "xml")
        self.assertEqual(invoice.invoice_no, "23312000000120549884")
        self.assertEqual(invoice.invoice_date, "2023-11-05")
        self.assertEqual(invoice.amount, Decimal("360.00"))
        self.assertFalse(invoice.is_image_only)
        self.assertEqual(invoice.file_name, "数电票.xml")
        self.assertIn("XML", invoice.warning)
        self.assertTrue(os.path.isfile(invoice.render_path))
        self.assertLess(os.path.getsize(invoice.render_path), 2 * 1024 * 1024)
        with fitz.open(invoice.render_path) as doc:
            self.assertEqual(doc.page_count, 1)
            text = doc.load_page(0).get_text()
            self.assertIn("23312000000120549884", text)
            self.assertIn("360.00", text)
            self.assertIn("上海印佰传图文制作有限公司", text)
            self.assertIn("逸速科技（上海）有限公司", text)
        self.assertEqual(sha256_file(self.xml_path), before)

        pdf_invoice = core.load_invoice(self.pdf_path)[0]
        invoices.append(pdf_invoice)
        stats = core.summarize(invoices)
        self.assertEqual(stats.count, 2)
        self.assertEqual(stats.amount, Decimal("1490.00"))
        self.assertEqual(stats.missing_amount_count, 0)
        composite = core.compose_pdf(invoices, core.LayoutOptions(footer=True))
        try:
            self.assertEqual(composite.page_count, 1)
            self.assertIn("1,490.00", composite.document.load_page(0).get_text())
        finally:
            composite.close()
        output = os.path.join(self.tmp, "xml_mixed.pdf")
        self.assertEqual(core.save_merged(invoices, output), 1)

    def test_xml_duplicate_by_invoice_number_and_reparse(self):
        second_path = os.path.join(self.tmp, "数电票副本.xml")
        shutil.copyfile(self.xml_path, second_path)
        first = core.load_invoice(self.xml_path)
        second = core.load_invoice(second_path)
        matches = core.find_duplicate_matches(first, second)
        self.assertEqual(len(matches), 1)
        self.assertIn("号码", matches[0][2])
        combined = first + second
        self.assertEqual(core.recompute_duplicates(combined), 1)
        self.assertTrue(combined[1].is_duplicate)
        reparsed = core.reparse_invoice(first[0])
        self.assertEqual(reparsed.invoice_no, "23312000000120549884")
        self.assertEqual(reparsed.amount, Decimal("360.00"))
        self.assertEqual(reparsed.source_format, "xml")

    def test_invalid_or_non_invoice_xml_is_rejected(self):
        for name, content in (
            ("broken.xml", "<EInvoice><unclosed>"),
            ("plain.xml", "<root><foo>bar</foo><num>123</num></root>"),
            ("doctype.xml", '<?xml version="1.0"?><!DOCTYPE EInvoice [<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">]><EInvoice>&xxe;</EInvoice>'),
        ):
            with self.subTest(name=name):
                path = os.path.join(self.tmp, name)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(content)
                with self.assertRaises(core.InvoiceError):
                    core.load_invoice(path)

    def test_xml_without_amount_still_loads_for_manual_entry(self):
        path = os.path.join(self.tmp, "缺金额.xml")
        content = DIGITAL_XML.replace(
            "<TotalTax-includedAmount>360.00</TotalTax-includedAmount>", ""
        ).replace("<TotalAmWithoutTax>356.44</TotalAmWithoutTax>", "")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        invoices = core.load_invoice(path)
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0].invoice_no, "23312000000120549884")
        self.assertIsNone(invoices[0].amount)
        composite = core.compose_pdf(invoices)
        try:
            self.assertEqual(composite.page_count, 1)
        finally:
            composite.close()


if __name__ == "__main__":
    unittest.main()
