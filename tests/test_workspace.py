"""真实 Tk 窗口的导入、排版和输出回归测试，不使用个人偏好或真实打印机。"""
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from PIL import Image, ImageDraw


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows desktop')
class WorkspaceTests(unittest.TestCase):
    def create_window(self, language='zh', geometry='1420x850'):
        config = dict(app.DEFAULT_CONFIG, language=language)
        self.addCleanup(app.i18n.set_language, 'zh')
        self.addCleanup(setattr, sys, 'excepthook', sys.excepthook)
        with patch.object(app, 'load_config', return_value=config), patch.object(app.updates, 'feed_url', return_value=''):
            self.win = win = app.InvoiceApp()
        self.addCleanup(self.close_window)
        win.geometry(geometry)
        self.errors = []
        win.report_callback_exception = lambda typ, exc, tb: self.errors.append(exc)
        self.wait_for_render()
        self.paths = [str(p) for p in sorted((ROOT / '示例发票（虚构）').glob('*.pdf'))]
        return win

    def close_window(self):
        self.win._close_preview()
        for job in self.win.tk.call('after', 'info'):
            self.win.after_cancel(job)
        self.win.destroy()
        self.assertEqual(self.errors, [])

    def wait_for_render(self, ready=lambda: True):
        # 调整窗口会触发多轮 Tk 布局和去抖渲染，按实际完成状态断言。
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.win.update()
            if self.win._preview_job is None and self.win._resize_job is None and ready():
                return
            time.sleep(0.02)
        self.fail('Window did not settle within five seconds')

    def test_about_and_licenses_in_both_languages(self):
        win = self.create_window()
        for language, label in [('zh', '开源许可'), ('en', 'Open source')]:
            app.i18n.set_language(language)
            dialog = app.AboutDialog(win)
            win.update()
            self.assertEqual(dialog.btn_license.cget('text'), label)
            self.assertTrue(dialog.btn_license.winfo_ismapped())
            buttons = dialog.btn_update.master.winfo_children()
            for button in [buttons[0], buttons[1], dialog.btn_license]:
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                button.invoke()
                win.update()
                child = dialog.grab_current()
                self.assertIsInstance(child, app.LegalTextDialog)
                self.assertEqual(child.title(), button.cget('text'))
                child.destroy()
                self.assertIs(dialog.grab_current(), dialog)
            dialog.destroy()

    def test_category_edit_sort_and_print_dialog(self):
        win = self.create_window('zh', '1080x660')
        win._add_paths(self.paths[:2])
        self.wait_for_render()
        first, second = win.invoices
        edit = app.InvoiceEditDialog(win, second)
        win.update()
        edit.category_box.current(app.core.CATEGORY_OPTIONS.index('打车'))
        edit._save()
        self.assertEqual(edit.result['category'], '打车')
        second.category = edit.result['category']
        win.var_sort.set('发票类型')
        win._apply_sort()
        win.update()
        self.assertIs(win.invoices[0], second)
        self.assertEqual(win.tree.set(str(second.uid), 'category'), '打车')
        self.assertEqual(win.tree.set(str(first.uid), 'category'), '未分类')
        x, y, width, height = win.tree.bbox(str(second.uid), 'category')
        self.assertLessEqual(x + width, win.tree.winfo_width())
        with patch.object(app, 'get_printer_names', return_value=(['Mock printer'], 'Mock printer')):
            dlg = app.PrintSettingsDialog(win, 3, 1)
            win.update()
            self.assertTrue(dlg.gray_check.winfo_ismapped())
            self.assertFalse(dlg.var_grayscale.get())
            self.assertTrue(dlg.var_fast.get())
            dlg.gray_check.invoke()
            dlg.var_fast.set(False)
            dlg.var_range.set('current')
            dlg._confirm()
            self.assertEqual(dlg.result, dict(printer='Mock printer', pages=[1], copies=1,
                                              grayscale=True, dpi=300))

    @unittest.skipUnless(app.WIN_PRINT_AVAILABLE, 'Windows GDI')
    def test_reuse_preview_and_background_spooling(self):
        import threading
        from unittest.mock import Mock
        win = self.create_window()
        win._add_paths(self.paths[:3])
        self.wait_for_render()
        original = win.preview_composite
        printer = Mock()
        printer.GetDeviceCaps.return_value = 1200
        printer.GetSafeHdc.return_value = 0
        seen = []
        tick = []
        def start(name):
            seen.append(threading.get_ident())
            time.sleep(0.06)
        printer.StartDoc.side_effect = start
        win.after(25, lambda: tick.append(win._printing))
        with patch.object(win, '_create_printer_dc', return_value=printer), \
             patch.object(app.core, 'compose_pdf', side_effect=AssertionError('recomposed')), \
             patch.object(app.ImageWin, 'Dib') as dib, patch.object(app.messagebox, 'showinfo') as done, \
             patch.object(app.messagebox, 'askyesno', return_value=False) as failed:
            win._print_direct(dict(printer='test', pages=[1], copies=2, grayscale=True, dpi=200))
        self.assertEqual(tick, [True])
        self.assertNotEqual(seen, [threading.get_ident()])
        self.assertEqual(dib.call_count, 1)
        self.assertEqual(dib.call_args[0][0].mode, 'L')
        self.assertEqual(dib.return_value.draw.call_count, 2)
        self.assertEqual(printer.EndDoc.call_count, 1)
        printer.DeleteDC.assert_called_once()
        done.assert_called_once()
        failed.assert_not_called()
        self.assertIs(original, win.preview_composite)
        self.assertEqual(original.page_count, 2)
        self.assertFalse(win._printing)

    def test_layout_and_export(self):
        win = self.create_window()
        self.assertTrue(win.empty.winfo_ismapped())
        self.assertTrue(win.btn_export.instate(['disabled']))
        self.assertEqual(len(win.preview_canvas.find_withtag('slot')), 2)
        win.layout_buttons[app.LAYOUT_ONE_PER_PAGE].invoke()
        self.wait_for_render()
        self.assertEqual(len(win.preview_canvas.find_withtag('slot')), 1)
        self.assertTrue(win.cut_check.instate(['disabled']))
        self.assertTrue(win.spin_gap.instate(['disabled']))
        win._add_paths(self.paths[:5])
        self.wait_for_render()
        self.assertFalse(win.empty.winfo_ismapped())
        self.assertTrue(win.btn_export.instate(['!disabled']))
        self.assertEqual(win.preview_composite.page_count, 5)
        self.assertEqual(win.lbl_total.cget('text'), '¥8,193.00')
        win.layout_buttons[app.LAYOUT_TWO_HORIZONTAL].invoke()
        self.wait_for_render()
        self.assertTrue(win.cut_check.instate(['!disabled']))
        self.assertEqual(win.preview_composite.page_count, 3)
        self.assertEqual(win._layout_options().arrangement, 'horizontal')
        win.btn_next.invoke()
        self.assertEqual(win.preview_index, 1)
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'result.pdf'
            with patch.object(app.filedialog, 'asksaveasfilename', return_value=str(output)), \
                 patch.object(app.messagebox, 'askyesno', return_value=False):
                win.btn_export.invoke()
            with app.fitz.open(str(output)) as merged:
                self.assertEqual(merged.page_count, 3)
        win._zoom_preview(0.25)
        with patch.object(app.messagebox, 'askyesno', return_value=True):
            win.btn_clear.invoke()
        self.wait_for_render()
        self.assertEqual(win.preview_zoom, 1.0)
        self.assertTrue(win.empty.winfo_ismapped())
        self.assertTrue(win.btn_print.instate(['disabled']))

    def test_compact_english_and_deletion(self):
        win = self.create_window('en', '1080x660')
        self.assertEqual(win.btn_add.cget('text'), 'Add invoices')
        self.assertEqual(win.check_group.winfo_manager(), 'pack')
        win.var_policy.set(app.i18n.t('自动跳过'))
        win._add_paths(self.paths)
        self.wait_for_render()
        self.assertEqual(len(win.skipped_duplicates), 1)
        self.assertEqual(len(win.invoices), 5)
        self.assertTrue(win.btn_clear.winfo_ismapped())
        self.assertGreaterEqual(win.btn_clear.winfo_width(), win.btn_clear.winfo_reqwidth())
        for size, compact in [('1080x660', True), ('1600x900', False)]:
            win.geometry(size)
            self.wait_for_render(lambda: win.winfo_width() == int(size.split('x')[0]) and
                                 (win.tree.xview()[1] < 1) == compact)
            self.assertEqual(win.tree.xview()[1] < 1, compact)
            uid = win.tree.get_children()[0]
            for col in ('amount', 'action'):
                x, y, width, height = win.tree.bbox(uid, col)
                self.assertLessEqual(x + width, win.tree.winfo_width())
                event = SimpleNamespace(x=x + width // 2, y=y + height // 2)
                self.assertEqual(win._is_delete_cell(event), col == 'action')
            win._on_tree_click(event)
            self.wait_for_render()
            self.assertFalse(win.tree.exists(uid))
        self.assertEqual(len(win.invoices), 3)
        win.tree.selection_set(win.tree.get_children()[:2])
        win.update()
        self.assertTrue(win.btn_up.instate(['disabled']))
        self.assertTrue(win.btn_remove.instate(['!disabled']))

    def test_folder_import_supports_images_and_zip(self):
        win = self.create_window()
        folder = Path(tempfile.mkdtemp(prefix='invoice_ui_formats_'))
        self.addCleanup(shutil.rmtree, str(folder), True)
        media = Path(tempfile.mkdtemp(prefix='invoice_ui_media_'))
        self.addCleanup(shutil.rmtree, str(media), True)
        image = Image.new('RGB', (360, 600), (255, 255, 255))
        ImageDraw.Draw(image).rectangle((20, 40, 340, 300), fill=(30, 100, 190))
        image.save(str(media / 'standalone.png'))
        shutil.copyfile(str(media / 'standalone.png'), str(folder / '截图发票.png'))
        other = Image.new('RGB', (360, 600), (255, 250, 235))
        ImageDraw.Draw(other).rectangle((30, 80, 330, 360), fill=(200, 80, 40))
        other.save(str(media / 'in_zip.png'))
        shutil.copyfile(self.paths[0], str(folder / 'PDF发票.pdf'))
        with zipfile.ZipFile(str(folder / '材料.zip'), 'w') as archive:
            archive.write(self.paths[1], '压缩包内PDF.pdf')
            archive.write(str(media / 'in_zip.png'), '压缩包内图片.png')
            archive.writestr('readme.txt', 'ignore')
        (folder / 'readme.txt').write_text('ignore', encoding='utf-8')

        with patch.object(app.filedialog, 'askdirectory', return_value=str(folder)):
            win._on_add_folder()
        self.wait_for_render()

        self.assertEqual(len(win.invoices), 4)
        formats = [invoice.source_format for invoice in win.invoices]
        self.assertEqual(formats.count('pdf'), 2)
        self.assertEqual(formats.count('image'), 2)
        self.assertTrue(any(invoice.display_name.startswith('材料.zip / ')
                            for invoice in win.invoices))
        self.assertTrue(all(invoice.file_name for invoice in win.invoices))
        self.assertTrue(all(invoice.path for invoice in win.invoices))
        self.assertEqual(win.preview_composite.page_count, 2)
        self.assertTrue(win.lbl_total.cget('text').startswith('¥3,390.00'))
        self.assertTrue(any('图片发票' in win.tree.item(iid, 'values')[6]
                            for iid in win.tree.get_children()))

        # 图片发票可双击补录：模拟编辑对话框保存金额并核对汇总。
        image_invoice = next(item for item in win.invoices if item.source_format == 'image')
        dialog = app.InvoiceEditDialog(win, image_invoice)
        win.update()
        self.assertTrue(dialog.entry_amount.winfo_ismapped())
        dialog.var_no.set('12345678')
        dialog.var_date.set('2026-12-24')
        dialog.var_amount.set('88.50')
        dialog._save()
        self.assertEqual(dialog.result['amount'], app.Decimal('88.50'))
        image_invoice.invoice_no = dialog.result['invoice_no']
        image_invoice.invoice_date = dialog.result['invoice_date']
        image_invoice.amount = dialog.result['amount']
        app.core.recompute_duplicates(win.invoices)
        win._refresh_all()
        self.wait_for_render()
        self.assertTrue(win.lbl_total.cget('text').startswith('¥3,478.50'))

        # 导出仍为可打开的合并 PDF，且原图未被改写。
        with tempfile.TemporaryDirectory() as outdir:
            output = Path(outdir) / 'formats_merged.pdf'
            with patch.object(app.filedialog, 'asksaveasfilename', return_value=str(output)), \
                 patch.object(app.messagebox, 'askyesno', side_effect=[True, False]):
                win._on_export()
            with app.fitz.open(str(output)) as merged:
                self.assertEqual(merged.page_count, 2)
        self.assertEqual(len(list(folder.glob('*.png'))), 1)


if __name__ == '__main__':
    unittest.main()
