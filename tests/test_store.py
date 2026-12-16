"""隔离测试商店打包，测试身份和测试包不写入正式输出目录。"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32', 'Requires Windows PowerShell')
class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = self.root / 'store'
        self.store.mkdir()
        for item in ('Package.appxmanifest', 'build_msix.ps1'):
            shutil.copyfile(ROOT / 'store' / item, self.store / item)
        self.package = self.store / 'InvoiceMergePrint.msix'
        self.arguments = ('-IdentityName', 'Sample.InvoiceTest', '-Publisher', 'CN=Sample',
                          '-PublisherDisplayName', 'Test & Co', '-DisplayName', '合并 & Print')

    def build(self, *arguments):
        return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                               '-File', str(self.store / 'build_msix.ps1'), *arguments],
                              capture_output=True, timeout=90, cwd=self.root)

    def test_template_and_invalid_versions_fail(self):
        # 给脚本提供完整输入，避免“找不到 EXE”之类的错误掩盖校验失败。
        (self.root / '发票合并打印助手.exe').write_bytes(b'placeholder')
        shutil.copytree(ROOT / 'store/Assets', self.store / 'Assets')
        for args in ((), self.arguments + ('-Version', '1.2.3.1'), self.arguments + ('-Version', '1.65536.3.0')):
            result = self.build(*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'Partner Center' if not args else b'65535', result.stderr)
        self.assertFalse(self.package.exists())

    def test_msix_round_trip(self):
        exe = ROOT / '发票合并打印助手.exe'
        patterns = (Path(os.environ['ProgramFiles(x86)']) / 'Windows Kits/10/bin',
                    Path(os.environ['LOCALAPPDATA']) / 'InvoicePrintAssistant/BuildTools')
        tools = [p for folder in patterns for p in folder.glob('**/x64/MakeAppx.exe')]
        tool = shutil.which('MakeAppx.exe') or (str(tools[-1]) if tools else None)
        if not exe.exists() or not tool:
            self.skipTest('Build the desktop exe and install MakeAppx first')
        shutil.copyfile(exe, self.root / exe.name)
        shutil.copytree(ROOT / 'store/Assets', self.store / 'Assets')
        (self.store / 'Assets/personal.pdf').write_bytes(b'not for distribution')
        (self.root / 'InvoiceMergePrint-source.zip').write_bytes(b'separate release')
        result = self.build(*self.arguments, '-Version', '1.0.2.0')
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode('gbk', 'replace'))
        self.assertFalse(list(self.store.glob('.msix-*')))
        self.assertEqual((self.store / 'Package.appxmanifest').read_bytes(), (ROOT / 'store/Package.appxmanifest').read_bytes())
        with zipfile.ZipFile(self.package) as archive:
            self.assertIsNone(archive.testzip())
            self.assertFalse(any(name.lower().endswith(('.pdf', '.zip', '.tar.gz', '.py')) for name in archive.namelist()))
        unpacked = self.root / 'unpacked'
        subprocess.run([tool, 'unpack', '/p', str(self.package), '/d', str(unpacked)], capture_output=True, check=True)
        manifest = ET.parse(unpacked / 'AppxManifest.xml')
        self.assertEqual(manifest.find('{*}Identity').get('Version'), '1.0.2.0')
        self.assertEqual(manifest.find('{*}Identity').get('Name'), 'Sample.InvoiceTest')
        self.assertEqual(manifest.find('{*}Identity').get('Publisher'), 'CN=Sample')
        self.assertEqual(manifest.find('.//{*}PublisherDisplayName').text, 'Test & Co')
        self.assertEqual(manifest.find('.//{*}DisplayName').text, '合并 & Print')
        self.assertEqual(manifest.find('.//{*}VisualElements').get('DisplayName'), '合并 & Print')
        alias = manifest.find('.//{*}AppExecutionAlias/{*}ExecutionAlias')
        self.assertIsNotNone(alias)
        self.assertEqual(alias.get('Alias'), 'InvoiceMergePrint.exe')
        self.assertEqual(manifest.find('.//{*}Identity').get('Version'), '1.0.2.0')
        self.assertEqual((unpacked / 'InvoiceMergePrint.exe').read_bytes(), exe.read_bytes())


if __name__ == '__main__':
    unittest.main()
