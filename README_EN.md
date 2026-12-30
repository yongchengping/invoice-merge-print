# Invoice Merge & Print

A Windows desktop utility that merges **two invoices onto one sheet** (top/bottom, left/right, or one per page), recognizes and totals invoice amounts, checks for duplicates, and prints directly to a selected printer. It imports **PDF, images (JPG/JPEG/PNG/BMP/TIFF/WebP/GIF), OFD and XML** invoices, plus **ZIP archives**; formats can be mixed and merged with PDFs. Supports A4/A5/B5/Letter/Legal and nine interface languages: Simplified Chinese, Traditional Chinese, English, Japanese, Korean, Russian, Spanish, French and German.

All invoice files (PDF, images, OFD, XML, ZIP) are processed locally. Nothing is uploaded and original files are read-only and never modified.

![Main window](docs/screenshot_en.png)

## Source and licensing

Current version: 1.1.0. The application is licensed under [GNU AGPL v3 only](LICENSE). The full release archive `InvoiceMergePrint-1.1.0-source.zip` includes the application, the OFD/XML modules, PyMuPDF and MuPDF source. Microsoft Store listing descriptions are available in nine languages: Simplified Chinese, Traditional Chinese, English, Japanese, Korean, Russian, Spanish, French and German. It is available separately from the installer. See [build instructions](BUILD.md) and [third-party notices](THIRD_PARTY.md). About → Open source displays the licenses offline.

## Quick start

1. Run **`发票合并打印助手.exe`** (the UI supports nine languages).
2. Click **“+ Add invoices”** to add invoice files: one or more PDFs, images (JPG/JPEG/PNG/BMP/TIFF/WebP/GIF), OFD or XML files, or a ZIP archive. **“Add folder”** imports every supported invoice file in a folder (including ZIP members).
3. The app reads the invoice number, date, and total amount (XML fields are read directly), then shows:
   - total amount of all recognized invoices
   - amount per sheet
   - number of sheets required
4. Double-click a row to correct the invoice number, date, or amount. Image invoices have no text layer and are marked **“Image invoice”**, so enter the number, date and amount manually. OFD files are rendered to print pages and XML files are turned into generated print pages; check their layout before merging, exporting or printing.
5. Click **“Export PDF”** to save the merged file, or **“Print”** to choose a printer, copies, and pages.

You can also drag invoice files (PDF, images, OFD, XML, ZIP) onto the exe, or pass file paths on the command line.

## Features

| Feature | Description |
|---|---|
| Two per page | Invoices are paired in list order; #1/#2 on the first page (top/bottom), #3/#4 on the second, etc. |
| Multi-format import | Import PDF, images (JPG/JPEG/PNG/BMP/TIFF/WebP/GIF), OFD and XML invoices; formats can be mixed, merged, exported and printed together. ZIP archives and “Add folder” import batches. |
| Image invoices | Images have no text layer and are marked “Image invoice”; double-click to enter the invoice number, date and amount. Each frame of a multi-page TIFF is a separate invoice; animated GIF/WebP files use the first frame only. |
| OFD invoices | Each page is rendered to a print page for preview, merging and printing; the invoice number, date and amount are read from the page text. From page 2 onward, a page without “价税合计” in its text is treated as a continuation or item-list page: its amount is left blank, excluded from totals, and a warning is shown. Rendering is approximate, so check the layout. |
| XML invoices | Structured e-invoice data is read and rendered into a single printable page (one XML file = one invoice). If there are more than 200 line items, only the first 200 are printed with a notice. Verify the generated page and its fields before use. |
| ZIP archives | Safely extracted; every supported invoice inside is imported. Rows show “archive.zip / member”. The original archive is never modified. |
| Folder & command line | “Add folder” imports every supported file in a folder; files can also be dropped on the exe or passed as command-line paths. |
| Sorting | Sort by file name, invoice date, amount, or invoice number, ascending or descending; manual order remains available. |
| Orientation / layout | A4/A5/B5/Letter/Legal, portrait or landscape; two invoices top/bottom, left/right, or one per page. |
| Update check | Store builds update automatically; standalone builds can use an optional HTTPS update feed and are notified at startup or from About. |
| Keep aspect ratio | Each invoice is scaled and centered without stretching or cropping. |
| Amount recognition | Reads the total from the “价税合计（小写）” field; supports old VAT e-invoices and fully digital invoices. OFD amounts come from the rendered page text and XML amounts from structured fields. |
| Page summary | Shows the invoices on each sheet, their amounts, the page total, and the cumulative total. |
| Expense categories | Sort by category or double-click to correct it. Classification uses invoice text, then file names (no image OCR). It does not change totals, duplicate checks or source files. |
| Direct printing | Select a printer, 1–99 collated copies, and all/current/custom pages (e.g. `1-3,5`). Choose black & white (grayscale), fast (200 dpi) or high quality (300 dpi for fine print). These settings do not change normal PDF exports. |
| Duplicate detection | Matches by invoice number first, then by page fingerprint; skip or keep duplicates. |
| Row actions | Select multiple rows (Ctrl/Shift) and click “Remove”, or click “Delete” in the Action column. |
| Manual entry | Edit invoice number/date/amount; image invoices require manual entry of the number, date and amount. |
| Preview zoom | Zoom from fit-to-window up to 400% with +/− or Ctrl+wheel; drag/scroll to inspect. |
| Multilingual | Nine interface languages: Simplified Chinese, Traditional Chinese, English, Japanese, Korean, Russian, Spanish, French and German; follows the Windows display language or can be switched in the header. |
| Offline & private | No network access; original invoice files are read-only. Conversion caches and extracted ZIP files stay in `%TEMP%\InvoicePrintAssistant` on this PC. |

## Amounts and duplicates

- **Amount**: the app reads the “价税合计（小写）” total and supports old VAT e-invoices and fully digital invoices. OFD amounts come from the rendered page text; XML amounts come from structured fields. Images have no text layer and are marked “Image invoice”; double-click to enter the amount manually.
- Invoices with no recognized amount are excluded from totals; page summaries and footers note how many amounts are missing.
- **Duplicates**: matched by **invoice number** first; when no number is available, a page text or image fingerprint is used (image invoices are compared by image fingerprint). After you enter an invoice number manually, duplicates are recalculated using the new number. Invoices imported from ZIP archives are checked like any other file.
- When a duplicate is added, the app asks by default:
  - **Skip duplicate (recommended)** — excluded from totals and printing, recorded under “Duplicates”;
  - **Add anyway** — kept in the list and highlighted in red for manual review.
- Change the **Duplicates** dropdown below the list to skip automatically or allow duplicates.

## Printing

“Print” opens an in-app dialog:

- **Printer** — all locally installed printers, with a Refresh button.
- **Copies** — 1–99, collated.
- **Pages** — all pages, the current preview page, or a custom range such as `1-3,5` (sheet numbers).
- Pages are scaled to the printer's printable area; the print orientation and paper follow the main Orientation/Paper settings.

## Language

- On first launch the app follows the Windows display language.
- Use **Language** in the upper-right corner to choose **Auto (system) / 中文 / English**.
- Changing the language restarts the app and clears the current list, so export first if needed.

## About, updates, and terms

The **About** button in the header shows the version and provides:

- **Privacy** — local-only processing, no telemetry, no uploads;
- **Terms of use** — see [TERMS.md](TERMS.md);
- **Check for updates** — Store builds update automatically; the button opens the Microsoft Store updates page.

## Updates

- **Microsoft Store builds** update automatically after a new MSIX submission.
- **Standalone builds** can point `UPDATE_FEED_URL` in [updates.py](updates.py) to an HTTPS JSON feed (see `store/latest.example.json`). The app checks at startup or from About and opens the download page when a newer version exists.
- The feed URL is empty by default; no network request is made while it is empty.
- See [docs/UPDATE.md](docs/UPDATE.md) for the feed format and release steps.

## Files

| Path | Description |
|---|---|
| `发票合并打印助手.exe` | Standalone executable (recommended for sharing) |
| `启动.bat` | Launcher: starts the exe, or `app.py` with local Python if no exe is present |
| `app.py` / `desktop_ui.py` | Desktop UI, widget theme and graphics |
| `invoice_core.py` | Core invoice parsing, amount calculation, duplicate detection and merging; format detection, image/OFD/XML conversion cache and safe ZIP extraction |
| `invoice_ofd.py` | OFD e-invoice parsing and print-page rendering (OFD → PDF pages) |
| `invoice_xml.py` | XML e-invoice structured parsing and print-page generation |
| `i18n.py` / `translations_data.py` | Nine interface languages, dynamic messages and language detection |
| `shortcuts.py` | Creates the desktop shortcut on first launch of the Store build only |
| `tools/build_source.py` | Builds the versioned source archive from a strict allowlist |
| `updates.py` | Optional standalone update check (feed URL empty by default) |
| `docs/UPDATE.md` | Update feed format and release steps for standalone builds |
| `README_EN.md` | English documentation |
| `PRIVACY.md` / `TERMS.md` | Privacy policy / terms of use |
| `store/` | Microsoft Store MSIX packaging templates and guide |
| `示例发票（虚构）/` | 11 generated fictional samples: six PDFs (`06` shares its invoice number with `01` to test duplicate detection), one OFD, one XML, two PNG/JPG images without a text layer (no OCR; enter their details manually), and one ZIP containing two PDFs with unique numbers, one inside a nested ZIP. None are real invoices. |
| `tests/` | Core logic and UI automation tests |
| `tests/test_formats.py` | Image, OFD, XML and ZIP multi-format import and mixed-merge tests |
| `tests/test_ofd.py` | OFD parsing and rendering tests |
| `tests/test_xml.py` | XML parsing and print-page generation tests |
| `tests/test_examples.py` | Bundled-sample fields, image-only samples, nested ZIP and mixed-merge tests |
| `assets/icon.ico` | Application icon |
| `build.spec` | PyInstaller configuration (single file, no console) |
| `构建EXE.bat` | Rebuilds the exe |
| `requirements.txt` / `requirements-dev.txt` | Runtime / packaging dependencies |
| `dist/InvoiceMergePrint-1.1.0-source.zip` | Full 1.1.0 source archive produced by `python tools/build_source.py` (separate from the installer) |

Images, OFD and XML conversion caches and extracted ZIP members are written only to the local system temp folder `%TEMP%\InvoicePrintAssistant` (`converted` and `archives`), nothing is uploaded, and original invoice files are never modified. Extracted ZIP folders are removed when the app exits normally; conversion caches can be deleted after closing the app.

## Requirements

- Windows 10/11 (64-bit)
- No Python required when using the packaged exe.

## Privacy

The app does not connect to the internet, does not collect telemetry, and does not modify original invoice files. Images, OFD and XML are converted to temporary print pages and ZIP archives are extracted only in `%TEMP%\InvoicePrintAssistant` on this PC. See [PRIVACY.md](PRIVACY.md).

## FAQ

**Which invoice files are supported?**
PDF, images (JPG/JPEG/PNG/BMP/TIF/TIFF/WebP/GIF), OFD and XML, plus ZIP archives containing them. Formats can be mixed and merged together. You can also use “Add folder”, drop invoice files on the exe, or pass paths on the command line.

**Why are the number, date and amount missing for an image invoice?**
Images have no text layer, so the app cannot read them automatically and marks them “Image invoice”. Double-click the row to enter the invoice number, date and amount; the invoice can then be previewed, merged, exported and printed like a PDF. Each frame of a multi-page TIFF becomes a separate invoice; animated GIF/WebP files use only the first frame.

**Do OFD and XML invoices look exactly like the originals?**
OFD files are rendered page by page to print pages, with all pages retained, and amounts are read from the rendered page text. For XML, the app reads structured e-invoice data and generates a one-page print view (one XML file = one invoice; if there are more than 200 line items, only the first 200 are printed with a notice).

Each page of a multi-page OFD invoice appears as its own row. From page 2 onward, a page whose text does not contain “价税合计” is treated as a continuation or item-list page: its amount is left blank, excluded from totals, and a check warning is shown. Even “小计” or “总计” on that page is not treated as another invoice's total. If such a continuation page is actually a separate invoice, double-click it and enter the amount manually. A later page that does contain “价税合计” is read normally.

The built-in OFD renderer approximates text, images, paths, templates/watermarks, rotation, strokes and HScale. Complex vector graphics, special fonts or JBIG2 images may not be fully reproduced, and generated XML pages may also differ from the original layout. Check the layout, invoice number, date and amount before reimbursement or accounting. XML that is not a recognized invoice, or that contains DTD/ENTITY declarations or unsafe content, is rejected.

**How are files inside a ZIP archive shown?**
The archive is safely extracted and every supported invoice inside is imported (single files and nested ZIP archives; encrypted, oversized or overlong archives are skipped with a message). Rows show “archive.zip / member”. The original archive is never modified.

**Where are conversion caches and extracted ZIP files kept?**
Only in the local system temp folder `%TEMP%\InvoicePrintAssistant` (`converted` and `archives`). Nothing is uploaded and original invoice files are never modified. Extracted ZIP folders are removed when the app exits normally; conversion caches can be deleted after closing the app.

**Why is the amount shown as “not recognized”?**
The invoice is a scan or image-only PDF, or uses an unusual layout, so the amount cannot be read from the text layer. Double-click the row and enter the amount; page and total amounts update immediately. Image invoices have no text layer, are marked “Image invoice”, and require manual entry.

**A PDF has multiple pages — what happens?**
Each page is treated as a separate invoice and paired individually. The same applies to multi-page TIFF images, one invoice per frame.

**What if one PDF page already contains two invoices?**
Such a PDF is not recommended; use the original single-invoice PDFs instead. The app marks a page as “needs review” when it detects more than one invoice number on the page.

**Does the app modify the original invoice files?**
No. It only reads original invoice files (PDF, images, OFD, XML, ZIP); merged output is saved as a new file, and printing uses temporary files. Image/OFD/XML conversion caches and extracted ZIP files are written only to `%TEMP%\InvoicePrintAssistant` on this PC; original files are never changed or uploaded.

## Sample files

Run the following commands in a clean working directory to generate all fictional samples in `示例发票（虚构）/`:

```bat
python tools\make_samples.py
python tools\make_ofd_samples.py
python tools\make_xml_samples.py
```

`make_samples.py` produces six PDFs, two images rendered from those PDFs (no text layer, no OCR) and one ZIP containing two PDFs with unique numbers, one of them inside a nested ZIP. `make_ofd_samples.py` produces one OFD and `make_xml_samples.py` produces one XML. Invoice `06` has the same number as `01`, which can be used to test duplicate detection. All samples are fictional, are not real invoices, and must not be used for reimbursement or accounting.
