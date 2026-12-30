"""Expense categories and Windows printing, without sending paper to a printer."""
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import fitz
from PIL import Image

import app
import invoice_core as core


class ExpenseTests(unittest.TestCase):
    def test_common_categories_and_unreliable_evidence(self):
        for text, expected in [
            ('*住宿服务*房费', '住宿'), ('＊旅客运输服务＊网 约 车 服 务', '打车'),
            ('*运输服务*客运服务费\n滴滴出行', '打车'), ('*成品油*92号车用汽油', '加油'),
            ('*成品油*0#柴油', '加油'), ('新能源车充电服务费', '充电'),
            ('航空运输电子客票行程单', '机票'), ('电子发票（铁路电子客票）', '火车票'),
            ('*经营租赁*停车费', '停车'), ('车辆通行费', '路桥费'),
            ('*餐饮服务*餐费\n销售方：某某大酒店', '餐饮'), ('办公用品*打印纸', '办公'),
            ('*邮政服务*快递费', '快递'), ('*电信服务*话费', '通讯'),
            ('*住宿服务*住宿费\n*餐饮服务*餐费', '多类别'),
            ('购买方名称：某酒店管理有限公司\n信息技术服务费', '未分类'),
            ('*成品油*润滑油', '未分类'), ('', '未分类'),
            ('购买方名称：深圳网约车服务有限公司\n技术服务费', '未分类'),
            ('城市轨道交通客运', '市内交通'), ('住宿', '住宿'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(core.detect_category(text), expected)

    def test_pdf_per_page_and_filename_fallback_for_archive_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '加油.pdf'
            with fitz.open() as doc:
                for text in ('住宿费', '出租汽车客运服务'):
                    doc.new_page().insert_text((30, 60), text, fontname='china-s')
                doc.save(str(path))
            items = core.load_invoice(str(path))
            self.assertEqual([i.category for i in items], ['住宿', '打车'])
            image = Path(tmp) / 'test.png'
            Image.new('RGB', (120, 90), 'white').save(image)
            archive = Path(tmp) / '加油.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.write(image, '报销/打车_行程单.png')
            item = core.load_invoice(str(archive))[0]
            self.assertEqual(item.category, '打车')
            self.assertTrue(item.is_image_only)
            self.assertIsNone(item.amount)
            self.assertEqual(core.reparse_invoice(item).category, '打车')


    def test_ofd_uses_page_items(self):
        from tools.make_ofd_samples import build_ofd, text_object
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'demo.ofd'
            build_ofd(str(path), [{'objects': [text_object('*成品油*95号汽油', 20, 24)]}])
            self.assertEqual(core.load_invoice(str(path))[0].category, '加油')

    def test_structured_xml_prefers_expense_over_file_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = next((Path(__file__).resolve().parents[1] / '示例发票（虚构）').glob('*.xml'))
            dest = Path(tmp) / '加油.xml'
            dest.write_bytes(src.read_bytes().replace('*信息技术服务*云存储服务费'.encode(), '*住宿服务*房费'.encode()))
            invoice = core.load_invoice(str(dest))[0]
            self.assertEqual(invoice.category, '住宿')
            self.assertEqual(invoice.amount, app.Decimal('1200.00'))

    def test_translated_category_names_are_distinct(self):
        self.addCleanup(app.i18n.set_language, 'zh')
        for locale in app.i18n.SUPPORTED_LANGUAGES:
            app.i18n.set_language(locale)
            names = [app.i18n.t(c) for c in core.CATEGORY_OPTIONS]
            self.assertEqual(len(names), len(set(names)))
            if locale not in ('zh', 'zh-TW'):
                self.assertNotIn('住宿', names)
                self.assertNotEqual('黑白打印', app.i18n.t('黑白打印'))


class PrintTests(unittest.TestCase):
    def test_only_requested_pages_open_sources_and_keep_original_footer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'print.pdf'
            with fitz.open() as doc:
                page = doc.new_page()
                page.draw_rect((0, 0, 250, 300), fill=(1, 0, 0))
                page.insert_text((50, 100), 'second page')
                doc.save(str(path))
            items = [core.Invoice('missing.pdf', amount=app.Decimal('12')), core.Invoice(str(path), amount=app.Decimal('34'))]
            options = core.LayoutOptions(per_page=1, footer=True)
            with core.compose_pdf(items, options, page_indices=[1]) as composite:
                self.assertEqual(composite.page_count, 1)
                page = composite.document[0]
                self.assertIn('2/2', ''.join(page.get_text().split()))
                self.assertIn('46.00', page.get_text())
                grey = app.render_print_image(page, 200, True)
                color = app.render_print_image(page, 300, False)
                self.assertEqual(grey.mode, 'L')
                self.assertEqual(color.mode, 'RGB')
                self.assertGreater(color.width, grey.width)
                self.assertLess(grey.getextrema()[0], 240)
                self.assertNotEqual(color.split()[0].tobytes(), color.split()[1].tobytes())
            with self.assertRaises(ValueError):
                core.compose_pdf(items, options, page_indices=[-1])

    @unittest.skipUnless(app.WIN_PRINT_AVAILABLE, 'Windows GDI')
    def test_driver_cache_order_and_cancellation(self):
        dc = Mock()
        dc.GetDeviceCaps.return_value = 1000
        dc.GetSafeHdc.return_value = 0
        rendered, drawn = [], []
        def render(index):
            rendered.append(index)
            return Image.new('L', (120, 90), index)
        def make_dib(image):
            value = image.getpixel((0, 0))
            return Mock(draw=lambda *args: drawn.append(value))
        with patch.object(app.ImageWin, 'Dib', side_effect=make_dib):
            app.spool_pages(dc, [2, 0], 3, render, Mock(), threading.Event())
            self.assertEqual(rendered, [2, 0])
            self.assertEqual(drawn, [2, 0] * 3)
            dc.EndDoc.assert_called_once()
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(app.PrintCancelled):
                app.spool_pages(dc, [0], 1, render, Mock(), cancel)
            self.assertEqual(dc.StartPage.call_count, 6)
            dc.reset_mock()
            with self.assertRaises(OSError):
                app.spool_pages(dc, [1], 1, Mock(side_effect=OSError('broken')), Mock(), threading.Event())
            dc.AbortDoc.assert_called_once()
            dc.EndDoc.assert_not_called()

    @unittest.skipUnless(app.WIN_PRINT_AVAILABLE, 'Windows GDI')
    def test_monochrome_driver_flag_and_default_color(self):
        from types import SimpleNamespace
        for mono in (True, False):
            mode = SimpleNamespace(Fields=0, Color=2)
            with patch.object(app.win32print, 'OpenPrinter'), patch.object(app.win32print, 'ClosePrinter'), \
                 patch.object(app.win32print, 'GetPrinter', return_value={'pDevMode': mode}), \
                 patch.object(app.win32gui, 'CreateDC', return_value=1), patch.object(app.win32ui, 'CreateDCFromHandle'):
                app.InvoiceApp._create_printer_dc('test', 'landscape', 'A5', mono)
            self.assertEqual(mode.Color, 1 if mono else 2)
            self.assertEqual(bool(mode.Fields & app.win32con.DM_COLOR), mono)
            self.assertEqual(mode.PaperSize, 11)
            self.assertEqual(mode.Copies, 1)

    def test_manual_print_copy_is_selected_and_gray(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'color.pdf'
            with fitz.open() as doc:
                page = doc.new_page()
                page.draw_rect((0, 0, 400, 300), fill=(0, 0, 1))
                doc.save(str(path))
            target = str(Path(tmp) / 'gray.pdf')
            before = path.read_bytes()
            app.save_print_copy([core.Invoice('unused.pdf'), core.Invoice(str(path))],
                                core.LayoutOptions(per_page=1),
                                {'pages': [1], 'grayscale': True, 'dpi': 200}, target)
            with fitz.open(target) as pdf:
                self.assertEqual(pdf.page_count, 1)
                self.assertEqual(pdf[0].get_images()[0][5], 'DeviceGray')
            self.assertEqual(path.read_bytes(), before)
