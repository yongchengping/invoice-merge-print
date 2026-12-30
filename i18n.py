# -*- coding: utf-8 -*-
"""九语言界面支持：简中、繁中、英文、日文、韩文、俄文、西文、法文、德文。

静态界面文字由 translate_widgets() 和非中文词典统一替换；
动态文字（状态栏、对话框消息、金额栏等）在代码中通过 t()/td() 获取。
"""

import ctypes
import locale
import re
import sys

from translations_data import DYNAMIC_TRANSLATIONS, HELP_TEXTS, TRANSLATIONS

LANG = "zh"
LANGUAGE_AUTO = "auto"
LANGUAGE_ZH = "zh"
LANGUAGE_ZH_TW = "zh-TW"
LANGUAGE_EN = "en"
LANGUAGE_JA = "ja"
LANGUAGE_KO = "ko"
LANGUAGE_RU = "ru"
LANGUAGE_ES = "es"
LANGUAGE_FR = "fr"
LANGUAGE_DE = "de"
# (配置代码, 菜单中显示的母语名称)
LANGUAGES = (
    (LANGUAGE_ZH, "简体中文"),
    (LANGUAGE_ZH_TW, "繁體中文"),
    (LANGUAGE_EN, "English"),
    (LANGUAGE_JA, "日本語"),
    (LANGUAGE_KO, "한국어"),
    (LANGUAGE_RU, "Русский"),
    (LANGUAGE_ES, "Español"),
    (LANGUAGE_FR, "Français"),
    (LANGUAGE_DE, "Deutsch"),
)
SUPPORTED_LANGUAGES = tuple(code for code, _ in LANGUAGES)
SUPPORTED_CODES = (LANGUAGE_AUTO,) + SUPPORTED_LANGUAGES

EN = {
    "不能覆盖原始发票，请另选文件名。": "Choose another file name to keep the source invoice intact.",
    "添加发票": "Add invoices",
    "间距": "Gap",
    "金额页脚": "Page totals",
    "双击编辑 · Ctrl / Shift 多选": "Double-click to edit · Ctrl / Shift to select",
    "添加 PDF 发票开始合并": "Add PDF invoices to get started",
    "支持多选文件或导入整个文件夹": "Select multiple files or add a whole folder",
    "选择 PDF 文件": "Choose PDFs",
    "打印预览": "Preview",
    "按当前版式和清单顺序汇总每页金额。": "Totals follow the selected layout and invoice order.",
    "发票 %d": "Invoice %d",
    "等待添加发票": "Waiting for invoices",
    "导入后自动汇总金额并检查重复": "Totals and duplicates appear after import",
    "Ctrl + O 添加发票    ·    Ctrl + E 导出    ·    Ctrl + P 打印":
        "Ctrl + O Add invoices    ·    Ctrl + E Export    ·    Ctrl + P Print",
    # 应用与页眉
    "发票合并打印助手": "Invoice Merge & Print",
    "发票合并打印助手_error.log": "invoice_print_error.log",
    "两张发票 · 一张 A4 · 自动汇总 · 重复检查":
        "Two invoices per A4 · auto totals · duplicate check",
    "两张发票 · 一张纸 · 自动汇总 · 重复检查":
        "Two invoices per sheet · auto totals · duplicate check",
    "● 离线运行": "● Offline",
    "发票文件只在本机处理": "Files stay on this PC",
    "语言": "Language",
    "自动（跟随系统）": "Auto (system)",
    "关于": "About",
    "版本：%s": "Version: %s",
    "关闭": "Close",
    "隐私说明": "Privacy",
    "用户协议": "Terms of use",
    "开源许可": "Open source",
    "检查更新": "Check for updates",
    "已打开 Microsoft Store 的更新页面。":
        "The Microsoft Store updates page has been opened.",
    "无法打开 Microsoft Store，请手动检查更新。":
        "Could not open the Microsoft Store. Please check for updates manually.",
    "未配置更新源。独立版请从发布页下载最新版本；Microsoft Store 版本会由商店自动更新。":
        "No update feed configured. Download standalone updates from the release page; Store builds update automatically.",
    "正在检查更新…": "Checking for updates…",
    "检查更新失败": "Update check failed",
    "当前已是最新版本（v%s）。": "You are up to date (v%s).",
    "发现新版本": "Update available",
    "当前版本：v%s\n最新版本：v%s\n\n%s\n\n是否打开下载页面？":
        "Current: v%s\nLatest: v%s\n\n%s\n\nOpen the download page?",
    "（无更新说明）": "(No release notes)",
    "无法打开下载页面": "Cannot open download page",
    "两张发票合并到一张 A4（上下排列），自动汇总金额并检查重复发票。":
        "Merges two invoices onto one A4 page (top/bottom), totals amounts, and checks duplicates.",
    "两张发票合并到一张纸（上下/左右排列），自动汇总金额并检查重复发票。":
        "Merges two invoices onto one sheet (top/bottom or left/right), totals amounts, and checks duplicates.",
    "所有 PDF 均在本机处理，不联网、不上传；原始发票不会被修改。":
        "All PDFs are processed locally; nothing is uploaded and originals are never modified.",
    "Microsoft Store 版本会通过商店自动更新；独立 exe 版本请重新下载最新安装包。":
        "The Microsoft Store version updates automatically; standalone builds require downloading the latest package.",
    "Microsoft Store 版本由商店自动更新；独立版可通过「检查更新」获取新版本。":
        "Store builds update automatically; standalone builds can use Check for updates.",
    "切换语言": "Change language",
    "切换语言需要重启程序，当前清单不会保存。\n继续切换吗？":
        "Changing the language restarts the app and clears the current list. Continue?",
    "自动重启失败，请手动关闭并重新打开程序。\n%s":
        "Automatic restart failed. Close and reopen the app manually.\n%s",
    "离线运行 · 原始文件不会被修改": "Offline · original files are never modified",
    # 工具栏
    "＋ 添加发票": "+ Add invoices",
    "添加文件夹": "Add folder",
    "移除选中": "Remove selected",
    "批量移除": "Remove selected",
    "操作": "Action",
    "删除": "Delete",
    "可按住 Ctrl / Shift 多选后批量移除；行末「删除」移除单张":
        "Ctrl/Shift-click for batch removal; use Delete at the row end for one.",
    "已移除 %s（可重新添加恢复）": "Removed %s (add it again to restore).",
    "请先选择要移除的发票（可按住 Ctrl / Shift 多选）。":
        "Select invoices to remove (Ctrl/Shift for multiple).",
    "已移除 %d 张发票。": "Removed %d invoice(s).",
    "清空": "Clear",
    "上移": "Move up",
    "下移": "Move down",
    "打印": "Print",
    "导出 PDF": "Export PDF",
    "生成预览": "Generate preview",
    "版式：": "Layout:",
    "方向": "Orientation",
    "版式": "Layout",
    "纸张": "Paper",
    "纵向": "Portrait",
    "横向": "Landscape",
    "上下两张": "Two (top/bottom)",
    "左右两张": "Two (left/right)",
    "每页一张": "One per page",
    "页边距": "Margin",
    "上下间距": "Gap",
    "裁剪虚线": "Cut line",
    "页脚打印本页金额": "Print page total in footer",
    "重复发票：": "Duplicates:",
    "所有发票均在本机处理，不会上传网络":
        "All processing is local; nothing is uploaded.",
    "询问": "Ask",
    "自动跳过": "Skip duplicates",
    "允许添加": "Allow duplicates",
    # 清单
    "发票清单": "Invoice list",
    "按顺序，每 2 张合并为 1 页 A4（上下排列）":
        "In list order, two invoices per A4 page (top/bottom)",
    "按顺序，每 2 张合并为 1 页 A4（上下排列）；Ctrl/Shift 多选":
        "In list order, two invoices per A4 page; Ctrl/Shift to multi-select",
    "按当前排序与版式合并；Ctrl/Shift 多选":
        "Merged in current sort and layout; Ctrl/Shift to multi-select",
    "排序": "Sort",
    "自定义": "Custom order",
    "升序": "Ascending",
    "降序": "Descending",
    "选择排序后自动重排；「自定义」保留手动顺序":
        "Selecting a field reorders automatically; Custom keeps manual order.",
    "已按 %s %s排序": "Sorted by %s (%s).",
    "已切换为自定义顺序，可用上移 / 下移调整。":
        "Using custom order; adjust with Move up / Move down.",
    "共 0 张": "0 invoices",
    "文件名": "File",
    "页码": "Page",
    "发票号码": "Invoice No.",
    "金额": "Amount",
    "重复发票": "Duplicates",
    "开票日期": "Invoice date",
    "金额（元）": "Amount (CNY)",
    "状态": "Status",
    "正常": "OK",
    "重复": "Duplicate",
    "待补金额": "Missing amount",
    "需核对": "Check",
    "图片发票": "Image invoice",
    "金额待补 / 需核对": "Missing amount / check",
    "（缺%d张）": " (%d missing)",
    "（另有%d张未识别）": " (%d unknown)",
    "双击一行可修改识别结果": "Double-click a row to edit",
    "共 %d 张 · %d 页": "%d invoices · %d pages",
    "共 %d 张": "%d invoices",
    # 右侧标签页
    "A4 预览": "A4 Preview",
    "预览": "Preview",
    "分页汇总": "Summary",
    "重复检查": "Duplicates",
    "使用说明": "Help",
    "A4 合并效果": "A4 Layout",
    "合并效果": "Layout",
    "缩放": "Zoom",
    "适应": "Fit",
    "第 0 / 0 页": "Page 0 / 0",
    "第 %d / %d 页": "Page %d / %d",
    "100% 为适应窗口；点「＋ / －」或按住 Ctrl 滚动滚轮放大，放大后可拖动查看细节。":
        "100% fits the window. Use +/- or Ctrl+wheel to zoom; drag to pan.",
    "每张 A4 纸上的发票金额": "Invoice amounts on each A4 page",
    "每张纸上的发票金额": "Invoice amounts per sheet",
    "按清单顺序配对；上下两张的金额分别显示，本页金额为两者合计。":
        "Paired in list order. Both invoice amounts are shown; page total is their sum.",
    "A4 页": "A4 Page",
    "纸张页": "Page",
    "上半张发票（金额）": "Top invoice (amount)",
    "下半张发票（金额）": "Bottom invoice (amount)",
    "左侧发票（金额）": "Left invoice (amount)",
    "右侧发票（金额）": "Right invoice (amount)",
    "发票（金额）": "Invoice (amount)",
    "本页金额": "Page total",
    "累计金额": "Cumulative",
    "第%d页": "Page %d",
    "第1页": "Page 1",
    "第%d/%d页": "Page %d/%d",
    "第%d页 %s": "Page %d  %s",
    "尚未添加发票。": "No invoices added yet.",
    "共 %d 页 A4，合计 %s。": "%d A4 pages, total %s.",
    "共 %d 页，合计 %s。": "%d pages, total %s.",
    " 金额未识别的发票未计入合计，可双击补录。":
        " Invoices with unknown amounts are excluded; double-click to enter.",
    "未发现重复发票": "No duplicate invoices found",
    "判定规则：优先按发票号码，无号码时按页面内容指纹；已跳过的记录也会列在这里。":
        "Rule: invoice number first, then page fingerprint. Skipped records are listed here.",
    "处理": "Action",
    "来源 → 重复于": "Source → Duplicate of",
    "已保留": "Kept",
    "已跳过": "Skipped",
    "发现 %d 张重复发票（已保留并标红）":
        "%d duplicate invoice(s) found (kept and highlighted)",
    "本次已拦截 %d 张重复发票": "%d duplicate invoice(s) blocked",
    "红色 = 已保留（会计入合计），橙色 = 已跳过（不计入合计）。":
        "Red = kept (included in totals), orange = skipped (excluded).",
    "添加发票时自动检查，发现重复时默认询问。":
        "The app asks how to handle duplicates by default.",
    "重复检查（%d）": "Duplicates (%d)",
    "无号码": "No number",
    "未识别发票号码": "Invoice number not recognized",
    " ｜ 与 %s 重复（%s）": " | Duplicate of %s (%s)",
    " ｜ 提示：%s": " | Note: %s",
    "疑似包含多张发票": "Multiple invoices detected on one page",
    "图片发票，金额需手动补录": "Image-only invoice; enter the amount manually",
    "发票号码相同": "Same invoice number",
    "页面内容相同": "Same page content",
    # 底部汇总
    "发票张数": "Invoices",
    "0 张": "0",
    "%d 张": "%d",
    "合计金额（已识别）": "Total (recognized)",
    "需要 A4 纸": "A4 sheets",
    "纸张张数": "Sheets",
    "每页金额：—": "Page totals: —",
    "每页金额：": "Page totals: ",
    "所有发票金额均已识别": "All amounts recognized",
    "有 %d 张发票金额未识别，未计入合计":
        "%d invoice(s) have unknown amounts and are excluded",
    " · 拦截 %d": " · blocked %d",
    "0 张 · 拦截 %d": "0 · blocked %d",
    "%d 张 · 拦截 %d": "%d · blocked %d",
    # 状态提示
    "就绪：点击「＋ 添加发票」开始，支持一次选择多个 PDF。":
        "Ready: click \"+ Add invoices\" to start; PDF, images, OFD, XML and ZIP are supported.",
    "已取消本次添加。": "Adding cancelled.",
    "清单已清空。": "List cleared.",
    "已调整顺序，分页金额和预览已更新。":
        "Order updated; page totals and preview refreshed.",
    "预览即最终打印版式；黄色虚线为裁剪线，页脚金额可开关。":
        "Preview matches the final layout; the dashed line is for cutting.",
    "正在刷新 A4 预览…": "Refreshing A4 preview…",
    "正在刷新预览…": "Refreshing preview…",
    "正在生成 A4 预览…": "Generating A4 preview…",
    "正在生成预览…": "Generating preview…",
    "已生成 A4 预览：共 %d 页。": "A4 preview generated: %d page(s).",
    "已生成预览：共 %d 页。": "Preview generated: %d page(s).",
    "请先添加发票，再生成预览。": "Add invoices before generating a preview.",
    "预览生成失败：%s": "Preview failed: %s",
    "预览渲染失败：%s": "Preview rendering failed: %s",
    # 对话框
    "发现重复发票": "Duplicate invoices found",
    "发现 %d 张重复发票": "%d duplicate invoice(s) found",
    "重复项默认跳过，不会计入合计，也不会打印。":
        "Duplicates are skipped by default and will not be totaled or printed.",
    "来源文件": "Source file",
    "与哪张重复": "Duplicate of",
    "判定依据": "Reason",
    "跳过这 %d 张重复发票（推荐）":
        "Skip these %d duplicate invoice(s) (recommended)",
    "仍然添加，并在清单中标记为重复":
        "Add anyway and mark them as duplicates",
    "取消本次添加": "Cancel adding",
    "确 定": "OK",
    "编辑发票信息": "Edit Invoice",
    "日期格式：YYYY-MM-DD；金额可填 1234.56。留空表示未识别。":
        "Date: YYYY-MM-DD; amount e.g. 1234.56. Leave blank if unknown.",
    "这是图片型发票，无法自动识别文字，请手动填写金额。":
        "This is an image-only invoice. Enter the amount manually.",
    "重新识别": "Re-read",
    "取 消": "Cancel",
    "保 存": "Save",
    "重新识别失败": "Re-read failed",
    "找不到对应页面": "Page not found",
    "已重新识别，请核对后保存。": "Re-read completed; verify and save.",
    "金额格式错误": "Invalid amount",
    "确认负数金额": "Confirm negative amount",
    "金额为负数（红字发票），确认保存吗？":
        "The amount is negative (credit note). Save anyway?",
    "选择发票 PDF（可多选）": "Select invoice PDFs (multiple allowed)",
    "PDF 文件": "PDF files",
    "所有文件": "All files",
    "选择包含发票 PDF 的文件夹": "Select a folder containing invoice PDFs",
    "导出合并后的 PDF": "Export merged PDF",
    "无法读取文件夹": "Cannot read folder",
    "没有找到 PDF": "No PDFs found",
    "该文件夹中没有 PDF 文件。": "This folder does not contain PDF files.",
    "PDF 密码错误": "PDF password error",
    "加密的 PDF": "Encrypted PDF",
    "PDF 已加密，需要密码": "PDF is encrypted and requires a password",
    "PDF 密码不正确": "Incorrect PDF password",
    "PDF 中没有页面": "The PDF has no pages",
    "没有可合并的发票": "No invoices to merge",
    "页边距/间距设置过大，无法容纳两张发票":
        "Margins/gap are too large to fit two invoices on one page",
    "文件不存在：%s": "File not found: %s",
    "无法打开 PDF：%s": "Cannot open PDF: %s",
    "无法打开加密发票：%s": "Cannot open encrypted invoice: %s",
    "密码不正确，请重试。": "Incorrect password, please try again.",
    "已加密。": "is encrypted.",
    "《%s》%s\n请输入打开密码：": "\"%s\" %s\nEnter the open password:",
    "没有读取到任何发票。": "No invoices were loaded.",
    "没有添加发票": "No invoices added",
    "部分文件未能添加": "Some files could not be added",
    "全部为重复发票": "All invoices are duplicates",
    "移除发票": "Remove invoices",
    "清空清单": "Clear list",
    "程序出现异常": "Unexpected error",
    "发生未预期的错误，已记录日志：\n%s\n\n%s":
        "An unexpected error occurred. Log file:\n%s\n\n%s",
    "版式设置无效": "Invalid layout settings",
    "自动重启失败，请手动关闭并重新打开程序。\n%s":
        "Automatic restart failed. Close and reopen the app manually.\n%s",
    # 打印设置
    "打印设置": "Print Settings",
    "共 %d 页 A4；打印时按打印机可打印区域等比缩放。":
        "%d A4 pages; pages are scaled to fit the printer's printable area.",
    "共 %d 页 %s；打印时按打印机可打印区域等比缩放。":
        "%d %s pages; pages are scaled to fit the printer's printable area.",
    "打印机": "Printer",
    "刷新": "Refresh",
    "未检测到打印机": "No printer detected",
    "份数": "Copies",
    "份（逐份打印）": "copy(s), collated",
    "打印页数": "Pages",
    "全部页（1-%d）": "All pages (1-%d)",
    "当前页（第 %d 页）": "Current page (%d)",
    "指定页": "Custom",
    "例如：1-3,5": "e.g. 1-3,5",
    "纸张：A4 纵向；如需改变纸张或方向，请在打印机属性中设置。":
        "Paper: A4 portrait. Change paper/orientation in printer properties.",
    "纸张：A4；打印方向跟随主界面的「方向」设置（纵向/横向）。":
        "Paper: A4; print orientation follows the main Orientation setting (portrait/landscape).",
    "纸张：%s；打印方向跟随主界面的「方向」设置（纵向/横向）。":
        "Paper: %s; print orientation follows the main Orientation setting (portrait/landscape).",
    "打 印": "Print",
    "没有打印机": "No printer",
    "未检测到可用打印机。": "No available printer found.",
    "请选择打印机": "Select a printer",
    "请选择一台打印机。": "Please select a printer.",
    "份数不正确": "Invalid copies",
    "份数请填写 1～99 之间的整数。": "Enter a number of copies from 1 to 99.",
    "打印页数不正确": "Invalid page range",
    "请输入要打印的页码，例如：1-3,5": "Enter pages to print, e.g. 1-3,5",
    "页码范围起始值不能大于结束值：%s":
        "Range start is greater than range end: %s",
    "页码超出范围（共 %d 页）：%s":
        "Page out of range (total %d pages): %s",
    "页码格式不正确：%s": "Invalid page format: %s",
    # 消息框标题
    "没有发票": "No invoices",
    "请先添加发票 PDF。": "Please add invoice PDFs first.",
    "清单中有重复发票": "Duplicate invoices in list",
    "有金额未识别": "Unknown amounts",
    "导出失败": "Export failed",
    "导出成功": "Export complete",
    "打印失败": "Print failed",
    "直接打印失败": "Direct printing failed",
    "无法打开文件": "Cannot open file",
    "版式设置无效": "Invalid layout settings",
    "部分文件未能添加": "Some files could not be added",
    "全部为重复发票": "All invoices are duplicates",
    "移除发票": "Remove invoices",
    "清空清单": "Clear list",
    "程序出现异常": "Unexpected error",
    "请手动打印": "Print manually",
    "已发送到打印机：(.+)": "Sent to printer: \\1",
    "打印机：%s\n打印页：%s（共 %d 页）\n份数：%d\n发票：%d 张，合计 %s":
        "Printer: %s\nPages: %s (%d page(s))\nCopies: %d\nInvoices: %d, total %s",
    "已发送打印": "Print job sent",
    # 帮助页
    "【使用步骤】": "[Getting started]",
    "【金额识别】": "[Amount recognition]",
    "【重复发票】": "[Duplicates]",
    "【打印设置建议】": "[Print settings]",
    "【数据安全】": "[Data & privacy]",
    # 多格式 / 图片发票导入（v1.1.0 新增）
    "添加发票开始合并": "Add invoices to get started",
    "支持 PDF、图片、OFD、XML、ZIP，可多选或导入整个文件夹":
        "PDF, images, OFD, XML and ZIP; multi-select or add a folder",
    "选择发票文件": "Choose invoice files",
    "选择发票文件（可多选）": "Select invoice files (multiple allowed)",
    "发票文件": "Invoice files",
    "图片发票文件": "Image invoices",
    "OFD 电子发票": "OFD e-invoices",
    "XML 发票": "XML invoices",
    "ZIP 压缩包": "ZIP archives",
    "选择包含发票文件的文件夹": "Select a folder containing invoices",
    "没有找到发票文件": "No invoice files found",
    "该文件夹中没有支持的发票文件（PDF、图片、OFD、XML、ZIP）。":
        "This folder contains no supported invoice files (PDF, images, OFD, XML, ZIP).",
    "请先添加发票。": "Please add invoices first.",
    " ｜ 格式：%s": " | Format: %s",
    "图片": "Image",
    "OFD 已转换为打印页，请核对版式。":
        "Converted from OFD; check the layout before printing.",
    "XML 发票已按结构化数据生成打印页，请核对。":
        "XML invoice: a print page was generated from its structured data. Please verify.",
    "所有发票文件（PDF、图片、OFD、XML、ZIP）均在本机处理，不联网、不上传；原始发票不会被修改。":
        "All invoice files (PDF, images, OFD, XML, ZIP) are processed locally; nothing is uploaded and originals are never modified.",
    "确定从清单中移除选中的 %d 张发票吗？\n（只影响当前清单，不会删除原始文件）":
        "Remove the selected %d invoice(s) from the list? Original files will not be deleted.",
    "确定清空当前清单吗？\n（只影响当前清单，不会删除原始文件）":
        "Clear the current list? Original files will not be deleted.",
    "无法打开图片：%s（%s）": "Cannot open image: %s (%s)",
    "图片中没有可用内容：%s": "The image has no usable content: %s",
    "OFD 解析模块不可用：%s": "OFD parser unavailable: %s",
    "无法读取 OFD 发票：%s（%s）": "Cannot read OFD invoice: %s (%s)",
    "OFD 中没有页面：%s": "The OFD file has no pages: %s",
    "XML 解析模块不可用：%s": "XML parser unavailable: %s",
    "无法读取 XML 发票：%s（%s）": "Cannot read XML invoice: %s (%s)",
    "XML 发票未能生成打印页：%s": "Could not render the XML invoice: %s",
    "压缩包为空或不包含支持的发票文件：%s":
        "Archive is empty or has no supported invoice files: %s",
    "压缩包内容过大，已跳过：%s": "Archive is too large and was skipped: %s",
    "压缩包已加密，无法读取：%s": "Archive is encrypted and cannot be read: %s",
    "无法读取压缩包：%s（%s）": "Cannot read archive: %s (%s)",
    "压缩包内文件过多，已跳过：%s":
        "Archive contains too many files and was skipped: %s",
    "不支持的文件类型：%s（支持 PDF、图片、OFD、XML、ZIP）":
        "Unsupported file type: %s (supports PDF, images, OFD, XML, ZIP)",
    "发票源文件不存在，请重新添加：%s":
        "Source invoice file is missing; add it again: %s",
    "转换结果不是有效的 PDF：%s": "Conversion did not produce a valid PDF: %s",
    "压缩包嵌套过深，已跳过：%s": "Archive nesting is too deep and was skipped: %s",
    "压缩包中没有可读取的发票：%s%s": "No readable invoices in the archive: %s%s",
    "该 XML 不是可识别的发票文件": "This XML file is not a recognizable invoice",
}

DYNAMIC_PATTERNS = [
    (re.compile(r"已添加 (\d+) 张发票"), r"Added \1 invoice(s)"),
    (re.compile(r"跳过 (\d+) 张重复"), r"skipped \1 duplicate(s)"),
    (re.compile(r"最后一张将单独占半页"), "last invoice uses a half page"),
    (re.compile(r"已移除 (\d+) 张发票。"), r"Removed \1 invoice(s)."),
    (re.compile(r"已移除 (.+)（可重新添加恢复）"), r"Removed \1 (add the PDF again to restore)."),
    (re.compile(r"已更新 (.+?) 第 (\d+) 页的信息。"), r"Updated \1 (page \2)."),
    (re.compile(r"请先选择一张发票再上移 / 下移。"), "Select one invoice to move."),
    (re.compile(r"重复发票处理方式已改为：(.+)"), r"Duplicate handling: \1"),
    (re.compile(r"已生成 A4 预览：共 (\d+) 页。"), r"A4 preview generated: \1 page(s)."),
    (re.compile(r"已生成预览：共 (\d+) 页。"), r"Preview generated: \1 page(s)."),
    (re.compile(r"正在打印：第 (\d+) / (\d+) 张（第 (\d+) 份）…"),
     r"Printing \1 / \2 (copy \3)…"),
    (re.compile(r"已发送到打印机：(.+)"), r"Sent to printer: \1"),
    (re.compile(r"已导出：(.+)"), r"Exported: \1"),
    (re.compile(r"打印失败：(.+)"), r"Print failed: \1"),
    (re.compile(r"预览生成失败：(.+)"), r"Preview failed: \1"),
    (re.compile(r"预览渲染失败：(.+)"), r"Preview rendering failed: \1"),
    (re.compile(r"有 (\d+) 张发票金额未识别，未计入合计"), r"\1 invoice(s) excluded (unknown amount)"),
    (re.compile(r"共 (\d+) 张 · (\d+) 页"), r"\1 invoices · \2 pages"),
    (re.compile(r"(\d+) 张 · 拦截 (\d+)"), r"\1 · blocked \2"),
    (re.compile(r"0 张 · 拦截 (\d+)"), r"0 · blocked \1"),
    (re.compile(r"第(\d+)页"), r"Page \1"),
    (re.compile(r"第 (\d+) / (\d+) 页"), r"Page \1 / \2"),
    (re.compile(r"正在生成 A4 预览…"), "Generating A4 preview…"),
    (re.compile(r"正在生成打印文件…"), "Preparing print file…"),
    (re.compile(r"正在准备打印…"), "Preparing printer…"),
    (re.compile(r"已发送打印"), "Print job sent"),
    (re.compile(r"已发送到系统打印：(.+)"), r"Sent to system printer: \1"),
    (re.compile(r"打印文件：(.+)（请手动 Ctrl\+P）"), r"Print file: \1 (press Ctrl+P)"),
    (re.compile(r"文件不存在：(.+)"), r"File not found: \1"),
    (re.compile(r"无法打开 PDF：(.+)"), r"Cannot open PDF: \1"),
    (re.compile(r"无法打开加密发票：(.+)"), r"Cannot open encrypted invoice: \1"),
    (re.compile(r"重复检查（(\d+)）"), r"Duplicate Check (\1)"),
    (re.compile(r"发现 (\d+) 张重复发票（已保留并标红）"),
     r"\1 duplicate invoice(s) found (kept and highlighted)"),
    (re.compile(r"本次已拦截 (\d+) 张重复发票"), r"\1 duplicate invoice(s) blocked"),
    (re.compile(r"发现 (\d+) 张重复发票，均已跳过。\s*可在「重复检查」页查看明细。"),
     r"\1 duplicate invoice(s) found and skipped. See Duplicate Check for details."),
    (re.compile(r"当前清单中有 (\d+) 张重复发票（已标红）。\s*仍要继续生成吗？"),
     r"\1 duplicate invoice(s) are highlighted. Continue?"),
    (re.compile(r"有 (\d+) 张发票未识别到金额，这部分不会计入合计和页脚金额。.*?仍要继续吗？", re.S),
     r"\1 invoice(s) have no recognized amount and will be excluded from totals and footers. Continue?"),
    (re.compile(r"确定从清单中移除选中的 (\d+) 张发票吗？.*", re.S),
     r"Remove the selected \1 invoice(s) from the list? Original PDFs will not be deleted."),
    (re.compile(r"确定清空当前清单吗？.*", re.S),
     "Clear the current list? Original PDFs will not be deleted."),
    (re.compile(r"已生成 (\d+) 页 A4 PDF：\n(.*?)\n\n发票 (\d+) 张，合计 (.*)", re.S),
     r"\1 A4 page(s) exported:\n\2\n\n\3 invoice(s), total \4"),
    (re.compile(r"已生成 (\d+) 页 PDF：\n(.*?)\n\n发票 (\d+) 张，合计 (.*)", re.S),
     r"\1 page(s) exported:\n\2\n\n\3 invoice(s), total \4"),
    (re.compile(r"已生成 (\d+) 页打印文件并调用系统打印：\n(.*?)\n\n打印设置请选择：.*", re.S),
     r"\1 page(s) prepared and sent to the system printer:\n\2"),
    (re.compile(r"已生成打印文件并打开：\n(.*?)\n\n请在 PDF 阅读器中按 Ctrl\+P 打印。.*", re.S),
     r"Generated and opened:\n\1\n\nPress Ctrl+P in the PDF viewer to print."),
    (re.compile(r"调用打印机失败：\n(.*?)\n\n是否改为生成临时 PDF.*", re.S),
     r"Printer error:\n\1\n\nGenerate a temporary PDF and open it for manual printing?"),
    (re.compile(r"已发送打印"), "Print job sent"),
]

HELP_EN = """[Getting started]
1. Click "+ Add invoices" to select one or more invoice files: PDF, images (JPG/JPEG/PNG/BMP/TIFF/WebP/GIF), OFD or XML. A ZIP archive can be imported in one go; "Add folder" reads every supported file in a folder.
2. Invoices are paired in list order: #1 and #2 go on the top and bottom halves of the first page, #3 and #4 on the second page, and so on.
   Use "Sort" to order by file name, invoice date, amount, or invoice number; use "Up" / "Down" for custom order.
   Use "Orientation" and "Layout" in the toolbar to switch portrait/landscape and two-up/one-up.
   Totals and page amounts update automatically.
3. Duplicates are checked automatically: invoice number first, then page fingerprint.
4. Double-click a row to edit the invoice number, date, or amount.
5. In the preview, use +/- or Ctrl+wheel to zoom (100% fits the window, up to 400%). Drag or scroll to inspect details; click "Fit" to reset.
6. Click "Export PDF" to save the merged PDF, or "Print" to open print settings.

[Supported formats]
· PDF and OFD: each page is treated as one invoice; invoice number, date and total are read from the page text. OFD pages are rendered to PDF for preview/printing, so check the layout.
· Images: JPG/JPEG/PNG/BMP/TIFF/WebP/GIF. Multi-page TIFF is split by frame. Images have no text layer and are marked "Image invoice"; double-click to enter the invoice number, date and amount manually.
· XML: structured e-invoice data is read and rendered into a clean printable page (one XML file = one invoice). Check the generated page before printing.
· ZIP: extracted safely; every supported invoice inside is imported. Names are shown as "archive.zip / member".
· Original invoice files are never modified. Converted pages and extracted members are kept only in the system temp folder.

[Amount recognition]
· The app reads the total amount from "价税合计（小写）" and supports both old VAT e-invoices and fully digital invoices.
· Image-only/scanned invoices have no text layer; they are marked "Image invoice". Double-click to enter the amount manually.
· Invoices with an unknown amount are excluded from totals; the page total and footer indicate how many are missing.

[Duplicates]
· By default a dialog asks whether to skip duplicates; skipped invoices are recorded in "Duplicates", never totaled, and never printed.
· Kept duplicates are highlighted in red and included in totals.
· Use the "Duplicates" dropdown to skip automatically or allow duplicates.

[Print settings]
· Paper: choose A4/A5/B5/Letter/Legal; use Orientation/Layout in the main window for portrait/landscape and two-up/one-up.
· Enable "Page totals" to print the page number, page amount, and grand total at the bottom.
· Enable "Cut line" to draw a light dashed line between the two invoices.

[Data & privacy]
· All invoice files are processed locally; nothing is uploaded. Original invoice files are never modified.
"""

HELP_ZH = """【使用步骤】
1. 点击「＋ 添加发票」，可一次选择多个发票文件：PDF、图片（JPG/JPEG/PNG/BMP/TIFF/WebP/GIF）、OFD 或 XML；
   也可以选择 ZIP 压缩包整包导入，或点「添加文件夹」导入文件夹内所有支持的发票文件。
2. 发票按清单顺序配对：第 1、2 张放在第 1 页的上下两半，第 3、4 张放第 2 页，以此类推。
   可用「排序」按文件名、开票日期、金额、发票号码重排；「上移 / 下移」用于自定义顺序。
   工具栏还可设置「方向」（纵向/横向）和「版式」（上下两张/左右两张/每页一张），总额和每页金额会自动更新。
3. 添加发票时自动检查重复：优先按发票号码，无号码时按页面内容指纹。
4. 双击清单中的一行，可以手动补录或修改发票号码、日期、金额。
5. 右侧打印预览可点「－ / ＋」或按住 Ctrl 滚动滚轮放大（100% 为适窗，最高 400%），
   放大后拖动画面或使用滚动条查看细节，点「适应」恢复完整页面。
6. 点击「导出 PDF」保存合并文件，或点击「打印」打开打印设置。

【支持的发票格式】
· PDF / OFD：每一页作为一张发票；自动从页面文字识别发票号码、开票日期和价税合计。
  OFD 会先渲染为打印页再预览/合并，请核对版式。
· 图片：JPG / JPEG / PNG / BMP / TIFF / WebP / GIF；多页 TIFF 按页拆成多张发票。
  图片没有文字层，会标记“图片发票”，请双击手动录入发票号码、日期和金额。
· XML：读取结构化电子发票数据，生成整洁的打印页（一个 XML 文件 = 一张发票），请核对后打印。
· ZIP：安全解压后批量导入其中所有支持的发票，文件名显示为“压缩包.zip / 成员名”。
· 原始发票文件只读不改；转换缓存和解压文件只保存在系统临时目录。

【金额识别】
· 自动识别“价税合计（小写）”金额，兼容旧版增值税电子发票和数电票。
· 图片型发票（扫描件/截图）无法识别文字，会标记“图片发票”，请双击手动录入金额。
· 金额未识别的发票不会计入合计；分页金额和页脚会注明“缺 N 张”。

【重复发票】
· 默认弹窗询问：可跳过，也可仍然添加；保留下来的重复项会标红。
· 被跳过的重复项会记录在「重复检查」页，不会计入合计、不会打印。
· 可在清单下方“重复发票”下拉框中改为自动跳过或允许添加。

【打印设置建议】
· 纸张：可在 A4/A5/B5/Letter/Legal 中选择；可在主界面设置纵向/横向、上下两张/左右两张/每页一张，单面打印。
· 勾选「金额页脚」后，每页底部会打印页码、本页金额和全部合计。
· 勾选「裁剪虚线」后，两张发票之间有一条浅灰虚线，沿虚线裁开即可。

【数据安全】
· 所有发票文件只在本机处理，不会上传网络；原始发票文件不会被修改。"""


# 类型内部值始终为简体中文；翻译仅在显示层使用，不改变识别、排序和手动编辑所用的键。
_EXPENSE_MESSAGES = {
    # 简体中文: 繁体中文、英语、日语、韩语、俄语、西班牙语、法语、德语
    '发票类型': ('發票類型', 'Category', '費目', '경비 유형', 'Категория', 'Categoría', 'Catégorie', 'Kategorie'),
    '未分类': ('未分類', 'Unclassified', '未分類', '미분류', 'Без категории', 'Sin clasificar', 'Non classé', 'Unsortiert'),
    '住宿': ('住宿', 'Lodging', '宿泊', '숙박', 'Проживание', 'Alojamiento', 'Hébergement', 'Unterkunft'),
    '打车': ('計程車', 'Taxi', 'タクシー', '택시', 'Такси', 'Taxi', 'Taxi', 'Taxi'),
    '加油': ('加油', 'Fuel', '給油', '주유', 'Топливо', 'Combustible', 'Carburant', 'Kraftstoff'),
    '充电': ('充電', 'EV charging', '充電', '충전', 'Зарядка', 'Recarga', 'Recharge', 'Ladestrom'),
    '火车票': ('火車票', 'Rail', '鉄道', '기차표', 'Поезд', 'Tren', 'Train', 'Bahn'),
    '机票': ('機票', 'Airfare', '航空券', '항공권', 'Авиабилет', 'Vuelo', 'Avion', 'Flug'),
    '停车': ('停車', 'Parking', '駐車場', '주차', 'Парковка', 'Aparcamiento', 'Parking', 'Parken'),
    '路桥费': ('通行費', 'Tolls', '通行料', '통행료', 'Платная дорога', 'Peajes', 'Péages', 'Maut'),
    '餐饮': ('餐飲', 'Meals', '飲食', '식비', 'Питание', 'Comidas', 'Repas', 'Verpflegung'),
    '办公': ('辦公', 'Office', '事務用品', '사무용품', 'Канцтовары', 'Oficina', 'Bureau', 'Bürobedarf'),
    '快递': ('快遞', 'Courier', '宅配便', '택배', 'Доставка', 'Mensajería', 'Livraison', 'Versand'),
    '通讯': ('通訊', 'Telecom', '通信費', '통신비', 'Связь', 'Telefonía', 'Télécoms', 'Telefonie'),
    '市内交通': ('市內交通', 'Local transit', '市内交通費', '대중교통', 'Транспорт', 'Transporte', 'Transports', 'Nahverkehr'),
    '多类别': ('多類別', 'Mixed', '複数の費目', '복합', 'Смешанные', 'Mixta', 'Mixte', 'Gemischt'),
    '其他': ('其他', 'Other', 'その他', '기타', 'Прочее', 'Otros', 'Autre', 'Sonstiges'),
    '黑白打印': ('黑白列印', 'Black & white', '白黒印刷', '흑백 인쇄', 'Чёрно-белая печать', 'Blanco y negro', 'Noir et blanc', 'Schwarzweiß'),
    '快速 (200 dpi)': ('快速 (200 dpi)', 'Fast (200 dpi)', '高速 (200 dpi)', '고속 (200 dpi)', 'Быстро (200 dpi)', 'Rápida (200 dpi)', 'Rapide (200 dpi)', 'Schnell (200 dpi)'),
    '高清 (300 dpi)': ('高畫質 (300 dpi)', 'High quality (300 dpi)', '高画質 (300 dpi)', '고화질 (300 dpi)', 'Чётко (300 dpi)', 'Alta calidad (300 dpi)', 'Haute qualité (300 dpi)', 'Hohe Qualität (300 dpi)'),
    '正在取消…': ('正在取消…', 'Cancelling…', 'キャンセル中…', '취소 중…', 'Отмена…', 'Cancelando…', 'Annulation…', 'Abbruch läuft…'),
    '已取消打印': ('已取消列印', 'Printing cancelled', '印刷をキャンセルしました', '인쇄 취소됨', 'Печать отменена', 'Impresión cancelada', 'Impression annulée', 'Druck abgebrochen'),
}
for _key, _values in _EXPENSE_MESSAGES.items():
    for _code, _value in zip(SUPPORTED_LANGUAGES[1:], _values):
        (EN if _code == LANGUAGE_EN else TRANSLATIONS[_code])[_key] = _value


def normalize_language(language):
    """把配置值或系统区域代码映射到九种界面语言之一。"""
    code = str(language or "").strip().replace("_", "-").lower()
    if code in ("auto", ""):
        return LANGUAGE_AUTO
    if code in ("zh", "zh-cn", "zh-hans", "zh-hans-cn", "zh-sg"):
        return LANGUAGE_ZH
    if code in ("zh-tw", "zh-hk", "zh-mo", "zh-hant", "zh-hant-tw", "zh-hant-hk"):
        return LANGUAGE_ZH_TW
    primary = code.split("-")[0]
    return {"en": LANGUAGE_EN, "ja": LANGUAGE_JA, "ko": LANGUAGE_KO,
            "ru": LANGUAGE_RU, "es": LANGUAGE_ES, "fr": LANGUAGE_FR,
            "de": LANGUAGE_DE}.get(primary, LANGUAGE_AUTO)


def is_supported_language(language):
    return language in SUPPORTED_CODES


def detect_language():
    """跟随 Windows 首选界面语言；其他系统回退到英文。"""
    if sys.platform == "win32":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0xFFFF
            # 中文必须保留完整 LANGID，才能区分简中与繁中。
            if lang_id in (0x0804, 0x1004):
                return LANGUAGE_ZH
            if lang_id in (0x0404, 0x0C04, 0x1404, 0x7C04):
                return LANGUAGE_ZH_TW
            return {0x09: LANGUAGE_EN, 0x11: LANGUAGE_JA, 0x12: LANGUAGE_KO,
                    0x19: LANGUAGE_RU, 0x0A: LANGUAGE_ES, 0x0C: LANGUAGE_FR,
                    0x07: LANGUAGE_DE}.get(lang_id & 0x3FF, LANGUAGE_EN)
        except Exception:
            pass
    try:
        code = (locale.getdefaultlocale()[0] or "").lower()
    except Exception:
        code = ""
    normalized = normalize_language(code)
    if normalized == LANGUAGE_ZH_TW or normalized == LANGUAGE_ZH:
        return normalized
    return normalized if normalized != LANGUAGE_AUTO else LANGUAGE_EN


def set_language(language):
    global LANG
    if language == LANGUAGE_AUTO:
        LANG = detect_language()
        return
    normalized = normalize_language(language)
    if normalized in SUPPORTED_LANGUAGES:
        LANG = normalized
    else:
        LANG = detect_language()


def current_language():
    return LANG


def is_english():
    return LANG == LANGUAGE_EN


def is_chinese():
    return LANG in (LANGUAGE_ZH, LANGUAGE_ZH_TW)


def is_compact_layout():
    """非中文界面使用更紧凑的英文式控件宽度与标签。"""
    return not is_chinese()


def _table():
    if LANG == LANGUAGE_ZH:
        return {}
    if LANG == LANGUAGE_EN:
        return EN
    return TRANSLATIONS.get(LANG, {})


def t(text):
    if LANG == LANGUAGE_ZH:
        return text
    table = _table()
    if text in table:
        return table[text]
    # 罕见技术消息尚未本地化时回退英文，绝不把中文原文混入非中文界面。
    return EN.get(text, text)


def td(text):
    """翻译动态文字：先查完整字符串，再用规则处理含数字/文件名的提示。"""
    if LANG == LANGUAGE_ZH or not text:
        return text
    table = _table()
    exact = table.get(text)
    if exact is not None:
        return exact
    result = text
    english_replacements = [replacement for _, replacement in DYNAMIC_PATTERNS]
    replacements = english_replacements if LANG == LANGUAGE_EN else DYNAMIC_TRANSLATIONS.get(LANG, english_replacements)
    for index, (pattern, _) in enumerate(DYNAMIC_PATTERNS):
        replacement = replacements[index] if index < len(replacements) else english_replacements[index]
        result = pattern.sub(replacement, result)
    if LANG == LANGUAGE_EN:
        result = (
            result.replace("；", "; ")
            .replace("。", ".")
            .replace("，", ", ")
        )
    return result


_PRINT_HELP = {
    'zh': '发票类型按票面文字或文件名推测。双击可更正，按类型排序可集中打印。打印设置中可勾选黑白打印；快速模式为 200 dpi，细字或二维码建议选高清 300 dpi。',
    'zh-TW': '發票類型依票面文字或檔名推測。按兩下可更正，依類型排序可集中列印。列印設定可選黑白列印；快速為 200 dpi，細字或 QR 碼建議選 300 dpi。',
    'en': 'Categories are suggested from invoice text or file names. Double-click to correct, or sort by category. Print in black and white or use the printer default. Choose 200 dpi for speed or 300 dpi for fine print and QR codes.',
    'ja': '費目は明細やファイル名から推定します。ダブルクリックで修正、費目で並べ替えができます。白黒印刷に対応。高速は 200 dpi、細かな文字や QR コードには 300 dpi を選択します。',
    'ko': '내용이나 파일명에서 경비 유형을 추정합니다. 두 번 클릭하여 수정하거나 유형별로 정렬하세요. 흑백 인쇄를 선택할 수 있습니다. 빠른 인쇄는 200 dpi, 작은 글씨와 QR 코드는 300 dpi를 권장합니다.',
    'ru': 'Категория определяется по тексту или имени файла. Двойной щелчок позволяет её исправить. Доступны сортировка по категории и чёрно-белая печать. Для скорости выберите 200 dpi, для мелкого текста и QR-кодов — 300 dpi.',
    'es': 'La categoría se estima por el texto o el nombre del archivo. Haz doble clic para corregirla u ordena por categoría. Puedes imprimir en blanco y negro. Elige 200 dpi para mayor rapidez o 300 dpi para letra pequeña y códigos QR.',
    'fr': 'La catégorie est déduite du texte ou du nom du fichier. Double-cliquez pour la corriger ou triez par catégorie. Impression en noir et blanc possible. Choisissez 200 dpi pour la rapidité ou 300 dpi pour les petits caractères et les QR codes.',
    'de': 'Die Kategorie wird aus Text oder Dateiname abgeleitet. Per Doppelklick korrigieren oder nach Kategorie sortieren. Schwarzweißdruck ist optional. 200 dpi für schnellen Druck, 300 dpi für kleine Schrift und QR-Codes.',
}


def help_text():
    text = HELP_ZH if LANG == LANGUAGE_ZH else HELP_TEXTS.get(LANG, HELP_EN)
    return text + '\n\n' + _PRINT_HELP.get(LANG, _PRINT_HELP['en'])


def translate_widgets(root):
    """把窗口中所有静态 text / Treeview 表头 / Notebook 标签翻译成当前语言。"""
    if LANG == LANGUAGE_ZH:
        return
    table = _table()
    try:
        children = root.winfo_children()
    except Exception:
        return
    for widget in children:
        try:
            if "text" in widget.keys():
                value = widget.cget("text")
                if isinstance(value, str) and value:
                    replacement = table.get(value)
                    if replacement is None and value not in table:
                        replacement = EN.get(value)
                    if replacement is not None:
                        widget.configure(text=replacement)
        except Exception:
            pass
        try:
            if widget.winfo_class() == "Treeview":
                for column in widget["columns"]:
                    title = widget.heading(column, "text")
                    replacement = table.get(title, EN.get(title))
                    if replacement is not None:
                        widget.heading(column, text=replacement)
            elif widget.winfo_class() == "TNotebook":
                for tab in widget.tabs():
                    title = widget.tab(tab, "text")
                    replacement = table.get(title, EN.get(title))
                    if replacement is not None:
                        widget.tab(tab, text=replacement)
        except Exception:
            pass
        translate_widgets(widget)
