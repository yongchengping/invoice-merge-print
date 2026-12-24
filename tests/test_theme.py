# -*- coding: utf-8 -*-
"""Theme compatibility regression tests: drawing must not depend on bitmap ttk elements."""
import os
import sys
import tkinter as tk
from tkinter import ttk
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from desktop_ui import Theme, BLUE, CARD


class ThemeCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.theme = Theme(self.root, 'TkDefaultFont')

    def tearDown(self):
        self.root.destroy()

    def test_builtin_clam_elements_only(self):
        names = set(self.theme.style.element_names())
        self.assertEqual(self.theme.style.theme_use(), 'clam')
        self.assertFalse(any(name.startswith('Surface.') for name in names))
        self.assertNotIn('Invoice.check', names)
        self.assertNotIn('Invoice.tab', names)
        self.assertNotIn('Invoice.client', names)
        self.assertEqual(self.theme.style.layout('TButton')[0][0], 'Button.border')
        self.assertEqual(self.theme.style.layout('TNotebook.Tab')[0][0], 'Notebook.tab')

    def test_controls_are_mapped_and_sized(self):
        button = ttk.Button(self.root, text='Test', style='Accent.TButton')
        check = ttk.Checkbutton(self.root, text='Check', style='Card.TCheckbutton')
        tabs = ttk.Notebook(self.root)
        tabs.add(tk.Frame(tabs, bg=CARD), text='Tab')
        for widget in (button, check, tabs):
            widget.pack()
        self.root.update_idletasks()
        self.assertGreater(button.winfo_reqwidth(), 20)
        self.assertGreater(button.winfo_reqheight(), 15)
        self.assertGreater(check.winfo_reqheight(), 15)
        self.assertGreater(tabs.winfo_reqheight(), 15)
        self.assertEqual(self.theme.style.lookup('Accent.TButton', 'background'), BLUE)


if __name__ == '__main__':
    unittest.main()