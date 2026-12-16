# -*- coding: utf-8 -*-
"""核心逻辑自动化测试。运行：python -m unittest discover -s tests -v"""

import os
import shutil
import sys
import tempfile
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz

import invoice_core as core


def make_pdf(path, pages, encrypt_password=None):
    """pages: 每页文本行列表。"""
    doc = fitz.open()
    for lines in pages:
        page = doc.new_page(width=595, height=420)
        y = 40
        for line in lines:
            page.insert_text((30, y), line, fontsize=11, fontname="china-s")
            y += 22
    kwargs = {}
    if encrypt_password:
        kwargs = dict(
            encryption=fitz.PDF_ENCRYPT_AES_256,
            owner_pw="ownerpass",
            user_pw=encrypt_password,
        )
    doc.save(path, **kwargs)
    doc.close()


def invoice_lines(no, date, total, include_no=True):
    lines = ["电子发票（普通发票）"]
    if include_no:
        lines.append("发票号码：" + no)
    lines.append("开票日期：" + date)
    lines.append("购买方名称：测试购买方有限公司")
    lines.append("销售方名称：测试销售方有限公司")
    lines.append("项目名称 金额 税率 税额")
    lines.append("信息技术服务 1,000.00 13% 130.00")
    lines.append("合计 ¥1,000.00 ¥130.00")
    lines.append("价税合计（大写）壹仟壹佰叁拾圆整 （小写）¥" + total)
    return lines


class ParserTests(unittest.TestCase):

    def test_new_einvoice(self):
        text = (
            "电子发票（普通发票）\n"
            "发票号码：24312000000123456789\n"
            "开票日期：2026年01月06日\n"
            "合计 ¥1,000.00 ¥60.00\n"
            "价税合计（大写）壹仟零陆拾圆整 （小写）¥1,060.00\n"
        )
        no, date, amount, warning = core.parse_invoice_text(text)
        self.assertEqual(no, "24312000000123456789")
        self.assertEqual(date, "2026-01-06")
        self.assertEqual(amount, Decimal("1060.00"))
        self.assertEqual(warning, "")

    def test_spaced_digits(self):
        text = (
            "发票号码：2 4 3 1 2 0 0 0 0 0 0 1 2 3 4 5 6 7 8 9\n"
            "开票日期：2 0 2 4 年0 5 月2 0 日\n"
            "价税合计（大写）壹仟壹佰叁拾圆整 （小写）¥ 1 , 1 3 0 . 0 0"
        )
        no, date, amount, _ = core.parse_invoice_text(text)
        self.assertEqual(no, "24312000000123456789")
        self.assertEqual(date, "2024-05-20")
        self.assertEqual(amount, Decimal("1130.00"))

    def test_old_vat_invoice(self):
        text = (
            "浙江增值税电子普通发票\n"
            "发票代码：033001900111\n"
            "发票号码：12345678\n"
            "开票日期：2023年12月01日\n"
            "合计 ￥2,000.00 ￥260.00\n"
            "价税合计（大写）贰仟贰佰陆拾圆整 （小写）￥2,260.00\n"
        )
        no, date, amount, _ = core.parse_invoice_text(text)
        self.assertEqual(no, "12345678")
        self.assertEqual(date, "2023-12-01")
        self.assertEqual(amount, Decimal("2260.00"))

    def test_full_width_digits(self):
        text = (
            "发票号码：２４３１２００００００１２３４５６７８９\n"
            "开票日期：２０２６年０１月０６日\n"
            "价税合计（小写）￥１，１３０．００"
        )
        no, date, amount, _ = core.parse_invoice_text(text)
        self.assertEqual(no, "24312000000123456789")
        self.assertEqual(date, "2026-01-06")
        self.assertEqual(amount, Decimal("1130.00"))

    def test_negative_red_invoice(self):
        text = (
            "发票号码：24312000000123456789\n"
            "开票日期：2026年01月06日\n"
            "价税合计（大写）负壹仟壹佰叁拾圆整 （小写）¥-1,130.00"
        )
        _, _, amount, _ = core.parse_invoice_text(text)
        self.assertEqual(amount, Decimal("-1130.00"))

    def test_uses_total_not_tax(self):
        text = (
            "发票号码：24312000000123456789\n"
            "合计 ¥10,000.00 ¥1,300.00\n"
            "价税合计（大写）壹万壹仟叁佰圆整 （小写）¥11,300.00"
        )
        _, _, amount, _ = core.parse_invoice_text(text)
        self.assertEqual(amount, Decimal("11300.00"))

    def test_no_amount(self):
        no, date, amount, _ = core.parse_invoice_text("发票号码：24312000000123456789")
        self.assertEqual(no, "24312000000123456789")
        self.assertEqual(date, "")
        self.assertIsNone(amount)

    def test_multiple_invoice_warning(self):
        text = (
            "发票号码：24312000000123456789\n"
            "发票号码：24312000000123456790\n"
            "价税合计（小写）¥1,130.00"
        )
        _, _, _, warning = core.parse_invoice_text(text)
        self.assertIn("多张", warning)

    def test_glued_number_and_date_from_visual_sorting(self):
        # 视觉排序后，标签先出现，20 位号码后直接粘着 4 位年份。
        text = (
            "电子发票（普通发票） 开票日期: 发票号码: "
            "26322000007141925596" "2026年08月29日 "
            "价税合计（大写）壹佰伍拾圆整（小写）¥150.00"
        )
        no, date, amount, _ = core.parse_invoice_text(text)
        self.assertEqual(no, "26322000007141925596")
        self.assertEqual(date, "2026-08-29")
        self.assertEqual(amount, Decimal("150.00"))

    def test_reordered_chinese_date_and_fill_date_label(self):
        _, date, _, _ = core.parse_invoice_text("开票日期:2025年08月日18 价税合计（小写）¥88.00")
        self.assertEqual(date, "2025-08-18")
        _, date, _, _ = core.parse_invoice_text("航空运输电子客票行程单 填开日期：2026年09月15日")
        self.assertEqual(date, "2026-09-15")

    def test_merge_uses_raw_order_only_to_fill_missing_fields(self):
        primary = ("", "2026-01-06", Decimal("1.00"), "")
        fallback = ("24312000000123456789", "", None, "")
        self.assertEqual(
            core._merge_parse_results(primary, fallback),
            ("24312000000123456789", "2026-01-06", Decimal("1.00"), ""),
        )

    def test_itinerary_cny_total_and_toll_invoice_amount(self):
        _, _, amount, _ = core.parse_invoice_text(
            "航空运输电子客票行程单 填开日期：2026年09月15日 合计 CNY100.00 CNY6.00 CNY106.00"
        )
        self.assertEqual(amount, Decimal("106.00"))
        _, _, amount, _ = core.parse_invoice_text("通行费电子行程单 发票金额：12.34")
        self.assertEqual(amount, Decimal("12.34"))

    def test_page_amount_formats(self):
        self.assertEqual(
            core.format_page_amount(Decimal("0"), 0, 0), "—"
        )
        self.assertEqual(
            core.format_page_amount(Decimal("0"), 2, 2), "未识别"
        )
        self.assertEqual(
            core.format_page_amount(Decimal("100"), 1, 2), "¥100.00（缺1张）"
        )
        self.assertEqual(
            core.format_money(Decimal("1234.5")), "¥1,234.50"
        )


class PdfTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="invoice_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def test_export_rejects_source_path(self):
        source = self.path("invoice.pdf")
        make_pdf(source, [invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00")])
        invoices = core.load_pdf(source)
        with open(source, "rb") as handle:
            before = handle.read()
        with self.assertRaisesRegex(core.InvoiceError, "不能覆盖原始发票"):
            core.save_merged(invoices, self.path(os.path.join(".", "invoice.pdf")))
        with open(source, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_load_multipage(self):
        path = self.path("multi.pdf")
        make_pdf(path, [
            invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00"),
            invoice_lines("24312000000123456790", "2026年01月08日", "2,260.00"),
        ])
        invoices = core.load_pdf(path)
        self.assertEqual(len(invoices), 2)
        self.assertEqual(invoices[0].invoice_no, "24312000000123456789")
        self.assertEqual(invoices[0].page_count, 2)
        self.assertEqual(invoices[1].invoice_date, "2026-01-08")
        self.assertEqual(invoices[1].amount, Decimal("2260.00"))

    def test_encrypted_pdf(self):
        path = self.path("secret.pdf")
        make_pdf(path, [invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00")],
                 encrypt_password="123456")
        with self.assertRaises(core.PdfPasswordRequired):
            core.load_pdf(path)
        with self.assertRaises(core.PdfPasswordWrong):
            core.load_pdf(path, "wrong")
        invoices = core.load_pdf(path, "123456")
        self.assertEqual(invoices[0].amount, Decimal("1130.00"))

    def test_load_scrambled_text_blocks_like_real_export(self):
        path = self.path("wps_split_blocks.pdf")
        doc = fitz.open()
        page = doc.new_page(width=700, height=397)
        # 模拟 WPS 导出的真实电子发票：先写入数值，再写入标签，默认内容顺序错位。
        page.insert_text((192, 24), "电子发票（普通发票）", fontsize=20, fontname="china-s")
        page.insert_text((482, 38), "24312000000123456789", fontsize=9, fontname="china-s")
        page.insert_text((482, 55), "2026年08月28日", fontsize=9, fontname="china-s")
        page.insert_text((447, 284), "¥130.45", fontsize=11, fontname="china-s")
        page.insert_text((438, 38), "发票号码：", fontsize=9, fontname="china-s")
        page.insert_text((438, 55), "开票日期：", fontsize=9, fontname="china-s")
        page.insert_text((407, 285), "（小写）", fontsize=9, fontname="china-s")
        page.insert_text((48, 285), "价税合计（大写）", fontsize=9, fontname="china-s")
        page.insert_text((178, 283), "壹佰叁拾圆肆角伍分", fontsize=9, fontname="china-s")
        doc.save(path)
        raw = page.get_text("text")
        doc.close()
        self.assertEqual(core.extract_invoice_no(core.normalize_text(raw).replace(" ", "").replace("\n", "")), "")
        invoice = core.load_pdf(path)[0]
        self.assertEqual(invoice.invoice_no, "24312000000123456789")
        self.assertEqual(invoice.invoice_date, "2026-08-28")
        self.assertEqual(invoice.amount, Decimal("130.45"))

    def test_rotated_invoice_pages(self):
        for rotation in (90, 180, 270):
            with self.subTest(rotation=rotation):
                path = self.path("rotated_%d.pdf" % rotation)
                make_pdf(path, [invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00")])
                doc = fitz.open(path)
                doc[0].set_rotation(rotation)
                rotated = self.path("rotated_saved_%d.pdf" % rotation)
                doc.save(rotated)
                doc.close()
                invoice = core.load_pdf(rotated)[0]
                self.assertEqual(invoice.invoice_no, "24312000000123456789")
                self.assertEqual(invoice.invoice_date, "2026-01-06")
                self.assertEqual(invoice.amount, Decimal("1130.00"))

    def test_duplicate_by_invoice_number(self):
        path1 = self.path("a.pdf")
        path2 = self.path("b.pdf")
        lines = invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00")
        make_pdf(path1, [lines])
        make_pdf(path2, [lines])
        first = core.load_pdf(path1)
        second = core.load_pdf(path2)
        matches = core.find_duplicate_matches(first, second)
        self.assertEqual(len(matches), 1)
        self.assertIn("号码", matches[0][2])
        combined = first + second
        count = core.recompute_duplicates(combined)
        self.assertEqual(count, 1)
        self.assertTrue(combined[1].is_duplicate)
        self.assertIn("a.pdf", combined[1].duplicate_of_text)

    def test_duplicate_by_content_without_number(self):
        path1 = self.path("scan1.pdf")
        path2 = self.path("scan2.pdf")
        lines = invoice_lines("", "2026年01月06日", "1,130.00", include_no=False)
        make_pdf(path1, [lines])
        make_pdf(path2, [lines])
        first = core.load_pdf(path1)
        second = core.load_pdf(path2)
        self.assertEqual(first[0].invoice_no, "")
        matches = core.find_duplicate_matches(first, second)
        self.assertEqual(len(matches), 1)
        self.assertIn("内容", matches[0][2])

    def test_compose_layout_and_totals(self):
        path = self.path("five.pdf")
        amounts = ["1,130.00", "2,260.00", "565.00", "3,390.00", "848.00"]
        pages = []
        for index, amount in enumerate(amounts):
            pages.append(
                invoice_lines(
                    "2431200000012345678%d" % index,
                    "2026年01月%02d日" % (index + 1),
                    amount,
                )
            )
        make_pdf(path, pages)
        invoices = core.load_pdf(path)
        plans = core.plan_pages(invoices)
        self.assertEqual(len(plans), 3)
        self.assertEqual(plans[0].total, Decimal("3390.00"))
        self.assertEqual(plans[1].total, Decimal("3955.00"))
        self.assertEqual(plans[2].total, Decimal("848.00"))
        self.assertIsNone(plans[2].bottom)

        composite = core.compose_pdf(
            invoices, core.LayoutOptions(cut_line=True, footer=True)
        )
        try:
            self.assertEqual(composite.page_count, 3)
            self.assertIn("Artifex", composite.document.metadata["producer"])
            page = composite.document.load_page(0)
            self.assertAlmostEqual(page.rect.width, core.A4_WIDTH, places=1)
            self.assertAlmostEqual(page.rect.height, core.A4_HEIGHT, places=1)
            text = page.get_text()
            self.assertIn("本页金额", text)
            self.assertIn("3,390.00", text)
            self.assertIn("8,193.00", text)
            blocks = [
                block
                for block in page.get_text("blocks")
                if block[4].strip() and "本页金额" not in block[4]
            ]
            centers = [(block[1] + block[3]) / 2.0 for block in blocks]
            self.assertTrue(any(center < core.A4_HEIGHT / 2 for center in centers))
            self.assertTrue(any(center > core.A4_HEIGHT / 2 for center in centers))
            self.assertTrue(len(page.get_drawings()) > 0)
        finally:
            composite.close()

    def test_save_and_preview(self):
        path = self.path("two.pdf")
        make_pdf(path, [
            invoice_lines("24312000000123456789", "2026年01月06日", "1,130.00"),
            invoice_lines("24312000000123456790", "2026年01月08日", "2,260.00"),
        ])
        invoices = core.load_pdf(path)
        output = self.path("merged.pdf")
        pages = core.save_merged(invoices, output)
        self.assertEqual(pages, 1)
        self.assertTrue(os.path.getsize(output) > 1000)
        with open(output, "rb") as handle:
            self.assertEqual(handle.read(4), b"%PDF")

        png, total = core.render_preview_png(invoices, 0)
        self.assertEqual(total, 1)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")

    def test_empty_invoices(self):
        composite = core.compose_pdf([])
        try:
            self.assertEqual(composite.page_count, 0)
        finally:
            composite.close()
        with self.assertRaises(core.InvoiceError):
            core.save_merged([], self.path("empty.pdf"))

    def test_orientation_and_one_per_page(self):
        path = self.path("layout.pdf")
        make_pdf(path, [
            invoice_lines("24312000000123456781", "2026年01月01日", "100.00"),
            invoice_lines("24312000000123456782", "2026年01月02日", "200.00"),
            invoice_lines("24312000000123456783", "2026年01月03日", "300.00"),
        ])
        invoices = core.load_pdf(path)

        landscape = core.LayoutOptions(
            orientation="landscape", arrangement="vertical", per_page=2,
            footer=False,
        )
        composite = core.compose_pdf(invoices, landscape)
        try:
            self.assertEqual(composite.page_count, 2)
            page = composite.document.load_page(0)
            self.assertGreater(page.rect.width, page.rect.height)
        finally:
            composite.close()

        one = core.LayoutOptions(per_page=1, footer=False)
        composite = core.compose_pdf(invoices, one)
        try:
            self.assertEqual(composite.page_count, 3)
        finally:
            composite.close()

        summaries = core.build_page_summaries(invoices, per_page=1)
        self.assertEqual(len(summaries), 3)
        self.assertEqual(summaries[1].page_total, Decimal("200.00"))
        self.assertIsNone(summaries[1].bottom)

    def test_horizontal_arrangement(self):
        path = self.path("horizontal.pdf")
        make_pdf(path, [
            invoice_lines("24312000000123456781", "2026年01月01日", "100.00"),
            invoice_lines("24312000000123456782", "2026年01月02日", "200.00"),
        ])
        invoices = core.load_pdf(path)
        options = core.LayoutOptions(
            orientation="landscape", arrangement="horizontal", per_page=2,
            footer=False, cut_line=False,
        )
        composite = core.compose_pdf(invoices, options)
        try:
            page = composite.document.load_page(0)
            centers = [
                (block[0] + block[2]) / 2.0
                for block in page.get_text("blocks")
                if block[4].strip()
            ]
            half = page.rect.width / 2.0
            self.assertTrue(any(center < half for center in centers))
            self.assertTrue(any(center > half for center in centers))
        finally:
            composite.close()

    def test_paper_sizes(self):
        path = self.path("paper.pdf")
        make_pdf(path, [
            invoice_lines("24312000000123456781", "2026年01月01日", "100.00"),
        ])
        invoices = core.load_pdf(path)
        for paper, expected in (
            ("A5", (419.5, 595.3)),
            ("Letter", (612.0, 792.0)),
            ("Legal", (612.0, 1008.0)),
        ):
            composite = core.compose_pdf(
                invoices,
                core.LayoutOptions(paper_size=paper, per_page=1, footer=False),
            )
            try:
                page = composite.document.load_page(0)
                self.assertAlmostEqual(page.rect.width, expected[0], places=0)
                self.assertAlmostEqual(page.rect.height, expected[1], places=0)
            finally:
                composite.close()


if __name__ == "__main__":
    unittest.main()
