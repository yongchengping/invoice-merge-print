"""商店版桌面快捷方式回归测试：只在临时目录创建 .lnk，不触碰真实桌面。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
import shortcuts


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows shortcut support')
class DesktopShortcutTests(unittest.TestCase):
    def test_shortcut_uses_stable_alias_and_cached_icon(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            desktop = root / 'Desktop'
            desktop.mkdir()
            alias = root / 'InvoiceMergePrint.exe'
            alias.write_bytes(b'alias')
            icon = root / 'source.ico'
            icon.write_bytes(b'icon-v1')
            cache = root / 'cache'
            link_path = shortcuts.create_desktop_shortcut(
                desktop_dir=desktop, target_path=alias, icon_source=icon,
                icon_cache_dir=cache,
            )
            self.assertEqual(link_path.parent, desktop)
            self.assertEqual(link_path.name, 'PDF 发票合并打印助手.lnk')
            self.assertEqual((cache / shortcuts.ICON_FILENAME).read_bytes(), b'icon-v1')
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            try:
                shell = win32com.client.Dispatch('WScript.Shell')
                link = shell.CreateShortcut(str(link_path))
                actual_target = link.TargetPath
                actual_workdir = link.WorkingDirectory
                actual_description = link.Description
                actual_icon = link.IconLocation
                del link, shell
            finally:
                pythoncom.CoUninitialize()
            self.assertEqual(os.path.normcase(actual_target), os.path.normcase(str(alias)))
            self.assertEqual(actual_workdir, str(alias.parent))
            self.assertEqual(actual_description, shortcuts.DESCRIPTION)
            self.assertIn(str(cache / shortcuts.ICON_FILENAME), actual_icon)

    def test_missing_alias_does_not_create_shortcut(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            desktop = root / 'Desktop'
            desktop.mkdir()
            with self.assertRaises(FileNotFoundError):
                shortcuts.create_desktop_shortcut(
                    desktop_dir=desktop, target_path=root / 'missing.exe'
                )
            self.assertEqual(list(desktop.iterdir()), [])

    def test_first_run_only_marks_success_for_packaged_build(self):
        config = dict(app.DEFAULT_CONFIG)
        fake = SimpleNamespace(config_data=config)
        with patch.object(app.updates, 'is_msix_packaged', return_value=False), \
             patch.object(app.shortcuts, 'create_desktop_shortcut') as create, \
             patch.object(app, 'save_config') as save:
            self.assertFalse(app.InvoiceApp._ensure_store_shortcut(fake))
            create.assert_not_called()
            save.assert_not_called()
        with patch.object(app.updates, 'is_msix_packaged', return_value=True), \
             patch.object(app.shortcuts, 'create_desktop_shortcut') as create, \
             patch.object(app, 'save_config') as save:
            self.assertTrue(app.InvoiceApp._ensure_store_shortcut(fake))
            create.assert_called_once()
            self.assertTrue(config['desktop_shortcut_created'])
            save.assert_called_once_with(config)
            create.reset_mock()
            save.reset_mock()
            self.assertFalse(app.InvoiceApp._ensure_store_shortcut(fake))
            create.assert_not_called()
            save.assert_not_called()


if __name__ == '__main__':
    unittest.main()