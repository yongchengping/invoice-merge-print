# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：单文件、无控制台、内置图标。"""

# 影响范围：仅嵌入离线许可证。完整源码单独发布，不随 EXE 解压。
notices = ['Python', 'Tcl-Tk', 'Pillow', 'pywin32', 'Pythonwin', 'win32com', 'PyInstaller']

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=[],
    datas=[("assets/icon.png", "assets"), ("assets/icon.ico", "assets"), ("LICENSE", "."), ("THIRD_PARTY.md", ".")]
          + [("licenses/" + library + ".txt", "licenses") for library in notices],
    hiddenimports=["win32print", "win32ui", "win32con", "win32api", "win32gui", "pythoncom", "win32com.client", "PIL.ImageWin", "PIL.ImageOps", "invoice_ofd", "invoice_xml"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "fontTools", "lxml", "cffi", "_cffi_backend", "cryptography", "requests",
        "numpy",
        "pandas",
        "matplotlib",
        "scipy",
        "IPython",
        "pytest",
        "PyQt5",
        "PySide2",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="发票合并打印助手",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/icon.ico",
)
