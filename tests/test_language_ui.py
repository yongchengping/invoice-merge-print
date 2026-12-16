# -*- coding: utf-8 -*-
"""Real Tk integration test across all nine interface languages."""
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
import i18n


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows desktop')
class LanguageWorkspaceTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language('zh')

    def test_every_language_renders_and_recognizes_realistic_invoices(self):
        paths = [str(p) for p in sorted((ROOT / '示例发票（虚构）').glob('*.pdf'))]
        self.assertGreaterEqual(len(paths), 2)
        for code in i18n.SUPPORTED_LANGUAGES:
            with self.subTest(locale=code):
                config = dict(app.DEFAULT_CONFIG, language=code)
                with patch.object(app, 'load_config', return_value=config), \
                     patch.object(app.updates, 'feed_url', return_value=''):
                    win = app.InvoiceApp()
                errors = []
                win.report_callback_exception = lambda typ, exc, tb: errors.append(exc)
                try:
                    win.update()
                    self.assertIn(i18n.t(app.APP_NAME), win.title())
                    self.assertIn(app.APP_VERSION, win.title())
                    win._add_paths(paths[:2])
                    deadline = time.monotonic() + 9
                    while time.monotonic() < deadline:
                        win.update()
                        if (win._preview_job is None and win._resize_job is None
                                and win.preview_composite is not None):
                            break
                        time.sleep(0.02)
                    else:
                        self.fail('Preview did not settle: ' + code)
                    self.assertEqual(len(win.invoices), 2)
                    self.assertTrue(all(len(inv.invoice_no) == 20 and inv.amount is not None for inv in win.invoices))
                    self.assertEqual(win.preview_composite.page_count, 1)
                    self.assertEqual(win.lbl_total.cget('text'), '¥3,390.00')
                    self.assertEqual(errors, [])
                finally:
                    win._close_preview()
                    for job in win.tk.call('after', 'info'):
                        try:
                            win.after_cancel(job)
                        except Exception:
                            pass
                    win.destroy()
                    i18n.set_language('zh')


if __name__ == '__main__':
    unittest.main()