# Invoice Merge & Print

A Windows desktop utility that merges **two PDF invoices onto one sheet** (top/bottom, left/right, or one per page), recognizes and totals invoice amounts, checks for duplicates, and prints directly to a selected printer. Supports A4/A5/B5/Letter/Legal and nine interface languages: Simplified Chinese, Traditional Chinese, English, Japanese, Korean, Russian, Spanish, French and German.

All PDFs are processed locally. Nothing is uploaded and original files are never modified.

![Main window](docs/screenshot_en.png)

## Source and licensing

The application is licensed under [GNU AGPL v3 only](LICENSE). The full release archive `InvoiceMergePrint-1.0.4-source.zip` includes PyMuPDF and MuPDF source. Microsoft Store listing descriptions are available in nine languages: Simplified Chinese, Traditional Chinese, English, Japanese, Korean, Russian, Spanish, French and German. It is available separately from the installer. See [build instructions](BUILD.md) and [third-party notices](THIRD_PARTY.md). About → Open source displays the licenses offline.

## Quick start

1. Run **`发票合并打印助手.exe`** (the UI supports nine languages).
2. Click **“+ Add PDFs”** to select one or more PDFs, or **“Add folder”** to import a folder.
3. The app reads the invoice number, date, and total amount, then shows:
   - total amount of all recognized invoices
   - amount per sheet
   - number of sheets required
4. Double-click a row to correct the invoice number, date, or amount.
5. Click **“Export PDF”** to save the merged file, or **“Print”** to choose a printer, copies, and pages.

You can also drag PDF files onto the exe.

## Features

| Feature | Description |
|---|---|
| Two per page | Invoices are paired in list order; #1/#2 on the first page (top/bottom), #3/#4 on the second, etc. |
| Sorting | Sort by file name, invoice date, amount, or invoice number, ascending or descending; manual order remains available. |
| Orientation / layout | A4/A5/B5/Letter/Legal, portrait or landscape; two invoices top/bottom, left/right, or one per page. |
| Update check | Store builds update automatically; standalone builds can use an optional HTTPS update feed and are notified at startup or from About. |
| Keep aspect ratio | Each invoice is scaled and centered without stretching or cropping. |
| Amount recognition | Reads the total from the “价税合计（小写）” field; supports old VAT e-invoices and fully digital invoices. |
| Page summary | Shows the invoices on each sheet, their amounts, the page total, and the cumulative total. |
| Direct printing | Select a printer, 1–99 copies, and all/current/custom pages (e.g. `1-3,5`). |
| Duplicate detection | Matches by invoice number first, then by page fingerprint; skip or keep duplicates. |
| Row actions | Select multiple rows (Ctrl/Shift) and click “Remove”, or click “Delete” in the Action column. |
| Manual entry | Edit invoice number/date/amount; image-only invoices can be entered manually. |
| Preview zoom | Zoom from fit-to-window up to 400% with +/− or Ctrl+wheel; drag/scroll to inspect. |
| Multilingual | Simplified Chinese and English; follows the Windows display language or can be switched in the header. |
| Offline & private | No network access; original PDFs are read-only. |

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

## Requirements

- Windows 10/11 (64-bit)
- No Python required when using the packaged exe.

## Privacy

The app does not connect to the internet, does not collect telemetry, and does not modify source PDFs. See [PRIVACY.md](PRIVACY.md).

## Sample files

Run `python tools/make_samples.py` to generate six fictional demo invoices in `示例发票（虚构）/`. Invoice `06` has the same number as `01`, which can be used to test duplicate detection. They are not real invoices and must not be used for reimbursement or accounting.
