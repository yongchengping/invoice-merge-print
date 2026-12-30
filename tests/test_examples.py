# -*- coding: utf-8 -*-
"""随附虚构示例文件的完整性测试（PDF / OFD / XML / 图片 / ZIP）。"""

import os
import sys
import tempfile
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import fitz

import invoice_core as core

FOLDER = os.path.join(ROOT, "示例发票（虚构）")
XML_NAME = "08_XML示例_星河网络_1200.00.xml"
ZIP_NAME = "11_示例压缩包.zip"
IMAGE_NAMES = (
    "09_图片示例_PNG_无OCR_需手动补录.png",
    "10_图片示例_JPG_无OCR_需手动补录.jpg",
)


class BundledExamplesTests(unittest.TestCase):

    def _load_all(self):
        invoices = []
        for name in sorted(os.listdir(FOLDER)):
            path = os.path.join(FOLDER, name)
            if os.path.isfile(path):
                invoices.extend(core.load_invoice(path))
        return invoices

    def test_bundled_samples_cover_all_formats_and_totals(self):
        invoices = self._load_all()
        formats = {}
        for invoice in invoices:
            formats[invoice.source_format] = formats.get(invoice.source_format, 0) + 1
        self.assertEqual(
            formats, {"pdf": 8, "ofd": 1, "xml": 1, "image": 2}
        )
        self.assertEqual(len(invoices), 12)
        stats = core.summarize(invoices)
        self.assertEqual(stats.count, 12)
        self.assertEqual(stats.amount, Decimal("11897.00"))
        self.assertEqual(stats.missing_amount_count, 2)
        self.assertEqual(core.recompute_duplicates(invoices), 1)
        duplicates = [item for item in invoices if item.is_duplicate]
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0].invoice_no, "24312000000123456789")
        self.assertIn("重复发票示例", os.path.basename(duplicates[0].path))

    def test_xml_sample_is_loaded_and_rendered_as_fictional_invoice(self):
        path = os.path.join(FOLDER, XML_NAME)
        with open(path, "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("本文件为软件演示用虚构发票", source)
        invoices = core.load_invoice(path)
        self.assertEqual(len(invoices), 1)
        invoice = invoices[0]
        self.assertEqual(invoice.source_format, "xml")
        self.assertEqual(invoice.invoice_no, "24312000000123456802")
        self.assertEqual(invoice.invoice_date, "2026-01-22")
        self.assertEqual(invoice.amount, Decimal("1200.00"))
        self.assertIn("XML", invoice.warning)
        self.assertTrue(os.path.isfile(invoice.render_path))
        with fitz.open(invoice.render_path) as doc:
            self.assertEqual(doc.page_count, 1)
            text = doc.load_page(0).get_text()
        self.assertIn("南京星河网络科技有限公司", text)
        self.assertIn("宁波恒达贸易有限公司", text)
        self.assertIn("1,200.00", text)
        self.assertIn("虚构发票", text)

    def test_image_samples_are_marked_image_only_without_ocr(self):
        for name in IMAGE_NAMES:
            with self.subTest(name=name):
                self.assertIn("无OCR", name)
                self.assertIn("需手动补录", name)
                invoices = core.load_invoice(os.path.join(FOLDER, name))
                self.assertEqual(len(invoices), 1)
                invoice = invoices[0]
                self.assertEqual(invoice.source_format, "image")
                self.assertTrue(invoice.is_image_only)
                self.assertEqual(invoice.invoice_no, "")
                self.assertEqual(invoice.invoice_date, "")
                self.assertIsNone(invoice.amount)
                self.assertTrue(invoice.warning)
                # 无 OCR：必须由用户手动补录后才能计入合计。
                invoice.amount = Decimal("88.50")
                self.assertEqual(core.summarize([invoice]).amount, Decimal("88.50"))

    def test_zip_sample_expands_unique_invoices_including_nested_archive(self):
        invoices = core.load_invoice(os.path.join(FOLDER, ZIP_NAME))
        self.assertEqual(len(invoices), 2)
        by_number = {item.invoice_no: item for item in invoices}
        self.assertEqual(
            set(by_number),
            {"24312000000123456803", "24312000000123456804"},
        )
        self.assertEqual(by_number["24312000000123456803"].amount, Decimal("318.00"))
        self.assertEqual(by_number["24312000000123456804"].amount, Decimal("420.00"))
        self.assertEqual(by_number["24312000000123456803"].invoice_date, "2026-01-25")
        self.assertEqual(by_number["24312000000123456804"].invoice_date, "2026-01-28")
        for item in invoices:
            self.assertTrue(item.display_name.startswith(ZIP_NAME + " / "))
            self.assertEqual(item.source_format, "pdf")
        nested = by_number["24312000000123456804"].display_name
        self.assertIn("内层/示例_培训服务_420.00.zip / ", nested)
        self.assertTrue(
            by_number["24312000000123456803"].display_name.startswith(
                ZIP_NAME + " / 示例_设备维保_318.00.pdf"
            )
        )
        self.assertEqual(core.recompute_duplicates(invoices), 0)

    def test_all_samples_can_be_merged_into_one_pdf(self):
        invoices = self._load_all()
        composite = core.compose_pdf(invoices, core.LayoutOptions(footer=True))
        try:
            self.assertEqual(composite.page_count, 6)
            text = "".join(
                composite.document.load_page(index).get_text()
                for index in range(composite.page_count)
            )
        finally:
            composite.close()
        self.assertIn("11,897.00", text)
        self.assertIn("南京星河网络科技有限公司", text)
        with tempfile.TemporaryDirectory() as outdir:
            output = os.path.join(outdir, "all_examples.pdf")
            self.assertEqual(core.save_merged(invoices, output), 6)
            with fitz.open(output) as doc:
                self.assertEqual(doc.page_count, 6)


if __name__ == "__main__":
    unittest.main()
