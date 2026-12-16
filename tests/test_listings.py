"""Nine Store descriptions are public, complete, and consistent with version 1.0.2."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app


class StoreListingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (ROOT / 'store/listings.json').open(encoding='utf-8') as handle:
            cls.data = json.load(handle)

    def test_nine_expected_languages(self):
        expected = {'zh-CN', 'zh-TW', 'en-US', 'ja-JP', 'ko-KR', 'ru-RU', 'es-ES', 'fr-FR', 'de-DE'}
        self.assertEqual(set(self.data['locales']), expected)
        self.assertEqual(self.data['version'], app.APP_VERSION)

    def test_each_description_is_localized_and_complete(self):
        expected_words = {'zh-CN': '发票', 'zh-TW': '發票', 'en-US': 'invoices',
                          'ja-JP': '請求書', 'ko-KR': '청구서', 'ru-RU': 'счетов',
                          'es-ES': 'facturas', 'fr-FR': 'factures', 'de-DE': 'Rechnungen'}
        source = 'https://github.com/yongchengping/invoice-merge-print/blob/main/SOURCES.md'
        for code, entry in self.data['locales'].items():
            with self.subTest(locale=code):
                desc = entry['description']
                terms = entry['licenseTerms']
                self.assertEqual(entry['languageCode'], code)
                self.assertIn(expected_words[code], desc)
                self.assertGreater(len(desc), 300)
                self.assertLessEqual(len(desc), 10000)
                self.assertIn('PDF', desc)
                self.assertIn('AGPL', desc)
                self.assertIn('AGPL-3.0-only', terms)
                self.assertIn(source, terms)
                self.assertIn(app.APP_VERSION, terms)
                self.assertNotIn('{SOURCE}', desc + terms)
                self.assertNotIn('TODO', (desc + terms).upper())


if __name__ == '__main__':
    unittest.main()