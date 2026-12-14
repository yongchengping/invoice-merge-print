"""真实 Tk 窗口的导入、排版和输出回归测试，不使用个人偏好或真实打印机。"""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app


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
        self.assertEqual(win.btn_add.cget('text'), 'Add PDFs')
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


if __name__ == '__main__':
    unittest.main()
