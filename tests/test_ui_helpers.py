# -*- coding: utf-8 -*-
"""界面辅助逻辑 / 多语言测试。"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app
import i18n


class PageRangeTests(unittest.TestCase):

    def test_single_and_range(self):
        self.assertEqual(app.parse_page_range("1-3,5", 5), [0, 1, 2, 4])

    def test_chinese_comma_and_spaces(self):
        self.assertEqual(app.parse_page_range("1，3 - 4", 5), [0, 2, 3])

    def test_out_of_range(self):
        with self.assertRaises(ValueError):
            app.parse_page_range("1-6", 5)
        with self.assertRaises(ValueError):
            app.parse_page_range("0", 5)
        with self.assertRaises(ValueError):
            app.parse_page_range("3-1", 5)
        with self.assertRaises(ValueError):
            app.parse_page_range("abc", 5)

    def test_format_indices(self):
        self.assertEqual(app.format_page_indices([0, 1, 2, 4]), "1-3,5")
        self.assertEqual(app.format_page_indices([0]), "1")
        self.assertEqual(app.format_page_indices([]), "")


class I18nTests(unittest.TestCase):

    def tearDown(self):
        i18n.set_language(i18n.LANGUAGE_ZH)

    def test_english_static(self):
        i18n.set_language(i18n.LANGUAGE_EN)
        self.assertEqual(i18n.t("打印设置"), "Print Settings")
        self.assertEqual(i18n.t("未知字符串"), "未知字符串")

    def test_english_dynamic(self):
        i18n.set_language(i18n.LANGUAGE_EN)
        self.assertIn("Added 5 invoice", i18n.td("已添加 5 张发票"))
        self.assertIn("Print Settings", i18n.td("打印设置"))
        self.assertNotIn("；", i18n.td("已添加 1 张发票；最后一张将单独占半页"))

    def test_help_english(self):
        i18n.set_language(i18n.LANGUAGE_EN)
        self.assertIn("Getting started", i18n.help_text())
        self.assertIn("A4", i18n.help_text())


class ConfigMigrationTests(unittest.TestCase):

    def setUp(self):
        self.original_path = app.CONFIG_PATH
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        app.CONFIG_PATH = self.path

    def tearDown(self):
        app.CONFIG_PATH = self.original_path
        try:
            os.remove(self.path)
        except OSError:
            pass

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)

    def test_old_chinese_policy(self):
        self.write({"dup_policy": "自动跳过", "footer": True})
        config = app.load_config()
        self.assertEqual(config["dup_policy"], app.DUP_POLICY_SKIP)
        self.assertFalse(config["footer"])

    def test_language_value(self):
        self.write({"language": "en"})
        config = app.load_config()
        self.assertEqual(config["language"], i18n.LANGUAGE_EN)

    def test_invalid_language(self):
        self.write({"language": "xx"})
        config = app.load_config()
        self.assertEqual(config["language"], "auto")

    def test_shortcut_marker_is_boolean_and_defaults_false(self):
        self.write({})
        self.assertFalse(app.load_config()['desktop_shortcut_created'])
        self.write({'desktop_shortcut_created': 'yes'})
        self.assertFalse(app.load_config()['desktop_shortcut_created'])
        self.write({'desktop_shortcut_created': True})
        self.assertTrue(app.load_config()['desktop_shortcut_created'])


if __name__ == "__main__":
    unittest.main()
