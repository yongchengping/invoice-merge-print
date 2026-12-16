# -*- coding: utf-8 -*-
"""Regression tests for safe self-relaunch after language changes."""
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import app


class RelaunchTests(unittest.TestCase):
    def tearDown(self):
        app.i18n.set_language('zh')

    def test_pyinstaller_environment_is_scrubbed_without_mutating_parent(self):
        original = {'_PYI_ARCHIVE_FILE': 'old', '_PYI_APPLICATION_HOME_DIR': 'old',
                    '_PYI_PARENT_PROCESS_LEVEL': '1', '_MEIPASS2': 'old',
                    'TCL_LIBRARY': 'old', 'TK_LIBRARY': 'old', 'TIX_LIBRARY': 'old',
                    'PATH': 'keep-me', 'APPDATA': 'keep-config'}
        clean = app._relaunch_environment(original)
        self.assertEqual(clean, {'PATH': 'keep-me', 'APPDATA': 'keep-config'})
        self.assertIn('_PYI_ARCHIVE_FILE', original)

    def test_restart_command_for_frozen_and_source_modes(self):
        with patch.object(sys, 'argv', ['invoice.exe', 'a.pdf']), patch.object(sys, 'frozen', True, create=True):
            self.assertEqual(app._relaunch_command(), [sys.executable, 'a.pdf'])
        with patch.object(sys, 'argv', ['app.py']), patch.object(sys, 'frozen', False, create=True):
            command = app._relaunch_command()
            self.assertEqual(command[0], sys.executable)
            self.assertEqual(command[1], os.path.abspath(app.__file__))

    def test_spawn_uses_clean_environment_and_no_shell(self):
        with patch.object(app.subprocess, 'Popen', return_value=object()) as popen, \
             patch.object(app, '_relaunch_command', return_value=['invoice.exe']), \
             patch.dict(os.environ, {'_PYI_ARCHIVE_FILE': 'stale', 'KEEP': '1'}, clear=True):
            app._spawn_relaunch()
        args, kwargs = popen.call_args
        self.assertEqual(args, (['invoice.exe'],))
        self.assertEqual(kwargs['env'], {'KEEP': '1'})
        self.assertTrue(kwargs['close_fds'])

    def test_successful_restart_closes_old_window(self):
        fake = SimpleNamespace(destroy=Mock())
        with patch.object(app, '_spawn_relaunch', return_value=object()) as spawn:
            app.InvoiceApp._restart_app(fake)
        spawn.assert_called_once_with()
        fake.destroy.assert_called_once_with()

    def test_failed_restart_keeps_window_and_shows_error(self):
        fake = SimpleNamespace(destroy=Mock())
        with patch.object(app, '_spawn_relaunch', side_effect=OSError('boom')), \
             patch.object(app.messagebox, 'showerror') as error:
            app.InvoiceApp._restart_app(fake)
        fake.destroy.assert_not_called()
        error.assert_called_once()
        self.assertIn('boom', error.call_args.args[1])


if __name__ == '__main__':
    unittest.main()