"""Open-source release tests. No external publishing or network access."""
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from tools import build_source as release


class SourceTests(unittest.TestCase):
    def test_notices_and_version(self):
        text = app.open_source_notices()
        for phrase in ('GNU AFFERO GENERAL PUBLIC LICENSE', 'AGPL-3.0-only', 'END OF TERMS AND CONDITIONS',
                       'PyMuPDF ' + app.fitz.VersionBind, 'MuPDF ' + app.fitz.VersionFitz, 'Bootloader Exception'):
            self.assertIn(phrase, text)
        manifest = ET.parse(ROOT / 'store/Package.appxmanifest')
        self.assertEqual(manifest.find('{*}Identity').get('Version'), app.APP_VERSION + '.0')
        self.assertIn(app.APP_VERSION, release.SOURCE_NAME)

    def test_source_allowlist(self):
        self.assertEqual(len(set(release.FILES)), len(release.FILES))
        for name in release.FILES:
            self.assertFalse(name.lower().endswith(('.pdf', '.pfx', '.exe', '.msix', '.zip', '.log', '.pyc')))
            self.assertNotIn('..', Path(name).parts)
            if not name.endswith('.tar.gz'):
                self.assertTrue((ROOT / name).is_file(), name)
        for name in ('app.py', 'shortcuts.py', 'translations_data.py', 'LICENSE', 'build.spec',
                     'tools/make_samples.py', 'store/build_msix.ps1', 'store/listings.json'):
            self.assertIn(name, release.FILES)
        # The version manifest is self-referential; main always serves its latest copy.
        self.assertNotIn('SOURCES.md', release.FILES)

    def test_no_private_files_and_no_partial_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / release.SOURCE_NAME
            for name in ('app.py', 'private.pdf', 'config.json', 'signing.pfx', 'local.log'):
                (root / name).write_bytes(b'demo')
            with patch.object(release, 'FILES', ('app.py',)):
                release.make_archive(root, output)
            with ZipFile(output) as z:
                self.assertEqual(z.namelist(), ['app.py'])
            initial = output.read_bytes()
            (root / 'LICENSE').write_bytes(b'corrupt')
            with patch.object(release, 'FILES', ('app.py', 'LICENSE')), self.assertRaises(ValueError):
                release.make_archive(root, output)
            self.assertEqual(output.read_bytes(), initial)

    @unittest.skipUnless(all((ROOT / name).exists() for name in release.UPSTREAM), 'Full release sources required')
    def test_full_source_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / release.SOURCE_NAME
            release.make_archive(ROOT, output)
            with ZipFile(output) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(tuple(z.namelist()), release.FILES)
                self.assertEqual(z.read('app.py'), (ROOT / 'app.py').read_bytes())
                self.assertEqual(z.read('LICENSE'), (ROOT / 'LICENSE').read_bytes())


if __name__ == '__main__':
    unittest.main()
