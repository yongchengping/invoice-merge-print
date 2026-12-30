"""Release-only packaging. The explicit allowlist excludes user data and credentials."""
import hashlib
from importlib import metadata
from pathlib import Path
import shutil
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE_NAME = "InvoiceMergePrint-1.1.0-source.zip"

UPSTREAM = {
    'vendor/artifex/PyMuPDF-1.24.11.tar.gz': '6e45e57f14ac902029d4aacf07684958d0e58c769f47d9045b2048d0a3d20155',
    'vendor/artifex/mupdf-1.24.10-source.tar.gz': '93aa1a21d4696ed630d305cf549f281d5b69a490a8c4fab8214f68af325d57ea',
    'vendor/artifex/mupdf-revisions.json': 'a120b6dcd561f523ea655b175b4578a9fcdff4300796adbac30265313c80f63f',
    'LICENSE': '0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0',
}
FILES = (
    'app.py', 'i18n.py', 'translations_data.py', 'desktop_ui.py', 'invoice_core.py', 'invoice_ofd.py', 'invoice_xml.py', 'shortcuts.py', 'updates.py', '.gitignore', '.gitattributes',
    'README.md', 'README_EN.md', 'TERMS.md', 'PRIVACY.md', 'BUILD.md', 'THIRD_PARTY.md',
    'build.spec', 'requirements.txt', 'requirements-dev.txt', '启动.bat', '构建EXE.bat', '生成商店安装包.bat',
    'assets/icon.png', 'assets/icon.ico', 'tools/make_icon.py', 'tools/make_store_assets.py',
    'tools/make_samples.py', 'tools/make_ofd_samples.py', 'tools/make_xml_samples.py', 'tools/build_source.py', 'docs/UPDATE.md',
    'store/Package.appxmanifest', 'store/build_msix.ps1', 'store/latest.example.json',
    'store/README.md', 'store/listings.json', 'store/微软商店提交指南.md', 'store/privacy.html', 'store/terms.html',
    'tests/test_core.py', 'tests/test_store.py', 'tests/test_ui_helpers.py', 'tests/test_updates.py',
    'tests/test_workspace.py', 'tests/test_source.py', 'tests/test_shortcuts.py', 'tests/test_listings.py',
    'tests/test_language_ui.py', 'tests/test_languages.py', 'tests/test_runtime.py', 'tests/test_theme.py',
    'tests/test_formats.py', 'tests/test_ofd.py', 'tests/test_xml.py', 'tests/test_examples.py', 'tests/test_expenses_print.py',
    *('licenses/' + n + '.txt' for n in ('Python', 'Tcl-Tk', 'Pillow', 'pywin32', 'Pythonwin', 'win32com', 'PyInstaller')),
    *('store/Assets/' + n + '.png' for n in ('StoreLogo', 'Square44x44Logo', 'Square71x71Logo',
                                          'Square150x150Logo', 'Square310x310Logo', 'Wide310x150Logo')),
    *('docs/' + n + '.png' for n in ('screenshot_main', 'screenshot_en', 'screenshot_empty', 'screenshot_summary',
                                   'screenshot_summary_en', 'store_en_1600x900', 'store_zh_1600x900', 'store_icon_300x300')),
    *UPSTREAM,
)


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def make_archive(root, target):
    # Fixed metadata keeps two builds from the same tree byte-for-byte identical.
    root = root.resolve()
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        staged = Path(directory) / SOURCE_NAME
        with ZipFile(staged, 'w') as archive:
            for name in FILES:
                path = root / name
                if path.resolve(strict=True) != path or not path.is_file():
                    raise ValueError('Invalid source path: ' + name)
                if name in UPSTREAM and sha256(path) != UPSTREAM[name]:
                    raise ValueError('Source checksum mismatch: ' + name)
                info = ZipInfo(name)
                info.compress_type = ZIP_STORED if name.endswith('.tar.gz') else ZIP_DEFLATED
                with path.open('rb') as inp, archive.open(info, 'w') as dest:
                    shutil.copyfileobj(inp, dest, length=1024 * 1024)
        staged.replace(target)


def check_build_versions():
    import fitz
    if fitz.version[:2] != ('1.24.11', '1.24.10'):
        raise ValueError('Check the PyMuPDF and MuPDF source versions before packaging.')
    for lib, expected in [('Pillow', '10.1.0'), ('pywin32', '310'), ('pyinstaller', '6.17.0')]:
        if metadata.version(lib) != expected:
            raise ValueError('Check versions and third-party notices: ' + lib)


if __name__ == '__main__':
    check_build_versions()
    output = ROOT / 'dist' / SOURCE_NAME
    output.parent.mkdir(exist_ok=True)
    make_archive(ROOT, output)
    print(output, sha256(output))
