# 构建 1.1.0 / Building 1.1.0

Microsoft Store 版和源码分开下载。完整源码附件名为 `InvoiceMergePrint-1.1.0-source.zip`，包含 `vendor/artifex` 下的两份第三方源码，以及本版新增的 `invoice_ofd.py`、`invoice_xml.py` 和对应多格式测试。普通 Git 检出只含应用源文件和版本清单，可以直接用固定版本的 Python 依赖构建。

The full source release includes both third-party archives in `vendor/artifex`. A Git checkout uses pinned dependencies from PyPI. To rebuild the full source archive from a checkout, copy the two `.tar.gz` files from the matching source release into `vendor/artifex` first. Do not commit the archives to Git.

## 运行与测试 / Run and test

本版构建环境为 Windows x64、CPython 3.8.3、Tcl/Tk 8.6。建议在独立环境中复现此版本。安装依赖需要网络。测试样票由脚本生成，需要微软雅黑字体和图形桌面。请在新的工作目录中生成样票，以免覆盖已有同名样票。

This release was built on Windows x64 with CPython 3.8.3 and Tcl/Tk 8.6. Use an isolated environment. The sample generator requires Microsoft YaHei. GUI tests need a Windows desktop. Generate samples in a fresh working directory.

```bat
python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install -r requirements-dev.txt
python tools\make_samples.py
python tools\make_ofd_samples.py
python tools\make_xml_samples.py
python -m unittest discover -s tests -v
python app.py
```

## 打包 / Package

```bat
python -m PyInstaller --noconfirm --clean build.spec
copy /Y "dist\发票合并打印助手.exe" .
python tools\build_source.py
```

`构建EXE.bat` 也能构建并复制 EXE。双击 `生成商店安装包.bat`，输入你自己的应用标识和预留名称。需要 Windows SDK 的 MakeAppx。直接运行 EXE 即可试用修改版，无需商店身份或签名。仅在分发时单独提供对应源码，并在对应下载页面清楚列出获取方式。

Run the rebuilt EXE directly to use a modified version. To build an MSIX, install the Windows SDK packaging tools and run `生成商店安装包.bat` with your own Partner Center identity. The manifest in this tree is a template. The optional source packaging command checks the source hashes and writes a separate file in `dist`. Provide access to the matching source from the download listing for every binary release.

## PDF 组件 / PDF components

- `vendor/artifex/PyMuPDF-1.24.11.tar.gz` is the unmodified source distribution from [PyPI](https://pypi.org/project/PyMuPDF/1.24.11/#files). Its `setup.py` identifies MuPDF 1.24.10.
- `vendor/artifex/mupdf-1.24.10-source.tar.gz` combines [MuPDF 1.24.10](https://github.com/ArtifexSoftware/mupdf/tree/1.24.10) and the 14 submodule snapshots listed in `mupdf-revisions.json`. Each row records the path, repository under ArtifexSoftware and Git commit. Two relative symbolic links in third-party project documentation and build files are stored as copies of their targets for Windows extraction. No library source code was edited.
- For a local source build of the bindings, extract both archives into a short path. Follow the toolchain requirements in the included `PyMuPDF-1.24.11/setup.py` and MuPDF `README`. Use a Visual Studio C++ environment with Python development files and SWIG. Set `PYMUPDF_SETUP_MUPDF_BUILD` to the absolute path of the extracted MuPDF source directory, then run `python -m pip wheel .` in `PyMuPDF-1.24.11`. Install the resulting wheel before building the application. The distributed application uses the original Windows wheel.
- `tools/build_source.py` records SHA-256 checksums for the upstream archives, revision list and license. See [THIRD_PARTY.md](THIRD_PARTY.md) and [LICENSE](LICENSE).
