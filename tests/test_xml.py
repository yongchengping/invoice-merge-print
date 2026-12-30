# -*- coding: utf-8 -*-
"""XML 电子发票解析与打印页生成的回归测试。

所有 XML 均由测试在临时目录内构造，不含任何真实发票数据。
"""
import codecs
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from decimal import Decimal
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import fitz

import invoice_core as core
import invoice_xml
from invoice_xml import XmlInvoiceError, load_xml_data, xml_to_pdf_bytes

from test_formats import DIGITAL_XML


def old_style_xml(no="00123456789012345678", date="20200102", amount="113.00",
                  items=None):
    """虚构旧版税控电子发票 XML（Fphm/Kprq/Jshj + Mx/Item）。"""
    if items is None:
        items = [
            {
                "Hwlwmc": "测试服务费", "Ggxh": "标准", "Dw": "次", "Sl": "2",
                "Dj": "50.00", "Je": "100.00", "Slv": "0.13", "Se": "13.00",
            },
        ]
    rows = []
    for item in items:
        rows.append("<Item>" + "".join(
            "<%s>%s</%s>" % (key, value, key) for key, value in item.items()
        ) + "</Item>")
    return (
        '<?xml version="1.0" encoding="GBK"?>'
        "<Kp><Fpdm>031001900111</Fpdm><Fphm>%s</Fphm><Kprq>%s</Kprq>"
        "<Jshj>%s</Jshj><Hjje>100.00</Hjje><Hjse>13.00</Hjse>"
        "<GmfMc>测试购买方有限公司</GmfMc><GmfNsrsbh>91310000TESTBUYER1</GmfNsrsbh>"
        "<XsfMc>测试销售方有限公司</XsfMc><XsfNsrsbh>91310000TESTSELLER</XsfNsrsbh>"
        "<Kpr>测试开票人</Kpr><Mx>%s</Mx></Kp>"
        % (no, date, amount, "".join(rows))
    )


def digital_with_items(items):
    """以数电票结构生成含任意条明细的 XML。"""
    rows = []
    for index, item in enumerate(items, 1):
        rows.append(
            "<IssuItemInformation>"
            "<ItemName>%s</ItemName><MeaUnits>项</MeaUnits>"
            "<Quantity>1</Quantity><UnPrice>1.00</UnPrice><Amount>1.00</Amount>"
            "<TaxRate>0.13</TaxRate><ComTaxAm>0.13</ComTaxAm>"
            "<TotaltaxIncludedAmount>1.13</TotaltaxIncludedAmount>"
            "<TaxClassificationCode>1060203000000000000</TaxClassificationCode>"
            "</IssuItemInformation>" % item
        )
    return (
        "<EInvoice><Header><EIid>23312000000120549999</EIid></Header>"
        "<EInvoiceData><SellerInformation>"
        "<SellerIdNum>91310110MA1G929487</SellerIdNum>"
        "<SellerName>测试销售方有限公司</SellerName></SellerInformation>"
        "<BuyerInformation><BuyerIdNum>91310230MA1HHL7257</BuyerIdNum>"
        "<BuyerName>测试购买方有限公司</BuyerName></BuyerInformation>"
        "<BasicInformation><TotalAmWithoutTax>%s</TotalAmWithoutTax>"
        "<TotalTaxAm>%s</TotalTaxAm><TotalTax-includedAmount>%s</TotalTax-includedAmount>"
        "<TotalTax-includedAmountInChinese>测试大写金额</TotalTax-includedAmountInChinese>"
        "<Drawer>测试开票人</Drawer><RequestTime>2024-02-03 10:00:00</RequestTime>"
        "</BasicInformation>%s"
        "<AdditionalInformation/></EInvoiceData>"
        "<TaxSupervisionInfo><InvoiceNumber>23312000000120549999</InvoiceNumber>"
        "<IssueTime>2024-02-03</IssueTime></TaxSupervisionInfo></EInvoice>"
        % (
            "%.2f" % len(items),
            "%.2f" % (len(items) * 0.13),
            "%.2f" % (len(items) * 1.13),
            "".join(rows),
        )
    )


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


class XmlParsingTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="invoice_xml_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def write(self, name, content, encoding="utf-8", bom=False, raw=False):
        path = self.path(name)
        if raw:
            data = content
        else:
            data = content.encode(encoding)
            if bom:
                data = codecs.BOM_UTF8 + data
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def test_digital_fields_raw_text_and_original_untouched(self):
        path = self.write("数电票.xml", DIGITAL_XML, bom=True)
        with open(path, "rb") as handle:
            before = handle.read()
        data = load_xml_data(path)
        self.assertEqual(data["invoice_no"], "23312000000120549884")
        self.assertEqual(data["invoice_date"], "2023-11-05")
        self.assertEqual(data["amount"], "360.00")
        self.assertEqual(data["amount_without_tax"], "356.44")
        self.assertEqual(data["tax_amount"], "3.56")
        self.assertEqual(data["amount_in_words"], "叁佰陆拾圆整")
        self.assertEqual(data["buyer"], "逸速科技（上海）有限公司")
        self.assertEqual(data["seller"], "上海印佰传图文制作有限公司")
        self.assertEqual(data["buyer_tax_id"], "91310230MA1HHL7257")
        self.assertEqual(data["seller_tax_id"], "91310110MA1G929487")
        self.assertEqual(data["drawer"], "刘爱娣")
        self.assertEqual(data["seller_addr"], "上海市杨浦区国通路179号1层")
        self.assertEqual(data["seller_tel"], "021-35309685")
        self.assertIn("数电票", data["invoice_type"])
        self.assertIn("XML", data["warning"])
        self.assertEqual(len(data["items"]), 1)
        item = data["items"][0]
        self.assertEqual(item["name"], "*印刷品*图文制作费")
        self.assertEqual(item["unit"], "项")
        self.assertEqual(item["quantity"], "1")
        self.assertEqual(item["unit_price"], "356.435643564356")
        self.assertEqual(item["amount"], "356.44")
        self.assertEqual(item["tax_amount"], "3.56")
        self.assertEqual(item["tax_rate"], "0.01")
        # raw_text 与正则解析结果应保持一致。
        no, date, amount, warning = core.parse_invoice_text(data["raw_text"])
        self.assertEqual(no, "23312000000120549884")
        self.assertEqual(date, "2023-11-05")
        self.assertEqual(amount, Decimal("360.00"))
        self.assertNotIn("疑似包含多张发票", warning)
        # 纯路径调用同样生成单页 PDF。
        pdf = xml_to_pdf_bytes(path)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertLess(len(pdf), 2 * 1024 * 1024)
        doc = fitz.open(stream=pdf, filetype="pdf")
        try:
            self.assertEqual(doc.page_count, 1)
            page = doc[0]
            self.assertAlmostEqual(page.rect.width, 595.28, places=1)
            self.assertAlmostEqual(page.rect.height, 841.89, places=1)
            text = page.get_text()
            for expected in (
                "23312000000120549884", "2023-11-05", "360.00", "356.44", "3.56",
                "逸速科技（上海）有限公司", "上海印佰传图文制作有限公司",
                "91310230MA1HHL7257", "91310110MA1G929487",
                "上海市杨浦区国通路179号1层", "021-35309685", "刘爱娣",
                "*印刷品*图文制作费", "非发票原件版式",
            ):
                self.assertIn(expected, text)
            self.assertEqual(len(page.get_images(full=True)), 0)
        finally:
            doc.close()
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_old_style_kp_gbk__derived_amount_and_integration(self):
        path = self.write("old_gbk.xml", old_style_xml(amount="113.00"), encoding="gb18030")
        data = load_xml_data(path)
        self.assertEqual(data["invoice_no"], "00123456789012345678")
        self.assertEqual(data["invoice_code"], "031001900111")
        self.assertEqual(data["invoice_date"], "2020-01-02")
        self.assertEqual(data["amount"], "113.00")
        self.assertEqual(data["buyer"], "测试购买方有限公司")
        self.assertEqual(data["seller"], "测试销售方有限公司")
        self.assertEqual(data["drawer"], "测试开票人")
        self.assertIn("增值税电子发票", data["invoice_type"])
        self.assertEqual(len(data["items"]), 1)
        item = data["items"][0]
        self.assertEqual(item["name"], "测试服务费")
        self.assertEqual(item["spec"], "标准")
        self.assertEqual(item["unit"], "次")
        self.assertEqual(item["quantity"], "2")
        self.assertEqual(item["unit_price"], "50.00")
        self.assertEqual(item["amount"], "100.00")
        self.assertEqual(item["tax_rate"], "0.13")
        self.assertEqual(item["tax_amount"], "13.00")
        items = core.load_invoice(path)
        self.assertEqual(len(items), 1)
        invoice = items[0]
        self.assertEqual(invoice.source_format, "xml")
        self.assertEqual(invoice.invoice_no, "00123456789012345678")
        self.assertEqual(invoice.invoice_date, "2020-01-02")
        self.assertEqual(invoice.amount, Decimal("113.00"))
        self.assertFalse(invoice.is_image_only)
        self.assertIn("XML", invoice.warning)
        self.assertEqual(invoice.file_name, "old_gbk.xml")
        with open(invoice.render_path, "rb") as handle:
            rendered = handle.read()
        self.assertLess(len(rendered), 2 * 1024 * 1024)
        doc = fitz.open(invoice.render_path)
        try:
            self.assertEqual(doc.page_count, 1)
            text = doc[0].get_text()
            self.assertIn("测试服务费", text)
            self.assertIn("测试购买方有限公司", text)
            self.assertIn("测试销售方有限公司", text)
            self.assertIn("031001900111", text)
            self.assertIn("113.00", text)
            # 明细两行数据应完整显示在一页内。
            self.assertIn("100.00", text)
            self.assertIn("13.00", text)
        finally:
            doc.close()

    def test_amount_is_derived_from_subtotal_plus_tax_only_when_total_missing(self):
        xml = old_style_xml(amount="0.00").replace("<Jshj>0.00</Jshj>", "")
        path = self.write("derived.xml", xml, encoding="gb18030")
        data = load_xml_data(path)
        self.assertEqual(data["amount"], "113.00")
        no, date, amount, _warning = core.parse_invoice_text(data["raw_text"])
        self.assertEqual(amount, Decimal("113.00"))
        self.assertEqual(no, "00123456789012345678")
        # 若总额与不含税合计同时缺失，不得用明细里的金额或税额拼凑。
        no_total = old_style_xml(amount="0.00")
        no_total = no_total.replace("<Jshj>0.00</Jshj>", "").replace("<Hjje>100.00</Hjje>", "")
        path2 = self.write("no_total.xml", no_total, encoding="gb18030")
        data2 = load_xml_data(path2)
        self.assertIsNone(data2["amount"])
        self.assertEqual(data2["tax_amount"], "13.00")
        self.assertEqual(core.parse_invoice_text(data2["raw_text"])[2], None)
        self.assertNotIn("¥", data2["raw_text"])
        self.assertNotIn("￥", data2["raw_text"])

    def test_chinese_tags_negative_red_invoice_and_parentheses_amount(self):
        xml = (
            "<发票><发票号码>12345678901234567890</发票号码>"
            "<开票日期>2024年1月2日</开票日期>"
            "<购买方名称>红字购买方</购买方名称><销售方名称>红字销售方</销售方名称>"
            "<价税合计大写>负壹佰零陆圆整</价税合计大写>"
            "<价税合计小写>（￥106.00）</价税合计小写>"
            "<合计金额>-100.00</合计金额><合计税额>-6.00</合计税额>"
            "<明细><项目><项目名称>红字服务费</项目名称><单位>项</单位>"
            "<数量>1</数量><单价>100.00</单价><金额>-100.00</金额>"
            "<税率>6%</税率><税额>-6.00</税额></项目></明细></发票>"
        )
        path = self.write("red.xml", xml)
        data = load_xml_data(path)
        self.assertEqual(data["invoice_no"], "12345678901234567890")
        self.assertEqual(data["invoice_date"], "2024-01-02")
        self.assertEqual(data["amount"], "-106.00")
        self.assertEqual(data["amount_without_tax"], "-100.00")
        self.assertEqual(data["tax_amount"], "-6.00")
        self.assertEqual(data["amount_in_words"], "负壹佰零陆圆整")
        self.assertEqual(data["buyer"], "红字购买方")
        self.assertEqual(data["seller"], "红字销售方")
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["name"], "红字服务费")
        self.assertEqual(data["items"][0]["tax_rate"], "6%")
        no, date, amount, _ = core.parse_invoice_text(data["raw_text"])
        self.assertEqual(no, "12345678901234567890")
        self.assertEqual(date, "2024-01-02")
        self.assertEqual(amount, Decimal("-106.00"))
        invoice = core.load_invoice(path)[0]
        self.assertEqual(invoice.amount, Decimal("-106.00"))
        doc = fitz.open(invoice.render_path)
        try:
            self.assertEqual(doc.page_count, 1)
            text = doc[0].get_text()
            self.assertIn("-106.00", text)
            self.assertIn("-100.00", text)
            self.assertIn("-6.00", text)
            self.assertIn("红字服务费", text)
        finally:
            doc.close()

    def test_namespace_bom_escaping_and_money_normalization(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ns:EInvoice xmlns:ns="urn:invoice:test"><ns:Header>'
            "<ns:InvoiceNumber> 23312000000120540001 </ns:InvoiceNumber>"
            "</ns:Header><ns:EInvoiceData>"
            "<ns:SellerInformation><ns:SellerName>测试 &amp; 销售 \"A\" 公司</ns:SellerName>"
            "<ns:SellerIdNum>TAX&amp;SELLER</ns:SellerIdNum></ns:SellerInformation>"
            "<ns:BuyerInformation><ns:BuyerName>A&amp;B 科技（测试）</ns:BuyerName>"
            "<ns:BuyerIdNum> TA X-001 </ns:BuyerIdNum></ns:BuyerInformation>"
            "<ns:BasicInformation><ns:TotalTax-includedAmount>￥1,234.50元</ns:TotalTax-includedAmount>"
            "<ns:TotalAmWithoutTax>1,092.48</ns:TotalAmWithoutTax>"
            "<ns:TotalTaxAm>142.02</ns:TotalTaxAm>"
            "<ns:IssueTime>2024-12-31T23:59:59+08:00</ns:IssueTime>"
            "<ns:Drawer>测试&amp;开票人</ns:Drawer></ns:BasicInformation>"
            "<ns:Items><ns:Item><ns:ItemName>设计 &amp; 服务</ns:ItemName>"
            "<ns:Amount>1,092.48</ns:Amount><ns:TaxAmount>142.02</ns:TaxAmount>"
            "<ns:TaxRate>0.13</ns:TaxRate><ns:UnitPrice>1,092.48</ns:UnitPrice>"
            "<ns:Quantity>1</ns:Quantity><ns:Unit>项</ns:Unit>"
            "</ns:Item></ns:Items></ns:EInvoiceData></ns:EInvoice>"
        )
        path = self.write("namespaced.xml", xml, bom=True)
        data = load_xml_data(path)
        self.assertEqual(data["invoice_no"], "23312000000120540001")
        self.assertEqual(data["invoice_date"], "2024-12-31")
        self.assertEqual(data["amount"], "1234.50")
        self.assertEqual(data["amount_without_tax"], "1092.48")
        self.assertEqual(data["tax_amount"], "142.02")
        self.assertEqual(data["buyer"], "A&B 科技（测试）")
        self.assertEqual(data["buyer_tax_id"], "TA X-001")
        self.assertEqual(data["seller"], '测试 & 销售 "A" 公司')
        self.assertEqual(data["seller_tax_id"], "TAX&SELLER")
        self.assertEqual(data["drawer"], "测试&开票人")
        # <Items> 只作为容器，真正的明细是最内层 <Item>。
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["name"], "设计 & 服务")
        self.assertEqual(data["items"][0]["amount"], "1,092.48")
        self.assertEqual(data["items"][0]["tax_amount"], "142.02")
        invoice = core.load_invoice(path)[0]
        self.assertEqual(invoice.amount, Decimal("1234.50"))
        doc = fitz.open(invoice.render_path)
        try:
            self.assertEqual(doc.page_count, 1)
            text = doc[0].get_text().replace("\xa0", " ")
            self.assertIn("A&B 科技（测试）", text)
            self.assertIn("设计 & 服务", text)
            self.assertIn("1,234.50", text)
            self.assertIn("测试&开票人", text)
        finally:
            doc.close()

    def test_emoji_and_overlong_fields_do_not_break_single_page(self):
        long_name = "超长公司名称" * 1200
        long_remark = "备注内容" * 3000
        xml = (
            "<EInvoice><EInvoiceData>"
            "<SellerInformation><SellerName>测试😀销售方🌐公司</SellerName>"
            "<SellerIdNum>91310000SELLER</SellerIdNum></SellerInformation>"
            "<BuyerInformation><BuyerName>%s</BuyerName>"
            "<BuyerIdNum>91310000BUYER</BuyerIdNum></BuyerInformation>"
            "<BasicInformation><TotalTax-includedAmount>10.00</TotalTax-includedAmount>"
            "<Remark>%s</Remark></BasicInformation>"
            "<IssuItemInformation><ItemName>表情😀项目名称很特别</ItemName>"
            "<Amount>10.00</Amount><TaxAmount>0.00</TaxAmount>"
            "</IssuItemInformation></EInvoiceData>"
            "<TaxSupervisionInfo><InvoiceNumber>23312000000120540002</InvoiceNumber>"
            "<IssueTime>2024-01-01</IssueTime></TaxSupervisionInfo></EInvoice>"
            % (long_name, long_remark)
        )
        path = self.write("long.xml", xml)
        data = load_xml_data(path)
        self.assertEqual(data["amount"], "10.00")
        self.assertLessEqual(len(data["buyer"]), invoice_xml.MAX_FIELD_CHARS)
        # 解析阶段保留原始字符；渲染阶段负责丢弃字体无法表示的字符。
        self.assertEqual(data["seller"], "测试😀销售方🌐公司")
        pdf = xml_to_pdf_bytes(data)
        self.assertLess(len(pdf), 2 * 1024 * 1024)
        doc = fitz.open(stream=pdf, filetype="pdf")
        try:
            self.assertEqual(doc.page_count, 1)
            self.assertIn("10.00", doc[0].get_text())
        finally:
            doc.close()

    def test_unknown_wrapper_root_and_items_variant(self):
        # 一些导出器使用 <Invoice> 根节点及 <Items><Item> 结构，不应被拒绝。
        xml = (
            "<Invoice><Header><InvoiceNo>23312000000120540003</InvoiceNo>"
            "<InvoiceDate>2024-03-04</InvoiceDate></Header>"
            "<Buyer><BuyerName>包装结构购买方</BuyerName></Buyer>"
            "<Seller><SellerName>包装结构销售方</SellerName></Seller>"
            "<TotalAmountWithTax>88.00</TotalAmountWithTax>"
            "<Items><Item><GoodsName>包装测试商品</GoodsName>"
            "<Specification>盒</Specification><MeaUnits>个</MeaUnits>"
            "<Quantity>2</Quantity><UnPrice>44.00</UnPrice><Amount>88.00</Amount>"
            "<TaxRate>0</TaxRate><ComTaxAm>0.00</ComTaxAm></Item></Items></Invoice>"
        )
        path = self.write("wrapper.xml", xml)
        data = load_xml_data(path)
        self.assertEqual(data["invoice_no"], "23312000000120540003")
        self.assertEqual(data["invoice_date"], "2024-03-04")
        self.assertEqual(data["amount"], "88.00")
        self.assertEqual(data["buyer"], "包装结构购买方")
        self.assertEqual(data["seller"], "包装结构销售方")
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["name"], "包装测试商品")
        self.assertEqual(data["items"][0]["spec"], "盒")
        self.assertEqual(len(core.load_invoice(path)), 1)

    def test_xml_without_amount_loads_for_manual_entry(self):
        xml = DIGITAL_XML.replace(
            "<TotalTax-includedAmount>360.00</TotalTax-includedAmount>", ""
        ).replace("<TotalAmWithoutTax>356.44</TotalAmWithoutTax>", "")
        path = self.write("金额缺失.xml", xml)
        data = load_xml_data(path)
        self.assertEqual(data["invoice_no"], "23312000000120549884")
        self.assertIsNone(data["amount"])
        self.assertEqual(data["tax_amount"], "3.56")
        self.assertNotIn("¥", data["raw_text"])
        self.assertNotIn("￥", data["raw_text"])
        self.assertNotIn("360.00", data["raw_text"])
        self.assertIn("手动补录", data["warning"])
        self.assertIn("XML", data["warning"])
        self.assertEqual(core.parse_invoice_text(data["raw_text"])[2], None)
        invoice = core.load_invoice(path)[0]
        self.assertIsNone(invoice.amount)
        self.assertIn("手动补录", invoice.warning)
        doc = fitz.open(invoice.render_path)
        try:
            self.assertEqual(doc.page_count, 1)
            text = doc[0].get_text()
            self.assertIn("未提供", text)
            self.assertIn("23312000000120549884", text)
            self.assertNotIn("360.00", text)
            self.assertNotIn("¥", text)
        finally:
            doc.close()
        # 手动补录金额后可以正常合计与合并输出。
        invoice.amount = Decimal("360.00")
        summary = core.summarize([invoice])
        self.assertEqual(summary.count, 1)
        self.assertEqual(summary.amount, Decimal("360.00"))
        self.assertEqual(summary.missing_amount_count, 0)


class XmlLayoutTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="invoice_xml_layout_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_80_items_are_all_visible_on_one_page(self):
        xml = digital_with_items(["测试明细项目%03d" % i for i in range(1, 81)])
        path = os.path.join(self.tmp, "80_items.xml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(xml)
        data = load_xml_data(path)
        self.assertEqual(len(data["items"]), 80)
        self.assertEqual(data["items_total"], 80)
        self.assertNotIn("完整数据见原 XML", data["warning"])
        pdf = xml_to_pdf_bytes(data)
        self.assertLess(len(pdf), 2 * 1024 * 1024)
        doc = fitz.open(stream=pdf, filetype="pdf")
        try:
            self.assertEqual(doc.page_count, 1)
            page = doc[0]
            text = page.get_text()
            self.assertIn("测试明细项目001", text)
            self.assertIn("测试明细项目040", text)
            self.assertIn("测试明细项目080", text)
            self.assertNotIn("未在此页显示", text)
            for expected in ("测试购买方有限公司", "测试销售方有限公司", "80.00", "10.40", "90.40"):
                self.assertIn(expected, text)
        finally:
            doc.close()

    def test_many_items_are_capped_and_truncation_is_explained(self):
        xml = digital_with_items(["明细条目%03d" % i for i in range(1, 231)])
        path = os.path.join(self.tmp, "230_items.xml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(xml)
        data = load_xml_data(path)
        self.assertEqual(len(data["items"]), invoice_xml.MAX_ITEMS)
        self.assertEqual(data["items_total"], 230)
        self.assertIn("完整数据见原 XML", data["warning"])
        self.assertIn("230", data["warning"])
        pdf = xml_to_pdf_bytes(data)
        self.assertLess(len(pdf), 2 * 1024 * 1024)
        doc = fitz.open(stream=pdf, filetype="pdf")
        try:
            self.assertEqual(doc.page_count, 1)
            text = doc[0].get_text().replace("\xa0", " ")
            self.assertIn("明细条目001", text)
            self.assertIn("未在此页显示", text)
            self.assertIn("完整数据见原 XML", text)
            self.assertIn("230", text)
        finally:
            doc.close()

    def test_old_items_are_not_used_for_header_totals(self):
        xml = old_style_xml(amount="113.00", items=[
            {"Hwlwmc": "商品甲", "Sl": "1", "Dj": "100.00", "Je": "100.00", "Slv": "0.13", "Se": "13.00"},
            {"Hwlwmc": "商品乙", "Sl": "1", "Dj": "200.00", "Je": "200.00", "Slv": "0.13", "Se": "26.00"},
        ])
        path = os.path.join(self.tmp, "old_multi.xml")
        with open(path, "wb") as handle:
            handle.write(xml.encode("gb18030"))
        data = load_xml_data(path)
        self.assertEqual(data["amount"], "113.00")
        self.assertEqual(data["amount_without_tax"], "100.00")
        self.assertEqual(data["tax_amount"], "13.00")
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual([i["name"] for i in data["items"]], ["商品甲", "商品乙"])
        pdf = xml_to_pdf_bytes(data)
        doc = fitz.open(stream=pdf, filetype="pdf")
        try:
            text = doc[0].get_text()
            self.assertIn("商品甲", text)
            self.assertIn("商品乙", text)
            self.assertIn("113.00", text)
            self.assertIn("200.00", text)
        finally:
            doc.close()


class XmlSafetyTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="invoice_xml_safety_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def write(self, name, content):
        path = self.path(name)
        mode = "wb" if isinstance(content, bytes) else "w"
        if mode == "wb":
            with open(path, "wb") as handle:
                handle.write(content)
        else:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
        return path

    def test_broken_plain_empty_and_missing_files_are_rejected(self):
        cases = {
            "empty.xml": "",
            "spaces.xml": "   \n\t  ",
            "broken.xml": "<EInvoice><unclosed>",
            "plain.xml": "<root><foo>bar</foo><num>123</num></root>",
            "empty_invoice.xml": "<EInvoice><Header/><EInvoiceData/></EInvoice>",
            "not_xml.xml": "this is not xml at all",
            "truncated.xml": "<EInvoice><InvoiceNumber>23312000000120549884</InvoiceNumber>",
        }
        for name, content in cases.items():
            path = self.write(name, content)
            with self.assertRaises(XmlInvoiceError, msg=name) as ctx:
                load_xml_data(path)
            self.assertTrue(str(ctx.exception).strip(), name)
        for bad_path in (self.path("does_not_exist.xml"), self.tmp, None, 123):
            with self.assertRaises(XmlInvoiceError):
                load_xml_data(bad_path)
        # invoice_core 统一抛出 InvoiceError。
        with self.assertRaises(core.InvoiceError):
            core.load_invoice(self.write("plain2.xml", "<root><foo>bar</foo></root>"))

    def test_doctype_and_entity_declarations_are_rejected_before_parsing(self):
        payloads = [
            '<!DOCTYPE EInvoice [<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">]>'
            "<EInvoice>&xxe;</EInvoice>",
            '<!doctype EInvoice SYSTEM "http://example.invalid/test.dtd">'
            "<EInvoice><InvoiceNumber>23312000000120549884</InvoiceNumber></EInvoice>",
            '<EInvoice><!ENTITY xxe SYSTEM "file:///etc/passwd"></EInvoice>',
            '<?xml version="1.0"?><!DOCTYPE root [<!ELEMENT root ANY>]><root/>',
        ]
        for index, payload in enumerate(payloads):
            path = self.write("unsafe_%d.xml" % index, payload)
            with self.assertRaises(XmlInvoiceError) as ctx:
                load_xml_data(path)
            self.assertTrue(
                "DTD" in str(ctx.exception) or "ENTITY" in str(ctx.exception),
                "应明确拒绝 DTD/ENTITY：%s" % ctx.exception,
            )
        # 不是解析实体后的空结果，而是解析前就拒绝；不会读取 win.ini。
        with self.assertRaises(core.InvoiceError):
            core.load_invoice(self.path("unsafe_0.xml"))

    def test_invalid_money_and_date_values_are_not_trusted(self):
        xml = (
            "<EInvoice><EInvoiceData>"
            "<SellerInformation><SellerName>测试销售方</SellerName></SellerInformation>"
            "<BuyerInformation><BuyerName>测试购买方</BuyerName></BuyerInformation>"
            "<BasicInformation><TotalTax-includedAmount>NaN</TotalTax-includedAmount>"
            "<TotalAmWithoutTax>1,000.00</TotalAmWithoutTax>"
            "<TotalTaxAm>abc</TotalTaxAm><IssueTime>2024-02-30</IssueTime>"
            "</BasicInformation></EInvoiceData>"
            "<TaxSupervisionInfo><InvoiceNumber>23312000000120540004</InvoiceNumber></TaxSupervisionInfo>"
            "</EInvoice>"
        )
        path = self.write("bad_values.xml", xml)
        data = load_xml_data(path)
        # 总额非法、税额非法，不能相加推导；日期 2 月 30 日应视为无效。
        self.assertIsNone(data["amount"])
        self.assertEqual(data["amount_without_tax"], "1000.00")
        self.assertIsNone(data["tax_amount"])
        self.assertEqual(data["invoice_date"], "")
        self.assertIn("手动补录", data["warning"])
        pdf = xml_to_pdf_bytes(data)
        doc = fitz.open(stream=pdf, filetype="pdf")
        try:
            self.assertEqual(doc.page_count, 1)
            text = doc[0].get_text()
            self.assertIn("未提供", text)
            self.assertNotIn("NaN", text)
            self.assertIn("1,000.00", text)  # 不含税合计仍可显示
            self.assertNotIn("¥", text)
        finally:
            doc.close()

    def test_size_element_and_depth_limits(self):
        valid = old_style_xml()
        small = self.write("small.xml", valid)
        # 用 patch 缩小上限，避免测试真的写入 20MB 文件。
        with mock.patch.object(invoice_xml, "MAX_XML_BYTES", 64):
            with self.assertRaises(XmlInvoiceError) as ctx:
                load_xml_data(small)
            self.assertIn("上限", str(ctx.exception))
        self.assertTrue(load_xml_data(small)["invoice_no"])

        deep_xml = self.write(
            "deep.xml", "<EInvoice>" + "<a>" * 70 + "x" + "</a>" * 70 + "</EInvoice>"
        )
        with mock.patch.object(invoice_xml, "MAX_XML_DEPTH", 8):
            with self.assertRaises(XmlInvoiceError) as ctx:
                load_xml_data(deep_xml)
            self.assertIn("层级", str(ctx.exception))
        self.assertTrue(callable(load_xml_data))

        many_xml = self.write(
            "many.xml",
            "<EInvoice><InvoiceNumber>23312000000120540005</InvoiceNumber>"
            + "".join("<n>%d</n>" % i for i in range(20))
            + "</EInvoice>",
        )
        with mock.patch.object(invoice_xml, "MAX_XML_ELEMENTS", 10):
            with self.assertRaises(XmlInvoiceError) as ctx:
                load_xml_data(many_xml)
            self.assertIn("节点数量", str(ctx.exception))

        # 超过 20MB 的真实文件头检查：将上限 patch 为 128 字节，写入 200 字节 XML。
        padded = self.write("padded.xml", old_style_xml() + " " * 200)
        with mock.patch.object(invoice_xml, "MAX_XML_BYTES", 128):
            with self.assertRaises(XmlInvoiceError):
                load_xml_data(padded)

    def test_invalid_encoding_and_no_bom_utf8_with_gbk_declaration(self):
        bad = self.write("bad_encoding.xml", b"\xff\xfe\x00\x00<\x00E\x00")
        with self.assertRaises(XmlInvoiceError):
            load_xml_data(bad)
        # 声明写 GBK、实际保存为 UTF-8：优先按 UTF-8 容错读取。
        text = old_style_xml()
        path = self.write("mislabeled.xml", text.encode("utf-8"))
        data = load_xml_data(path)
        self.assertEqual(data["buyer"], "测试购买方有限公司")
        # 无声明、GBK 编码的中文 XML 也应能读取。
        plain_gbk = old_style_xml().replace('<?xml version="1.0" encoding="GBK"?>', "")
        path2 = self.write("plain_gbk.xml", plain_gbk.encode("gb18030"))
        data2 = load_xml_data(path2)
        self.assertEqual(data2["seller"], "测试销售方有限公司")

    def test_xml_to_pdf_bytes_requires_data_or_path(self):
        with self.assertRaises(XmlInvoiceError):
            load_xml_data(self.write("no_fields.xml", "<root><foo>bar</foo></root>"))
        path = self.write("minimal.xml", old_style_xml())
        pdf = xml_to_pdf_bytes(path)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1000)
        with self.assertRaises(XmlInvoiceError):
            xml_to_pdf_bytes(None)


if __name__ == "__main__":
    unittest.main()
