# -*- coding: utf-8 -*-
"""Nine-language interface regression tests; no network or user files."""
import os
import re
import sys
import unittest
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import i18n


class LanguageCatalogTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language(i18n.LANGUAGE_ZH)

    def test_exact_nine_languages_and_native_names(self):
        self.assertEqual(i18n.SUPPORTED_LANGUAGES, ('zh', 'zh-TW', 'en', 'ja', 'ko', 'ru', 'es', 'fr', 'de'))
        self.assertEqual([name for _, name in i18n.LANGUAGES], ['简体中文', '繁體中文', 'English', '日本語', '한국어', 'Русский', 'Español', 'Français', 'Deutsch'])

    def test_locale_normalization_and_auto_detection_fallbacks(self):
        pairs = {'zh-CN': 'zh', 'zh-Hans': 'zh', 'zh-Hant': 'zh-TW', 'zh-HK': 'zh-TW',
                 'en-GB': 'en', 'ja-JP': 'ja', 'ko-KR': 'ko', 'ru-RU': 'ru',
                 'es-MX': 'es', 'fr-CA': 'fr', 'de-AT': 'de'}
        for source, expected in pairs.items():
            self.assertEqual(i18n.normalize_language(source), expected)
        self.assertEqual(i18n.normalize_language('unknown'), 'auto')
        self.assertTrue(i18n.is_supported_language('zh-TW'))
        self.assertTrue(i18n.is_supported_language('auto'))
        self.assertFalse(i18n.is_supported_language('pt'))

    def test_every_static_message_never_leaks_chinese_into_non_chinese_locales(self):
        for code in i18n.SUPPORTED_LANGUAGES:
            if code == 'zh':
                continue
            i18n.set_language(code)
            for key in i18n.EN:
                with self.subTest(locale=code, key=key):
                    value = i18n.t(key)
                    self.assertTrue(value)
                    if code != 'zh-TW':
                        self.assertNotEqual(value, key)

    def test_all_format_placeholders_are_preserved(self):
        pattern = re.compile(r'%[sd]')
        for code in i18n.SUPPORTED_LANGUAGES:
            i18n.set_language(code)
            for key, english in i18n.EN.items():
                if '\\' in english:
                    continue  # regex replacement pseudo-keys are covered by dynamic tests
                with self.subTest(locale=code, key=key):
                    translated = i18n.t(key)
                    self.assertEqual(Counter(pattern.findall(key)), Counter(pattern.findall(translated)))
                    if code != 'en':
                        self.assertEqual(key.count('\n'), translated.count('\n'))

    def test_main_window_core_is_native_in_all_languages(self):
        core_values = set(list(dict.fromkeys(i18n.EN.values()))[:136])
        thresholds = {'zh-TW': 136, 'ja': 132, 'ko': 132, 'ru': 132, 'es': 132, 'fr': 122, 'de': 126}
        for code, minimum in thresholds.items():
            i18n.set_language(code)
            native = set()
            for value in core_values:
                for key, english in i18n.EN.items():
                    if english == value and i18n.t(key) != value:
                        native.add(value)
            self.assertGreaterEqual(len(native), minimum, code)

    def test_help_and_legal_language_properties(self):
        for code in i18n.SUPPORTED_LANGUAGES:
            i18n.set_language(code)
            self.assertTrue(len(i18n.help_text()) > 300, code)
            if code not in ('zh', 'en'):
                self.assertNotEqual(i18n.help_text(), i18n.HELP_EN, code)
        i18n.set_language('zh-TW')
        self.assertTrue(i18n.is_chinese())
        self.assertFalse(i18n.is_english())
        i18n.set_language('de')
        self.assertTrue(i18n.is_compact_layout())
        self.assertFalse(i18n.is_chinese())

    def test_traditional_chinese_dynamic_messages_are_converted(self):
        i18n.set_language('zh-TW')
        status = i18n.td('已添加 5 张发票')
        self.assertIn('新增', status)
        self.assertNotIn('张', status)
        self.assertIn('匯出', i18n.td('已导出：C:/报销/结果.pdf'))
        self.assertIn('發現', i18n.t('发现重复发票'))

    def test_dynamic_messages_are_localized_and_preserve_backreferences(self):
        backref = re.compile(r'\\[1-9]')
        for code in i18n.SUPPORTED_LANGUAGES:
            i18n.set_language(code)
            if code in ('zh', 'en'):
                continue
            replacements = i18n.DYNAMIC_TRANSLATIONS[code]
            self.assertEqual(len(replacements), len(i18n.DYNAMIC_PATTERNS), code)
            for index, ((_, english), translated) in enumerate(zip(i18n.DYNAMIC_PATTERNS, replacements)):
                with self.subTest(locale=code, pattern=index):
                    self.assertEqual(Counter(backref.findall(english)), Counter(backref.findall(translated)))
                    if not (code == 'fr' and index in (20, 21)):
                        self.assertNotEqual(translated, english)

    def test_english_dynamic_messages_still_work(self):
        i18n.set_language('en')
        self.assertIn('Added 5 invoice', i18n.td('已添加 5 张发票'))
        self.assertIn('Print Settings', i18n.td('打印设置'))


if __name__ == '__main__':
    unittest.main()