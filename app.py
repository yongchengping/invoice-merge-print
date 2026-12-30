# -*- coding: utf-8 -*-
"""
发票合并打印助手 —— 桌面界面

两张发票合并到一张纸（上下/左右排列），自动计算总金额和每页金额，
并在添加发票时检查重复。支持 PDF、图片（JPG/PNG/BMP/TIFF/WebP/GIF）、
OFD、XML 发票以及 ZIP 压缩包批量导入；所有文件均在本机处理。
"""

import ctypes
from concurrent.futures import Future
import datetime
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import traceback
import tkinter as tk
import tkinter.font as tkfont
from decimal import Decimal, InvalidOperation
from tkinter import filedialog, messagebox, simpledialog, ttk

import fitz
from PIL import Image, ImageTk

try:
    import win32con
    import win32gui
    import win32print
    import win32ui
    from PIL import ImageWin

    WIN_PRINT_AVAILABLE = True
except Exception:
    WIN_PRINT_AVAILABLE = False
    win32con = None
    win32gui = None
    win32print = None
    win32ui = None
    ImageWin = None

import invoice_core as core
import i18n
import shortcuts
import updates
from desktop_ui import (
    AMBER, AMBER_SOFT, BG, BLUE, BLUE_DARK, BLUE_SOFT, BORDER, CARD, GREEN, INK,
    MUTED, RED, RED_SOFT, STAGE, SUBTLE, Theme, empty_art,
)


APP_NAME = "发票合并打印助手"
APP_VERSION = "1.1.0"
CONFIG_DIR = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), "InvoicePrintAssistant"
)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_CONFIG = {
    "margin_mm": 6.0,
    "gap_mm": 4.0,
    "cut_line": True,
    "footer": False,
    "dup_policy": "ask",
    "last_dir": "",
    "language": "auto",
    "orientation": "portrait",
    "layout_mode": "two_vertical",
    "paper_size": "A4",
    "desktop_shortcut_created": False,
    "print_grayscale": False,
    "print_fast": True,
}

CONFIG_VERSION = 2

PAPER_TYPES = ("A4", "A5", "B5", "Letter", "Legal")
PAPER_DEVMODE = {
    "A4": 9,      # DMPAPER_A4
    "A5": 11,     # DMPAPER_A5
    "B5": 13,     # DMPAPER_B5
    "Letter": 1,  # DMPAPER_LETTER
    "Legal": 5,   # DMPAPER_LEGAL
}

LAYOUT_TWO_VERTICAL = "two_vertical"
LAYOUT_TWO_HORIZONTAL = "two_horizontal"
LAYOUT_ONE_PER_PAGE = "one_per_page"

LAYOUT_LABELS = {
    LAYOUT_TWO_VERTICAL: "上下两张",
    LAYOUT_TWO_HORIZONTAL: "左右两张",
    LAYOUT_ONE_PER_PAGE: "每页一张",
}
ORIENTATION_LABELS = {
    "portrait": "纵向",
    "landscape": "横向",
}

DUP_POLICY_ASK = "ask"
DUP_POLICY_SKIP = "skip"
DUP_POLICY_ALLOW = "allow"

POLICY_LABELS = {
    DUP_POLICY_ASK: "询问",
    DUP_POLICY_SKIP: "自动跳过",
    DUP_POLICY_ALLOW: "允许添加",
}
POLICY_CODES = {
    DUP_POLICY_ASK: DUP_POLICY_ASK,
    DUP_POLICY_SKIP: DUP_POLICY_SKIP,
    DUP_POLICY_ALLOW: DUP_POLICY_ALLOW,
    "询问": DUP_POLICY_ASK,
    "自动跳过": DUP_POLICY_SKIP,
    "允许添加": DUP_POLICY_ALLOW,
}


def enable_dpi_awareness():
    """让窗口按物理像素布局，避免 125% 缩放下窗口超出屏幕。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def resource_path(relative):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


def _relaunch_environment(environ=None):
    """清除当前 PyInstaller 实例的临时目录变量，供语言切换启动新实例。

    PyInstaller 单文件程序会把旧实例的 _PYI_* / _MEI 临时路径写入环境；
    子进程若继承这些值，会在旧实例退出后找不到内嵌 Python 或 Tcl/Tk。
    """
    result = dict(os.environ if environ is None else environ)
    for key in list(result):
        if key.startswith("_PYI_") or key in ("_MEIPASS2", "TCL_LIBRARY", "TK_LIBRARY", "TIX_LIBRARY"):
            result.pop(key, None)
    return result


def _relaunch_command():
    if getattr(sys, "frozen", False):
        return [sys.executable] + list(sys.argv[1:])
    return [sys.executable, os.path.abspath(__file__)] + list(sys.argv[1:])


def _spawn_relaunch():
    return subprocess.Popen(
        _relaunch_command(),
        env=_relaunch_environment(),
        close_fds=True,
    )


def load_config():
    config = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except Exception:
        return config
    if not isinstance(data, dict):
        return config
    try:
        config_version = int(data.get("config_version", 1))
    except (TypeError, ValueError):
        config_version = 1
    for key, default in DEFAULT_CONFIG.items():
        if key not in data:
            continue
        value = data[key]
        if isinstance(default, float):
            try:
                config[key] = float(value)
            except (TypeError, ValueError):
                config[key] = default
        elif isinstance(default, bool):
            config[key] = value if isinstance(value, bool) else default
        elif key == "dup_policy":
            config[key] = POLICY_CODES.get(value, default)
        elif key == "language":
            config[key] = (
                value
                if i18n.is_supported_language(value) else default
            )
        elif key == "orientation":
            config[key] = value if value in ("portrait", "landscape") else default
        elif key == "layout_mode":
            config[key] = value if value in LAYOUT_LABELS else default
        elif key == "paper_size":
            config[key] = value if value in PAPER_TYPES else default
        else:
            config[key] = str(value) if value is not None else default
    # 旧版本默认勾选“页脚金额”，升级后统一改为默认不勾选。
    if config_version < CONFIG_VERSION:
        config["footer"] = False
    return config


def save_config(config):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        data = dict(config)
        data["config_version"] = CONFIG_VERSION
        with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
    except Exception:
        pass


def pick_font_family(root):
    families = set(tkfont.families(root))
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "微软雅黑"):
        if name in families:
            return name
    return "TkDefaultFont"


def center_window(window, parent, width, height):
    window.update_idletasks()
    try:
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
    except Exception:
        px, py, pw, ph = 0, 0, 1200, 800
    x = max(0, px + (pw - width) // 2)
    y = max(0, py + (ph - height) // 3)
    window.geometry("%dx%d+%d+%d" % (width, height, x, y))


def apply_window_icon(window):
    icon = resource_path(os.path.join("assets", "icon.ico"))
    if os.path.isfile(icon):
        try:
            window.iconbitmap(icon)
        except Exception:
            pass


def _install_translators():
    """让消息框/输入框标题和内容自动走当前语言（静态文字）。"""
    for name in ("showinfo", "showwarning", "showerror"):
        original = getattr(messagebox, name)

        def wrapper(*args, _original=original, **kwargs):
            values = list(args)
            for index in (0, 1):
                if index < len(values):
                    values[index] = i18n.td(str(values[index]))
            return _original(*values, **kwargs)

        setattr(messagebox, name, wrapper)
    for name in ("askyesno", "askokcancel"):
        original = getattr(messagebox, name)

        def wrapper(*args, _original=original, **kwargs):
            values = list(args)
            for index in (0, 1):
                if index < len(values):
                    values[index] = i18n.td(str(values[index]))
            return _original(*values, **kwargs)

        setattr(messagebox, name, wrapper)
    original_askstring = simpledialog.askstring

    def askstring_wrapper(*args, **kwargs):
        values = list(args)
        for index in (0, 1):
            if index < len(values):
                values[index] = i18n.td(str(values[index]))
        return original_askstring(*values, **kwargs)

    simpledialog.askstring = askstring_wrapper


_install_translators()


def get_printer_names():
    """返回 (打印机名称列表, 系统默认打印机)。"""
    if not WIN_PRINT_AVAILABLE:
        return [], ""
    try:
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        # 只列名称：优先读取 Windows 本地缓存，避免逐台等待离线共享打印机。
        try:
            printers = win32print.EnumPrinters(flags, None, 4)
        except Exception:
            printers = win32print.EnumPrinters(flags, None, 2)
        names = sorted(
            set(
                item["pPrinterName"]
                for item in printers
                if item.get("pPrinterName")
            )
        )
        try:
            default = win32print.GetDefaultPrinter()
        except Exception:
            default = ""
        if default in names:
            names.remove(default)
            names.insert(0, default)
        elif default:
            names.insert(0, default)
        return names, default
    except Exception:
        return [], ""


class PrintCancelled(Exception):
    """用户停止本次打印，不启动备用打印。"""


def render_print_image(page, dpi, grayscale):
    # 直接生成单通道灰度，驱动即使忽略 DM_COLOR 也不会收到彩色图像。
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY if grayscale else fitz.csRGB,
                          alpha=False)
    return Image.frombytes('L' if grayscale else 'RGB', (pix.width, pix.height), pix.samples_mv)


def spool_pages(dc, pages, copies, render, progress, cancelled):
    """只在打印线程内访问 GDI。逐份输出，缓存限额防止大批量任务耗尽内存。"""
    def check_cancelled():
        if cancelled.is_set():
            raise PrintCancelled()

    check_cancelled()
    width = dc.GetDeviceCaps(win32con.HORZRES)
    height = dc.GetDeviceCaps(win32con.VERTRES)
    if width <= 0 or height <= 0:
        raise OSError('Invalid printable area')
    cache = {}
    remaining = 64 * 1024 * 1024 if copies > 1 else 0
    total = len(pages) * copies
    dc.StartDoc(APP_NAME)
    try:
        for copy in range(copies):
            for position, index in enumerate(pages):
                check_cancelled()
                progress(copy * len(pages) + position + 1, total, copy + 1)
                if index in cache:
                    dib, rect = cache[index]
                else:
                    image = render(index)
                    ratio = min(width / image.width, height / image.height)
                    w, h = max(1, int(image.width * ratio)), max(1, int(image.height * ratio))
                    x, y = (width - w) // 2, (height - h) // 2
                    rect = (x, y, x + w, y + h)
                    dib = ImageWin.Dib(image)
                    # Windows DIB 每行四字节对齐；灰度只需单通道，另计调色板。
                    channels = 1 if image.mode == 'L' else 3
                    stride = (image.width * channels + 3) // 4 * 4
                    size = stride * image.height + 1024
                    if copy == 0 and size <= remaining:
                        cache[index] = (dib, rect)
                        remaining -= size
                    del image
                check_cancelled()
                dc.StartPage()
                handle = dc.GetSafeHdc()
                if handle:
                    ctypes.windll.gdi32.SetStretchBltMode(ctypes.c_void_p(handle), 4)
                dib.draw(handle, rect)
                dc.EndPage()
        check_cancelled()
        dc.EndDoc()
    except Exception:
        try:
            dc.AbortDoc()
        except Exception:
            pass
        raise


def save_print_copy(invoices, options, settings, path):
    """直接打印失败后为手动打印准备所选页，不重复发送或覆盖原文件。"""
    with core.compose_pdf(invoices, options, page_indices=settings['pages']) as composite:
        if not settings['grayscale']:
            composite.save(path)
            return
        with fitz.open() as gray:
            for src in composite.document:
                pix = src.get_pixmap(dpi=settings['dpi'], colorspace=fitz.csGRAY, alpha=False)
                dest = gray.new_page(width=src.rect.width, height=src.rect.height)
                dest.insert_image(dest.rect, pixmap=pix)
            gray.save(path, deflate=True)


def parse_page_range(text, total_pages):
    """解析 “1-3,5” 形式的页码，返回 0-based 索引列表。"""
    text = (text or "").strip().replace("，", ",").replace("－", "-").replace("—", "-")
    if not text:
        raise ValueError("请输入要打印的页码，例如：1-3,5")
    pages = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        match = re.match(r"^(\d+)\s*-\s*(\d+)$", part)
        if match:
            start = int(match.group(1))
            end = int(match.group(2))
            if start > end:
                raise ValueError("页码范围起始值不能大于结束值：%s" % part)
            if start < 1 or end > total_pages:
                raise ValueError("页码超出范围（共 %d 页）：%s" % (total_pages, part))
            pages.update(range(start, end + 1))
        else:
            if not part.isdigit():
                raise ValueError("页码格式不正确：%s" % part)
            number = int(part)
            if number < 1 or number > total_pages:
                raise ValueError("页码超出范围（共 %d 页）：%s" % (total_pages, part))
            pages.add(number)
    if not pages:
        raise ValueError("请输入要打印的页码，例如：1-3,5")
    return [number - 1 for number in sorted(pages)]


def format_page_indices(page_indices):
    """把 0-based 页码列表压缩成 “1-3,5” 形式。"""
    if not page_indices:
        return ""
    numbers = sorted(number + 1 for number in page_indices)
    ranges = []
    start = prev = numbers[0]
    for number in numbers[1:]:
        if number == prev + 1:
            prev = number
            continue
        ranges.append(str(start) if start == prev else "%d-%d" % (start, prev))
        start = prev = number
    ranges.append(str(start) if start == prev else "%d-%d" % (start, prev))
    return ",".join(ranges)


# ---------------------------------------------------------------------------
# 弹窗：重复发票
# ---------------------------------------------------------------------------

class DuplicateDialog(tk.Toplevel):
    """发现重复发票时的处理选择窗口。"""

    def __init__(self, parent, matches):
        tk.Toplevel.__init__(self, parent)
        self.parent = parent
        self.matches = matches
        self.result = None
        self.title(i18n.t("发现重复发票"))
        self.configure(bg=BG)
        apply_window_icon(self)
        self.transient(parent)
        self.resizable(True, True)

        header = tk.Frame(self, bg=AMBER_SOFT, height=72)
        header.pack(fill=tk.X)
        tk.Label(
            header,
            text=i18n.t("发现 %d 张重复发票") % len(matches),
            font=(parent.font_family, 14, "bold"),
            fg=AMBER,
            bg=AMBER_SOFT,
            anchor="w",
        ).pack(fill=tk.X, padx=20, pady=(14, 2))
        tk.Label(
            header,
            text="重复项默认跳过，不会计入合计，也不会打印。",
            font=(parent.font_family, 9),
            fg="#8a5a13",
            bg=AMBER_SOFT,
            anchor="w",
        ).pack(fill=tk.X, padx=20, pady=(0, 10))

        body = tk.Frame(self, bg=CARD)
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)

        columns = ("source", "page", "no", "amount", "dupof", "reason")
        self.tree = ttk.Treeview(
            body, columns=columns, show="headings", height=8, selectmode="browse"
        )
        headings = {
            "source": ("来源文件", 170, "w"),
            "page": ("页码", 50, "center"),
            "no": ("发票号码", 190, "w"),
            "amount": ("金额", 90, "e"),
            "dupof": ("与哪张重复", 180, "w"),
            "reason": ("判定依据", 90, "center"),
        }
        for key, (title, width, anchor) in headings.items():
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor, stretch=(key in ("source", "dupof")))
        tree_scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        for invoice, original, reason in matches:
            self.tree.insert(
                "",
                "end",
                values=(
                    invoice.file_name,
                    parent._display_page_label(invoice),
                    invoice.display_no,
                    core.format_money(invoice.amount, empty=i18n.t("未识别")),
                    "%s %s"
                    % (original.file_name, parent._display_page_label(original)),
                    i18n.t(reason),
                ),
            )

        choice = tk.Frame(self, bg=BG)
        choice.pack(fill=tk.X, padx=14, pady=(0, 8))
        self.choice = tk.StringVar(value="skip")
        ttk.Radiobutton(
            choice,
            text=i18n.t("跳过这 %d 张重复发票（推荐）") % len(matches),
            variable=self.choice,
            value="skip",
        ).pack(anchor="w", pady=2)
        ttk.Radiobutton(
            choice,
            text="仍然添加，并在清单中标记为重复",
            variable=self.choice,
            value="allow",
        ).pack(anchor="w", pady=2)

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill=tk.X, padx=14, pady=(4, 14))
        ttk.Button(buttons, text="取消本次添加", command=self._cancel).pack(side=tk.LEFT)
        ttk.Button(
            buttons,
            text="确 定",
            style="Accent.TButton",
            command=self._confirm,
        ).pack(side=tk.RIGHT)

        i18n.translate_widgets(self)
        center_window(self, parent, 880, 560)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda event: self._cancel())
        self.bind("<Return>", lambda event: self._confirm())
        self.after(80, self.tree.focus_set)

    def _confirm(self):
        self.result = self.choice.get()
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()


# ---------------------------------------------------------------------------
# 弹窗：编辑发票
# ---------------------------------------------------------------------------

class InvoiceEditDialog(tk.Toplevel):
    """手动补录 / 修改识别结果。"""

    def __init__(self, parent, invoice):
        tk.Toplevel.__init__(self, parent)
        self.parent = parent
        self.invoice = invoice
        self.result = None
        self.title(i18n.t("编辑发票信息"))
        self.configure(bg=BG)
        apply_window_icon(self)
        self.transient(parent)
        self.resizable(False, False)

        card = tk.Frame(self, bg=CARD)
        card.pack(fill=tk.BOTH, expand=True, padx=16, pady=16)
        tk.Label(
            card,
            text="编辑发票信息",
            font=(parent.font_family, 14, "bold"),
            fg=INK,
            bg=CARD,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        tk.Label(
            card,
            text="%s · %s" % (invoice.file_name, parent._display_page_label(invoice)),
            font=(parent.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))

        self.var_no = tk.StringVar(value=invoice.invoice_no)
        self.var_date = tk.StringVar(value=invoice.invoice_date)
        self.var_amount = tk.StringVar(
            value="" if invoice.amount is None else "{:.2f}".format(invoice.amount)
        )
        self.var_hint = tk.StringVar(value="")

        def add_field(row, label, variable, width=28):
            tk.Label(
                card,
                text=label,
                font=(parent.font_family, 10),
                fg="#334155",
                bg=CARD,
                anchor="w",
            ).grid(row=row, column=0, sticky="w", pady=6)
            entry = ttk.Entry(card, textvariable=variable, width=width, font=(parent.font_family, 10))
            entry.grid(row=row, column=1, sticky="ew", pady=6, padx=(12, 0))
            return entry

        self.entry_no = add_field(2, "发票号码", self.var_no)
        self.entry_date = add_field(3, "开票日期", self.var_date)
        self.entry_amount = add_field(4, "金额（元）", self.var_amount)
        tk.Label(card, text="发票类型", font=(parent.font_family, 10), fg=INK,
                 bg=CARD, anchor="w").grid(row=5, column=0, sticky="w")
        self.category_box = ttk.Combobox(
            card, state="readonly", values=[i18n.t(c) for c in core.CATEGORY_OPTIONS],
            font=(parent.font_family, 10),
        )
        self.category_box.grid(row=5, column=1, sticky="ew", pady=6, padx=(12, 0))
        self.category_box.current(core.CATEGORY_OPTIONS.index(invoice.category))

        tk.Label(
            card,
            textvariable=self.var_hint,
            font=(parent.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify=tk.LEFT,
            wraplength=390,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 2))

        hint = i18n.t(
            "日期格式：YYYY-MM-DD；金额可填 1234.56。留空表示未识别。"
        )
        if invoice.is_image_only:
            hint = i18n.t(
                "这是图片型发票，无法自动识别文字，请手动填写金额。"
            ) + "\n" + hint
        self.var_hint.set(hint)

        buttons = tk.Frame(card, bg=CARD)
        buttons.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(16, 0))
        ttk.Button(
            buttons, text=i18n.t("重新识别"), command=self._reparse
        ).pack(side=tk.LEFT)
        ttk.Button(
            buttons, text=i18n.t("取 消"), command=self.destroy
        ).pack(side=tk.RIGHT)
        ttk.Button(
            buttons,
            text=i18n.t("保 存"),
            style="Accent.TButton",
            command=self._save,
        ).pack(side=tk.RIGHT, padx=(0, 8))

        i18n.translate_widgets(self)
        card.columnconfigure(1, weight=1)
        self.update_idletasks()
        center_window(self, parent, 560, max(460, self.winfo_reqheight()))
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda event: self.destroy())
        self.bind("<Return>", lambda event: self._save())
        if invoice.amount is None:
            self.after(100, self.entry_amount.focus_set)
        else:
            self.after(100, self.entry_no.focus_set)

    def _reparse(self):
        try:
            target = core.reparse_invoice(self.invoice)
        except Exception as exc:
            messagebox.showerror(i18n.t("重新识别失败"), str(exc), parent=self)
            return
        self.category_box.current(core.CATEGORY_OPTIONS.index(target.category))
        self.var_no.set(target.invoice_no)
        self.var_date.set(target.invoice_date)
        self.var_amount.set(
            "" if target.amount is None else "{:.2f}".format(target.amount)
        )
        self.var_hint.set(i18n.t("已重新识别，请核对后保存。"))

    def _save(self):
        no = self.var_no.get().strip().replace(" ", "")
        date_text = self.var_date.get().strip()
        amount_text = self.var_amount.get().strip()
        try:
            amount = core.parse_money_value(amount_text)
        except ValueError as exc:
            messagebox.showerror("金额格式错误", str(exc), parent=self)
            self.entry_amount.focus_set()
            return
        if amount is not None and amount < 0:
            if not messagebox.askyesno(
                "确认负数金额",
                "金额为负数（红字发票），确认保存吗？",
                parent=self,
            ):
                return
        self.result = {
            "invoice_no": no,
            "invoice_date": date_text,
            "category": core.CATEGORY_OPTIONS[self.category_box.current()],
            "amount": amount,
        }
        self.destroy()


# ---------------------------------------------------------------------------
# 弹窗：打印设置
# ---------------------------------------------------------------------------

class PrintSettingsDialog(tk.Toplevel):
    """选择打印机、份数、打印页码。"""

    def __init__(self, parent, total_pages, current_page, last_printer="",
                 paper_name="A4"):
        tk.Toplevel.__init__(self, parent)
        self.parent = parent
        self.total_pages = max(1, int(total_pages))
        self.current_page = max(0, min(int(current_page), self.total_pages - 1))
        self.paper_name = paper_name
        self.result = None
        self.printers, self.system_default = get_printer_names()
        if last_printer in self.printers:
            initial_printer = last_printer
        elif self.system_default in self.printers:
            initial_printer = self.system_default
        elif self.printers:
            initial_printer = self.printers[0]
        else:
            initial_printer = ""

        self.title(i18n.t("打印设置"))
        self.configure(bg=BG)
        apply_window_icon(self)
        self.transient(parent)
        self.resizable(False, False)

        header = tk.Frame(self, bg=CARD)
        header.pack(fill=tk.X, padx=16, pady=(16, 6))
        tk.Label(
            header,
            text="打印设置",
            font=(parent.font_family, 14, "bold"),
            fg=INK,
            bg=CARD,
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text=i18n.t("共 %d 页 %s；打印时按打印机可打印区域等比缩放。")
            % (self.total_pages, self.paper_name),
            font=(parent.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(anchor="w", pady=(3, 0))

        card = tk.Frame(self, bg=CARD)
        card.pack(fill=tk.BOTH, expand=True, padx=16, pady=(4, 8))
        card.columnconfigure(1, weight=1)

        tk.Label(
            card,
            text="打印机",
            font=(parent.font_family, 10),
            fg="#334155",
            bg=CARD,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", pady=8)
        printer_row = tk.Frame(card, bg=CARD)
        printer_row.grid(row=0, column=1, sticky="ew", pady=8)
        self.var_printer = tk.StringVar(value=initial_printer)
        self.combo_printer = ttk.Combobox(
            printer_row,
            textvariable=self.var_printer,
            values=self.printers,
            state="readonly" if self.printers else "disabled",
            width=34,
            font=(parent.font_family, 10),
        )
        self.combo_printer.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(
            printer_row,
            text="刷新",
            style="Ghost.TButton",
            command=self._refresh_printers,
        ).pack(side=tk.LEFT, padx=(6, 0))
        if not self.printers:
            tk.Label(
                printer_row,
                text="未检测到打印机",
                font=(parent.font_family, 8),
                fg=RED,
                bg=CARD,
            ).pack(side=tk.LEFT, padx=(6, 0))

        tk.Label(
            card,
            text="份数",
            font=(parent.font_family, 10),
            fg="#334155",
            bg=CARD,
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=8)
        copies_row = tk.Frame(card, bg=CARD)
        copies_row.grid(row=1, column=1, sticky="w", pady=8)
        self.var_copies = tk.StringVar(value="1")
        ttk.Spinbox(
            copies_row,
            from_=1,
            to=99,
            increment=1,
            width=6,
            textvariable=self.var_copies,
        ).pack(side=tk.LEFT)
        tk.Label(
            copies_row,
            text="份（逐份打印）",
            font=(parent.font_family, 9),
            fg=MUTED,
            bg=CARD,
        ).pack(side=tk.LEFT, padx=(6, 0))

        tk.Label(
            card,
            text="打印页数",
            font=(parent.font_family, 10),
            fg="#334155",
            bg=CARD,
            anchor="nw",
        ).grid(row=2, column=0, sticky="nw", pady=(12, 0))
        range_frame = tk.Frame(card, bg=CARD)
        range_frame.grid(row=2, column=1, sticky="ew", pady=(8, 0))
        self.var_range = tk.StringVar(value="all")
        ttk.Radiobutton(
            range_frame,
            text=i18n.t("全部页（1-%d）") % self.total_pages,
            variable=self.var_range,
            value="all",
            command=self._sync_custom_state,
        ).grid(row=0, column=0, sticky="w", padx=(0, 18))
        ttk.Radiobutton(
            range_frame,
            text=i18n.t("当前页（第 %d 页）") % (self.current_page + 1),
            variable=self.var_range,
            value="current",
            command=self._sync_custom_state,
        ).grid(row=0, column=1, sticky="w", padx=(0, 18))
        ttk.Radiobutton(
            range_frame,
            text="指定页",
            variable=self.var_range,
            value="custom",
            command=self._sync_custom_state,
        ).grid(row=0, column=2, sticky="w")

        custom_frame = tk.Frame(card, bg=CARD)
        custom_frame.grid(row=3, column=1, sticky="ew", pady=(8, 4))
        self.var_custom = tk.StringVar(
            value="1-%d" % self.total_pages if self.total_pages > 1 else "1"
        )
        self.entry_custom = ttk.Entry(
            custom_frame, textvariable=self.var_custom, width=28
        )
        self.entry_custom.pack(side=tk.LEFT)
        tk.Label(
            custom_frame,
            text="例如：1-3,5",
            font=(parent.font_family, 8),
            fg=MUTED,
            bg=CARD,
        ).pack(side=tk.LEFT, padx=(8, 0))

        modes = tk.Frame(card, bg=CARD)
        modes.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        self.var_grayscale = tk.BooleanVar(value=parent.config_data.get('print_grayscale', False))
        self.var_fast = tk.BooleanVar(value=parent.config_data.get('print_fast', True))
        self.gray_check = ttk.Checkbutton(modes, text="黑白打印", variable=self.var_grayscale,
                                          style='Card.TCheckbutton')
        self.gray_check.pack(side=tk.LEFT, padx=(0, 18))
        for label, fast in (("快速 (200 dpi)", True), ("高清 (300 dpi)", False)):
            ttk.Radiobutton(modes, text=label, value=fast, variable=self.var_fast,
                            style='Card.TRadiobutton').pack(side=tk.LEFT, padx=(0, 10))

        tk.Label(
            card,
            text=i18n.t("纸张：%s；打印方向跟随主界面的「方向」设置（纵向/横向）。")
            % self.paper_name,
            font=(parent.font_family, 8),
            fg=SUBTLE,
            bg=CARD,
            anchor="w",
            justify=tk.LEFT,
            wraplength=500,
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(14, 4))

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill=tk.X, padx=16, pady=(0, 14))
        ttk.Button(buttons, text="取 消", command=self._cancel).pack(side=tk.RIGHT)
        self.btn_print = ttk.Button(
            buttons,
            text="打 印",
            style="Accent.TButton",
            command=self._confirm,
        )
        self.btn_print.pack(side=tk.RIGHT, padx=(0, 8))
        if not self.printers:
            self.btn_print.state(["disabled"])

        self._sync_custom_state()
        i18n.translate_widgets(self)
        self.update_idletasks()
        center_window(self, parent, max(640, self.winfo_reqwidth()), max(500, self.winfo_reqheight()))
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda event: self._cancel())
        self.bind("<Return>", lambda event: self._confirm())
        self.after(100, self.btn_print.focus_set)

    def _refresh_printers(self):
        names, default = get_printer_names()
        self.printers = names
        self.combo_printer.configure(values=names)
        current = self.var_printer.get()
        if current not in names:
            self.var_printer.set(default if default in names else (names[0] if names else ""))
        if names:
            self.combo_printer.configure(state="readonly")
            self.btn_print.state(["!disabled"])
        else:
            self.combo_printer.configure(state="disabled")
            self.btn_print.state(["disabled"])

    def _sync_custom_state(self):
        if self.var_range.get() == "custom":
            self.entry_custom.state(["!disabled"])
            self.entry_custom.focus_set()
        else:
            self.entry_custom.state(["disabled"])

    def _confirm(self):
        if not self.printers:
            messagebox.showerror("没有打印机", "未检测到可用打印机。", parent=self)
            return
        printer = self.var_printer.get().strip()
        if not printer:
            messagebox.showerror("请选择打印机", "请选择一台打印机。", parent=self)
            return
        try:
            copies = int(self.var_copies.get().strip())
        except (TypeError, ValueError):
            copies = 0
        if copies < 1 or copies > 99:
            messagebox.showerror("份数不正确", "份数请填写 1～99 之间的整数。", parent=self)
            return
        mode = self.var_range.get()
        try:
            if mode == "current":
                pages = [self.current_page]
            elif mode == "custom":
                pages = parse_page_range(self.var_custom.get(), self.total_pages)
            else:
                pages = list(range(self.total_pages))
        except ValueError as exc:
            messagebox.showerror("打印页数不正确", str(exc), parent=self)
            self.entry_custom.focus_set()
            return
        self.result = {
            "printer": printer,
            "copies": copies,
            "pages": pages,
            "grayscale": self.var_grayscale.get(),
            "dpi": 200 if self.var_fast.get() else 300,
        }
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()


# ---------------------------------------------------------------------------
# 弹窗：关于 / 隐私 / 协议
# ---------------------------------------------------------------------------

PRIVACY_TEXT_ZH = """发票合并打印助手隐私说明

1. 所有发票文件（PDF、图片、OFD、XML、ZIP）只在本机处理，不会上传给发布者。应用不收集遥测数据。
2. 本地偏好保存在 %APPDATA%\\InvoicePrintAssistant\\config.json，包括上次使用的目录。
3. Windows 负责打印。备用打印可能在 %TEMP% 留下合并 PDF，异常日志可能含本地文件路径。打印完成后可自行删除。
4. 商店版由 Microsoft Store 更新。独立版仅在配置更新源后查询版本信息。
5. 如需联系发布者，请查看商店页的支持信息。"""

PRIVACY_TEXT_EN = """Invoice Merge & Print — Privacy

1. All invoice files (PDF, images, OFD, XML, ZIP) are processed locally and are not uploaded to the publisher. No telemetry is collected.
2. Local preferences, including the last folder, are saved in %APPDATA%\\InvoicePrintAssistant\\config.json.
3. Windows handles printing. Fallback printing may leave a merged PDF in %TEMP%. Error logs may contain file paths. You can remove these files after printing.
4. Microsoft Store manages Store updates. The standalone build checks versions only when a feed is configured.
5. See the Store listing for publisher support details."""

TERMS_TEXT_ZH = """用户协议（简要）

1. 本软件按“现状”提供，用于辅助整理和打印发票；请在报销/入账前自行核对金额、发票号码和版式。
2. 软件不提供财务、税务或法律意见；因使用本软件产生的任何财务后果由使用者自行承担。
3. 请仅处理你有权使用的发票文件，并遵守公司财务制度及当地法律法规。
4. 软件为离线工具，不保证第三方发票文件的识别结果始终准确；图片型发票、OFD/XML 转换页需人工核对。
5. 本应用采用 GNU AGPL v3，许可全文见「开源许可」。本说明不限制该许可赋予的权利。
6. 示例发票为虚构，不得用于报销、入账或任何真实业务。"""

TERMS_TEXT_EN = """Terms of Use (summary)

1. The app is provided "as is" to help organize and print invoices. Verify amounts, invoice numbers, and layout before reimbursement or accounting.
2. The app does not provide financial, tax, or legal advice. You are responsible for any financial consequences of its use.
3. Process only invoices you are authorized to use, and comply with company policy and applicable law.
4. Recognition of third-party invoice files is not guaranteed; verify image-only invoices and OFD/XML-rendered pages manually.
5. GNU AGPL v3 applies. See Open source for the full license. These notes do not limit your rights under it.
6. Sample invoices are fictional and must not be used for reimbursement or accounting."""


PRIVACY_TEXT_ZH_TW = r"""發票合併列印助手隱私說明

1. 所有發票檔案（PDF、圖片、OFD、XML、ZIP）只在本機處理，不會上傳給發布者。應用不收集遙測數據。
2. 本機偏好保存在 %APPDATA%\InvoicePrintAssistant\config.json，包括上次使用的目錄。
3. Windows 負責列印。備用列印可能在 %TEMP% 留下合併 PDF，異常日誌可能含本機檔案路徑。列印完成後可自行刪除。
4. 商店版由 Microsoft Store 更新。獨立版僅在設定更新來源後查詢版本資訊。
5. 如需聯繫發布者，請查看商店頁的支援資訊。"""

TERMS_TEXT_ZH_TW = """用戶協議（簡要）

1. 本軟體按「現狀」提供，用於輔助整理和列印發票；請在報銷／入帳前自行核對金額、發票號碼和版式。
2. 軟體不提供財務、稅務或法律意見；因使用本軟體產生的任何財務後果由使用者自行承擔。
3. 請僅處理你有權使用的發票檔案，並遵守公司財務制度及當地法律法規。
4. 軟體為離線工具，不保證第三方發票檔案的識別結果始終準確；圖片型發票、OFD/XML 轉換頁需人工核對。
5. 本應用採用 GNU AGPL v3，許可全文見「開源許可」。本說明不限制該許可賦予的權利。
6. 示例發票為虛構，不得用於報銷、入帳或任何真實業務。"""


# 影响范围：仅关于与法律信息窗口。离线显示许可，不访问网络或用户文件。
def open_source_notices():
    names = ["THIRD_PARTY.md", "LICENSE"]
    names.extend("licenses/" + name + ".txt" for name in (
        "Python", "Tcl-Tk", "Pillow", "pywin32", "Pythonwin", "win32com", "PyInstaller"
    ))
    sections = []
    for name in names:
        with open(resource_path(name), encoding="utf-8-sig") as handle:
            sections.append(handle.read().strip())
    return "\n\n".join(sections)


class LegalTextDialog(tk.Toplevel):
    def __init__(self, parent, title, content):
        tk.Toplevel.__init__(self, parent)
        self.title(title)
        self.configure(bg=CARD)
        apply_window_icon(self)
        self.transient(parent)
        self.parent = parent
        ttk.Button(self, text=i18n.t("关闭"), command=self.destroy).pack(
            side=tk.BOTTOM, anchor="e", padx=14, pady=(0, 12)
        )
        text = tk.Text(
            self,
            wrap=tk.WORD,
            bg=CARD,
            fg="#334155",
            relief=tk.FLAT,
            font=(parent.font_family, 9),
            padx=16,
            pady=14,
            spacing1=2,
            spacing3=4,
        )
        scroll = ttk.Scrollbar(self, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 0), pady=10)
        scroll.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 10), pady=10)
        text.insert("1.0", content)
        text.configure(state=tk.DISABLED)
        center_window(self, parent, 660, 520)
        self.grab_set()
        self.bind("<Escape>", lambda event: self.destroy())

    def destroy(self):
        super().destroy()
        if self.parent.winfo_exists():
            self.parent.grab_set()


class AboutDialog(tk.Toplevel):
    def __init__(self, parent):
        tk.Toplevel.__init__(self, parent)
        self.parent = parent
        self.font_family = parent.font_family
        self.title(i18n.t("关于"))
        self.configure(bg=CARD)
        apply_window_icon(self)
        self.transient(parent)
        self.resizable(False, False)

        card = tk.Frame(self, bg=CARD)
        card.pack(fill=tk.BOTH, expand=True, padx=22, pady=18)
        tk.Label(
            card,
            text=i18n.t(APP_NAME),
            font=(parent.font_family, 18, "bold"),
            fg=INK,
            bg=CARD,
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            card,
            text=i18n.t("版本：%s") % APP_VERSION,
            font=(parent.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 12))
        tk.Label(
            card,
            text=i18n.t(
                "两张发票合并到一张纸（上下/左右排列），自动汇总金额并检查重复发票。"
            ),
            font=(parent.font_family, 10),
            fg="#334155",
            bg=CARD,
            anchor="w",
            justify=tk.LEFT,
            wraplength=500,
        ).pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            card,
            text=i18n.t(
                "所有发票文件（PDF、图片、OFD、XML、ZIP）均在本机处理，不联网、不上传；原始发票不会被修改。"
            ),
            font=(parent.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify=tk.LEFT,
            wraplength=500,
        ).pack(fill=tk.X)
        tk.Label(
            card,
            text=i18n.t(
                "Microsoft Store 版本由商店自动更新；独立版可通过「检查更新」获取新版本。"
            ),
            font=(parent.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify=tk.LEFT,
            wraplength=500,
        ).pack(fill=tk.X, pady=(8, 16))

        license_row = tk.Frame(card, bg=BLUE_SOFT)
        license_row.pack(fill=tk.X)
        tk.Label(license_row, text="GNU AGPL v3  ·  PyMuPDF / MuPDF", bg=BLUE_SOFT,
                 fg=INK, font=(self.font_family, -14)).pack(side=tk.LEFT, padx=12)
        self.btn_license = ttk.Button(license_row, text=i18n.t("开源许可"),
                                      command=self._show_license)
        self.btn_license.pack(side=tk.RIGHT, padx=8, pady=8)
        buttons = tk.Frame(card, bg=CARD)
        buttons.pack(fill=tk.X, pady=(14, 0))
        ttk.Button(
            buttons,
            text=i18n.t("隐私说明"),
            command=lambda: LegalTextDialog(
                self,
                i18n.t("隐私说明"),
                PRIVACY_TEXT_EN if not i18n.is_chinese() else (PRIVACY_TEXT_ZH_TW if i18n.current_language() == i18n.LANGUAGE_ZH_TW else PRIVACY_TEXT_ZH),
            ),
        ).pack(side=tk.LEFT)
        ttk.Button(
            buttons,
            text=i18n.t("用户协议"),
            command=lambda: LegalTextDialog(
                self,
                i18n.t("用户协议"),
                TERMS_TEXT_EN if not i18n.is_chinese() else (TERMS_TEXT_ZH_TW if i18n.current_language() == i18n.LANGUAGE_ZH_TW else TERMS_TEXT_ZH),
            ),
        ).pack(side=tk.LEFT, padx=(8, 0))
        self.btn_update = ttk.Button(
            buttons,
            text=i18n.t("检查更新"),
            command=self._check_updates,
        )
        self.btn_update.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(
            buttons, text=i18n.t("关闭"), style="Accent.TButton", command=self.destroy
        ).pack(side=tk.RIGHT)

        i18n.translate_widgets(self)
        self.update_idletasks()
        center_window(self, parent, max(600, self.winfo_reqwidth()), self.winfo_reqheight())
        self.grab_set()
        self.bind("<Escape>", lambda event: self.destroy())
        self.focus_set()

    def _show_license(self):
        try:
            content = open_source_notices()
        except OSError as exc:
            messagebox.showerror(i18n.t("开源许可"), str(exc), parent=self)
            return
        LegalTextDialog(self, i18n.t("开源许可"), content)

    def _check_updates(self):
        if updates.is_msix_packaged():
            self._open_store_updates()
            return
        if not updates.feed_url():
            messagebox.showinfo(
                i18n.t("检查更新"),
                i18n.t(
                    "未配置更新源。独立版请从发布页下载最新版本；"
                    "Microsoft Store 版本会由商店自动更新。"
                ),
                parent=self,
            )
            return
        self.btn_update.state(["disabled"])
        messagebox.showinfo(
            i18n.t("检查更新"), i18n.t("正在检查更新…"), parent=self
        )
        self._check_update_async(self._update_result)

    def _check_update_async(self, callback):
        """后台请求更新源，用主线程轮询队列，避免跨线程操作 Tk。"""
        result_queue = queue.Queue()

        def worker():
            try:
                result_queue.put((updates.check_for_update(APP_VERSION), None))
            except Exception as exc:
                result_queue.put((None, exc))

        threading.Thread(target=worker, daemon=True).start()

        def poll():
            try:
                info, error = result_queue.get_nowait()
            except queue.Empty:
                self.after(100, poll)
                return
            callback(info, error)

        self.after(100, poll)

    def _open_store_updates(self):
        try:
            updates.open_store_updates()
            messagebox.showinfo(
                i18n.t("检查更新"),
                i18n.t("已打开 Microsoft Store 的更新页面。"),
                parent=self,
            )
        except Exception:
            messagebox.showinfo(
                i18n.t("检查更新"),
                i18n.t("无法打开 Microsoft Store，请手动检查更新。"),
                parent=self,
            )

    def _update_result(self, info, error):
        try:
            if not self.winfo_exists():
                return
            self.btn_update.state(["!disabled"])
        except Exception:
            return
        if error is not None:
            messagebox.showerror(
                i18n.t("检查更新失败"), str(error), parent=self
            )
            return
        if info is None:
            messagebox.showinfo(
                i18n.t("检查更新"),
                i18n.t("当前已是最新版本（v%s）。") % APP_VERSION,
                parent=self,
            )
            return
        notes = info.notes or i18n.t("（无更新说明）")
        if messagebox.askyesno(
            i18n.t("发现新版本"),
            i18n.t("当前版本：v%s\n最新版本：v%s\n\n%s\n\n是否打开下载页面？")
            % (APP_VERSION, info.version, notes),
            parent=self,
        ):
            try:
                updates.open_url(info.url)
            except Exception as exc:
                messagebox.showerror(
                    i18n.t("无法打开下载页面"), str(exc), parent=self
                )


# ---------------------------------------------------------------------------
# 主程序
# ---------------------------------------------------------------------------

class InvoiceApp(tk.Tk):

    def __init__(self):
        enable_dpi_awareness()
        tk.Tk.__init__(self)
        self.config_data = load_config()
        i18n.set_language(self.config_data.get("language", "auto"))
        self.font_family = pick_font_family(self)
        self.title("%s v%s" % (i18n.t(APP_NAME), APP_VERSION))
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        initial_width = min(1420, max(1080, screen_width - 80))
        initial_height = min(850, max(660, screen_height - 100))
        self.geometry("%dx%d" % (initial_width, initial_height))
        self.minsize(1080, 660)
        self.configure(bg=BG)
        self._set_window_icon()

        # 状态
        self.invoices = []
        self.skipped_duplicates = []   # [{"invoice": Invoice, "dup_of": str, "reason": str}]
        self.last_dir = self.config_data.get("last_dir", "") or ""
        self.last_printer = ""
        self._printing = False
        self._preview_options = None
        self.preview_composite = None
        self.preview_index = 0
        self.preview_base = None       # PIL.Image
        self._preview_photo = None
        self.preview_zoom = 1.0        # 1.0 = 适应窗口
        self._preview_pan = None
        self._preview_job = None
        self._resize_job = None
        self._tab_preview = None
        self._tab_summary = None
        self._tab_duplicates = None
        self._tab_help = None

        self._build_style()
        self._build_ui()
        self._bind_shortcuts()
        self._install_excepthook()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after_idle(self._set_initial_sash)
        self._refresh_all()
        self._set_status('Ctrl + O 添加发票    ·    Ctrl + E 导出    ·    Ctrl + P 打印')
        if updates.is_msix_packaged() and not self.config_data.get('desktop_shortcut_created'):
            self.after(250, self._ensure_store_shortcut)
        if not updates.is_msix_packaged() and updates.feed_url():
            self.after(2500, self._startup_update_check)

    # ------------------------------------------------------------------
    # 初始化辅助
    # ------------------------------------------------------------------

    def _ensure_store_shortcut(self):
        """商店版首次成功启动时创建一次快捷方式；失败则下次启动再试。

        影响范围仅限当前用户桌面和配置中的完成标记；不适用于独立版。
        """
        if self.config_data.get("desktop_shortcut_created") or not updates.is_msix_packaged():
            return False
        try:
            shortcuts.create_desktop_shortcut(
                icon_source=resource_path(os.path.join("assets", "icon.ico"))
            )
        except Exception:
            return False
        self.config_data["desktop_shortcut_created"] = True
        save_config(self.config_data)
        return True

    def _set_window_icon(self):
        icon = resource_path(os.path.join("assets", "icon.ico"))
        if os.path.isfile(icon):
            try:
                self.iconbitmap(icon)
            except Exception:
                pass

    def _build_style(self):
        self.theme = Theme(self, self.font_family)

    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self._build_header()
        self._build_toolbar()
        self._build_main()
        self._build_summary_bar()
        self._build_status_bar()
        i18n.translate_widgets(self)

    def _label(self, parent, text, size=13, color=MUTED, bold=False, **options):
        return tk.Label(parent, text=i18n.t(text), fg=color, bg=CARD, bd=0,
                        font=(self.font_family, -size, 'bold' if bold else 'normal'), **options)

    def _button(self, parent, text, command, icon=None, style='Ghost.TButton'):
        color = {'Accent.TButton': CARD, 'Danger.TButton': RED, 'TButton': INK}.get(style, MUTED)
        return ttk.Button(parent, text=i18n.t(text), style=style, command=command,
                          image=self.theme.icon(icon, color) if icon else '', compound=tk.LEFT,
                          cursor='hand2')

    @staticmethod
    def _divider(parent, pad=12):
        tk.Frame(parent, width=1, height=22, bg=BORDER).pack(side=tk.LEFT, padx=pad)

    def _build_header(self):
        header = tk.Frame(self, bg=CARD)
        header.grid(row=0, column=0, sticky='ew')
        tk.Frame(header, bg=BORDER, height=1).pack(side=tk.BOTTOM, fill=tk.X)
        row = tk.Frame(header, bg=CARD)
        row.pack(fill=tk.X, padx=22, pady=15)
        with Image.open(resource_path('assets/icon.png')) as icon:
            logo = self.theme.image('logo', icon.resize((40, 40), Image.Resampling.LANCZOS))
        tk.Label(row, image=logo, bg=CARD, bd=0).pack(side=tk.LEFT, padx=(0, 10))
        self._label(row, APP_NAME, 21, INK, True).pack(side=tk.LEFT)
        self._divider(row, 18)
        self._label(row, '发票文件只在本机处理', 12, GREEN,
                    image=self.theme.icon('shield', GREEN, 17), compound=tk.LEFT,
                    padx=5).pack(side=tk.LEFT)

        actions = tk.Frame(row, bg=CARD)
        actions.pack(side=tk.RIGHT)
        self.var_language = tk.StringVar(value=self.config_data['language'])
        lang = tk.Menubutton(actions, text=i18n.t('语言'), image=self.theme.icon('globe'),
                             compound=tk.LEFT, fg=MUTED, bg=CARD, bd=0, activebackground=BLUE_SOFT,
                             font=(self.font_family, -13), cursor='hand2', padx=5, pady=5)
        menu = tk.Menu(lang, tearoff=0, font=(self.font_family, -13))
        language_items = [('auto', i18n.t('自动（跟随系统）'))]
        language_items.extend(i18n.LANGUAGES)
        for code, label in language_items:
            menu.add_radiobutton(label=label, value=code, variable=self.var_language,
                                 command=lambda selected=code: self._change_language(selected))
        lang.configure(menu=menu)
        lang.pack(side=tk.LEFT, padx=(0, 6))
        self._button(actions, '关于', self._show_about, 'info').pack(side=tk.LEFT)
        self._divider(actions, 16)
        self.btn_export = self._button(actions, '导出 PDF', self._on_export, 'export', 'TButton')
        self.btn_export.pack(side=tk.LEFT, padx=(0, 10))
        self.btn_print = self._button(actions, '打印', self._on_print, 'print', 'Accent.TButton')
        self.btn_print.pack(side=tk.LEFT)

    def _choice(self, row, label, variable, values, width, command):
        self._label(row, label).pack(side=tk.LEFT, padx=(0, 6))
        box = ttk.Combobox(row, textvariable=variable, values=tuple(i18n.t(v) for v in values),
                           state='readonly', width=width, font=(self.font_family, -13), cursor='hand2')
        box.pack(side=tk.LEFT)
        box.bind('<<ComboboxSelected>>', lambda event: command())
        return box

    def _number(self, row, label, variable, low, high):
        self._label(row, label).pack(side=tk.LEFT, padx=(14, 6))
        spin = ttk.Spinbox(row, width=3, textvariable=variable, from_=low, to=high, increment=1,
                           font=(self.font_family, -13), command=self._on_layout_change)
        spin.pack(side=tk.LEFT)
        for event in ('<Return>', '<FocusOut>'):
            spin.bind(event, lambda event: self._on_layout_change())
        self._label(row, 'mm', 12).pack(side=tk.LEFT, padx=(4, 0))
        return spin

    def _build_toolbar(self):
        panel = tk.Frame(self, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        panel.grid(row=1, column=0, sticky='ew', padx=16, pady=(14, 12))
        row = tk.Frame(panel, bg=CARD)
        row.pack(fill=tk.X, padx=16, pady=12)
        config = self.config_data
        self.var_layout_mode = tk.StringVar(value=i18n.t(LAYOUT_LABELS[config['layout_mode']]))
        self._label(row, '版式', 14, INK, True).pack(side=tk.LEFT, padx=(0, 10))
        self.layout_buttons = {}
        for (code, label), icon, short in zip(LAYOUT_LABELS.items(), ('vertical', 'horizontal', 'single'),
                                              ('Stacked', 'Side by side', 'Single')):
            button = ttk.Radiobutton(row, text=short if i18n.is_english() else i18n.t(label),
                                     value=i18n.t(label), variable=self.var_layout_mode,
                                     image=self.theme.icon(icon), compound=tk.LEFT, cursor='hand2',
                                     style='Layout.TRadiobutton', command=self._on_layout_change)
            self.layout_buttons[code] = button
            button.pack(side=tk.LEFT, padx=(0, 4))
        self._divider(row)
        self.var_paper = tk.StringVar(value=config['paper_size'])
        self._choice(row, '纸张', self.var_paper, PAPER_TYPES, 6, self._on_layout_change)
        tk.Frame(row, width=14, bg=CARD).pack(side=tk.LEFT)
        self.var_orientation = tk.StringVar(value=i18n.t(ORIENTATION_LABELS[config['orientation']]))
        self._choice(row, '方向', self.var_orientation, ORIENTATION_LABELS.values(),
                     10 if i18n.is_compact_layout() else 5, self._on_layout_change)
        self.var_margin = tk.StringVar(value='%g' % config['margin_mm'])
        self.var_gap = tk.StringVar(value='%g' % config['gap_mm'])
        self.spin_margin = self._number(row, '页边距', self.var_margin, 3, 20)
        self.spin_gap = self._number(row, '间距', self.var_gap, 0, 15)
        self.var_cut = tk.BooleanVar(value=config['cut_line'])
        self.var_footer = tk.BooleanVar(value=config['footer'])
        self.check_group = tk.Frame(panel, bg=CARD)
        self.cut_check = ttk.Checkbutton(self.check_group, text='裁剪虚线', variable=self.var_cut,
                                         style='Card.TCheckbutton', command=self._on_layout_change)
        self.cut_check.pack(side=tk.LEFT)
        ttk.Checkbutton(self.check_group, text='金额页脚', variable=self.var_footer,
                        style='Card.TCheckbutton', command=self._on_layout_change).pack(side=tk.LEFT, padx=(12, 0))
        # 窄窗口的复选框换行，避免英语标签被截断。
        def arrange_checks(event):
            wide = event.width >= row.winfo_reqwidth() + self.check_group.winfo_reqwidth() + 52
            if self.check_group.winfo_manager() == ('place' if wide else 'pack'):
                return
            if wide:
                self.check_group.pack_forget()
                self.check_group.place(relx=1, rely=0.5, x=-16, anchor='e')
            else:
                self.check_group.place_forget()
                self.check_group.pack(anchor='w', padx=16, pady=(0, 10))
        panel.bind('<Configure>', arrange_checks)

    def _build_main(self):
        self.paned = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        self.paned.grid(row=2, column=0, sticky='nsew', padx=16, pady=(0, 12))
        left = tk.Frame(self.paned, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        right = tk.Frame(self.paned, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        self.paned.add(left, weight=3)
        self.paned.add(right, weight=2)
        head = tk.Frame(left, bg=CARD)
        head.pack(fill=tk.X, padx=16, pady=(14, 10))
        self._label(head, '发票清单', 18, INK, True).pack(side=tk.LEFT)
        self.lbl_head_count = self._label(head, '共 0 张', 12, BLUE_DARK)
        self.lbl_head_count.pack(side=tk.LEFT, padx=10)
        self._button(head, '添加文件夹', self._on_add_folder, 'folder', 'TButton').pack(side=tk.RIGHT)
        self.btn_add = self._button(head, '添加发票', self._on_add_files, 'plus', 'Accent.TButton')
        self.btn_add.pack(side=tk.RIGHT, padx=(0, 8))

        sort = tk.Frame(left, bg=CARD)
        sort.pack(fill=tk.X, padx=16, pady=(0, 12))
        self.var_sort = tk.StringVar(value=i18n.t('自定义'))
        self.sort_combo = self._choice(sort, '排序', self.var_sort,
                                       ('自定义', '文件名', '开票日期', '金额', '发票号码', '发票类型'),
                                       12 if i18n.is_compact_layout() else 8, self._on_sort_change)
        self.sort_reverse = False
        self.btn_sort_dir = self._button(sort, '', self._toggle_sort_direction)
        self._update_sort_button()
        self.btn_sort_dir.pack(side=tk.LEFT, padx=4)
        edits = tk.Frame(sort, bg=CARD)
        edits.pack(side=tk.RIGHT)
        self.btn_up = self._button(edits, 'Up' if i18n.is_english() else '上移', lambda: self._move_selected(-1), 'up')
        self.btn_down = self._button(edits, 'Down' if i18n.is_english() else '下移', lambda: self._move_selected(1), 'down')
        self.btn_remove = self._button(edits, 'Remove' if i18n.is_english() else '批量移除', self._remove_selected, 'remove')
        self.btn_clear = self._button(edits, '清空', self._clear_all, 'trash', 'Danger.TButton')
        for button in (self.btn_up, self.btn_down, self.btn_remove, self.btn_clear):
            button.pack(side=tk.LEFT, padx=1)

        footer = tk.Frame(left, bg=CARD)
        footer.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=11)
        self.var_policy = tk.StringVar(value=i18n.t(POLICY_LABELS[self.config_data['dup_policy']]))
        self._choice(footer, '重复发票', self.var_policy, POLICY_LABELS.values(),
                     12 if i18n.is_compact_layout() else 8, self._on_policy_change)
        self._label(footer, '双击编辑 · Ctrl / Shift 多选', 12, SUBTLE).pack(side=tk.RIGHT)
        tk.Frame(left, height=1, bg=BORDER).pack(side=tk.BOTTOM, fill=tk.X)

        tree_wrap = tk.Frame(left, bg=CARD)
        tree_wrap.pack(fill=tk.BOTH, expand=True, padx=12)
        columns = ('idx', 'file', 'page', 'no', 'date', 'amount', 'status', 'action', 'category')
        self.tree = ttk.Treeview(tree_wrap, columns=columns, show='headings', selectmode='extended')
        specs = (
            ('idx', '#', 36, 'center'), ('file', '文件名', 146, 'w'), ('page', '页码', 54, 'center'),
            ('no', '发票号码', 168, 'w'), ('date', '开票日期', 94, 'center'),
            ('category', '发票类型', 104 if i18n.is_compact_layout() else 78, 'center'),
            ('amount', '金额（元）', 110, 'e'), ('status', '状态', 78, 'center'), ('action', '操作', 55, 'center'),
        )
        for key, title, width, anchor in specs:
            self.tree.heading(key, text=title, anchor=anchor)
            self.tree.column(key, width=width, anchor=anchor, minwidth=width,
                             stretch=key in ('file', 'no'))
        self.tree.tag_configure('dup', background=RED_SOFT, foreground=RED)
        self.tree.tag_configure('warn', background=AMBER_SOFT, foreground='#92400e')
        self.tree.tag_configure('odd', background='#f8faff', foreground=INK)
        self.tree.tag_configure('normal', background=CARD, foreground=INK)
        for axis, orient, grid in [('y', tk.VERTICAL, (0, 1, 'ns')), ('x', tk.HORIZONTAL, (1, 0, 'ew'))]:
            scroll = ttk.Scrollbar(tree_wrap, orient=orient, command=getattr(self.tree, axis + 'view'))
            scroll.grid(row=grid[0], column=grid[1], sticky=grid[2])
            self.tree.configure(**{axis + 'scrollcommand': self._scroll_if_needed(scroll)})
        self.tree.grid(row=0, column=0, sticky='nsew')
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)
        self.tree.bind('<Configure>', self._fit_list)
        self.tree.bind('<Double-1>', self._on_edit_invoice)
        self.tree.bind('<<TreeviewSelect>>', self._on_tree_select)
        self.tree.bind('<Delete>', lambda event: self._remove_selected())
        self.tree.bind('<Button-1>', self._on_tree_click)
        self.tree.bind('<Motion>', self._on_tree_motion)

        self.empty = tk.Frame(tree_wrap, bg=CARD)
        content = tk.Frame(self.empty, bg=CARD)
        content.place(relx=0.5, rely=0.5, anchor='center')
        art = self.theme.image('empty', empty_art())
        artwork = tk.Label(content, image=art, bg=CARD, bd=0)
        title = self._label(content, '添加发票开始合并', 17, INK, True)
        title.pack()
        self.lbl_empty_hint = self._label(
            content, '支持 PDF、图片、OFD、XML、ZIP，可多选或导入整个文件夹', 13
        )
        self.lbl_empty_hint.pack(pady=(6, 16))
        self._button(content, '选择发票文件', self._on_add_files, 'plus', 'Accent.TButton').pack()

        def size_empty_art(event):
            # 俄语/德语等较长提示自动换行，避免在窄窗口中被裁切。
            wraplength = max(220, event.width - 80)
            self.lbl_empty_hint.configure(wraplength=wraplength)
            title.configure(wraplength=wraplength)
            if event.height >= 242:
                artwork.pack(before=title, pady=(0, 8))
            else:
                artwork.pack_forget()
        self.empty.bind('<Configure>', size_empty_art)

        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(1, 10))
        self._tab_preview = tk.Frame(self.notebook, bg=CARD)
        self._tab_summary = tk.Frame(self.notebook, bg=CARD)
        self._tab_duplicates = tk.Frame(self.notebook, bg=CARD)
        self._tab_help = tk.Frame(self.notebook, bg=CARD)
        for tab, label in [(self._tab_preview, '打印预览'), (self._tab_summary, '分页汇总'),
                           (self._tab_duplicates, '重复检查'), (self._tab_help, '使用说明')]:
            self.notebook.add(tab, text=label)
        self.notebook.bind('<<NotebookTabChanged>>', self._on_tab_changed)
        self._build_preview_tab()
        self._build_summary_tab()
        self._build_duplicates_tab()
        self._build_help_tab()

    @staticmethod
    def _scroll_if_needed(scrollbar):
        def update(first, last):
            scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scrollbar.grid_remove()
            else:
                scrollbar.grid()
        return update

    def _build_preview_tab(self):
        tab = self._tab_preview
        bar = tk.Frame(tab, bg=CARD)
        bar.pack(fill=tk.X, padx=2, pady=8)
        self._button(bar, '刷新', self._show_preview, 'refresh').pack(side=tk.LEFT)
        self._divider(bar, 6)
        self._button(bar, '－', lambda: self._zoom_preview(-0.25)).pack(side=tk.LEFT)
        self.lbl_zoom = self._label(bar, '100%', 13, INK, width=5)
        self.lbl_zoom.pack(side=tk.LEFT)
        self._button(bar, '＋', lambda: self._zoom_preview(0.25)).pack(side=tk.LEFT)
        self._button(bar, '适应', self._zoom_fit, 'fit').pack(side=tk.LEFT)
        self.btn_next = self._button(bar, '❯', lambda: self._goto_page(1))
        self.btn_next.pack(side=tk.RIGHT)
        self.lbl_page_indicator = self._label(bar, '第 0 / 0 页', 13, INK, width=10)
        self.lbl_page_indicator.pack(side=tk.RIGHT)
        self.btn_prev = self._button(bar, '❮', lambda: self._goto_page(-1))
        self.btn_prev.pack(side=tk.RIGHT)

        canvas_wrap = tk.Frame(tab, bg=STAGE)
        canvas_wrap.pack(fill=tk.BOTH, expand=True, padx=2, pady=(0, 0))
        self.preview_canvas = tk.Canvas(
            canvas_wrap, bg=STAGE, highlightthickness=0, bd=0
        )
        self.preview_vbar = ttk.Scrollbar(
            canvas_wrap, orient=tk.VERTICAL, command=self.preview_canvas.yview
        )
        self.preview_hbar = ttk.Scrollbar(
            canvas_wrap, orient=tk.HORIZONTAL, command=self.preview_canvas.xview
        )
        self.preview_canvas.configure(
            yscrollcommand=self.preview_vbar.set,
            xscrollcommand=self.preview_hbar.set,
        )
        self.preview_canvas.grid(row=0, column=0, sticky="nsew")
        self.preview_vbar.grid(row=0, column=1, sticky="ns")
        self.preview_hbar.grid(row=1, column=0, sticky="ew")
        canvas_wrap.rowconfigure(0, weight=1)
        canvas_wrap.columnconfigure(0, weight=1)
        self.preview_canvas.bind("<Configure>", self._on_preview_resize)
        self.preview_canvas.bind("<MouseWheel>", self._on_preview_mousewheel)
        self.preview_canvas.bind("<ButtonPress-1>", self._on_preview_pan_start)
        self.preview_canvas.bind("<B1-Motion>", self._on_preview_pan_move)
        self.preview_canvas.bind("<ButtonRelease-1>", self._on_preview_pan_end)
        self.preview_canvas.configure(cursor="arrow")
        self._set_preview_scrollbars(False)


    def _build_summary_tab(self):
        tab = self._tab_summary
        tk.Label(
            tab,
            text="每张纸上的发票金额",
            font=(self.font_family, 10, "bold"),
            fg=INK,
            bg=CARD,
            anchor="w",
        ).pack(fill=tk.X, padx=10, pady=(10, 2))
        tk.Label(
            tab,
            text="按当前版式和清单顺序汇总每页金额。",
            font=(self.font_family, 8),
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(fill=tk.X, padx=10, pady=(0, 6))

        wrap = tk.Frame(tab, bg=CARD)
        wrap.pack(fill=tk.BOTH, expand=True, padx=8)
        columns = ("page", "top", "bottom", "amount", "cum")
        self.summary_tree = ttk.Treeview(
            wrap, columns=columns, show="headings", height=12
        )
        specs = (
            ("page", "纸张页", 58, "center"),
            ("top", "上半张发票（金额）", 170, "w"),
            ("bottom", "下半张发票（金额）", 170, "w"),
            ("amount", "本页金额", 100, "e"),
            ("cum", "累计金额", 100, "e"),
        )
        for key, title, width, anchor in specs:
            self.summary_tree.heading(key, text=title)
            self.summary_tree.column(key, width=width, anchor=anchor, stretch=False)
        scroll = ttk.Scrollbar(wrap, orient=tk.VERTICAL, command=self.summary_tree.yview)
        self.summary_tree.configure(yscrollcommand=scroll.set)
        self.summary_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.summary_tree.tag_configure("missing", foreground=AMBER)
        self.summary_tree.tag_configure(
            "row", font=(self.font_family, 9)
        )
        self.summary_tree.bind("<Configure>", self._on_summary_tree_configure)

        self.lbl_summary_footer = tk.Label(
            tab,
            text="",
            font=(self.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify=tk.LEFT,
            wraplength=420,
        )
        self.lbl_summary_footer.pack(fill=tk.X, padx=10, pady=(6, 10))

    def _build_duplicates_tab(self):
        tab = self._tab_duplicates
        self.lbl_dup_heading = tk.Label(
            tab,
            text="未发现重复发票",
            font=(self.font_family, 10, "bold"),
            fg=INK,
            bg=CARD,
            anchor="w",
        )
        self.lbl_dup_heading.pack(fill=tk.X, padx=10, pady=(10, 2))
        tk.Label(
            tab,
            text="判定规则：优先按发票号码，无号码时按页面内容指纹；已跳过的记录也会列在这里。",
            font=(self.font_family, 8),
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify=tk.LEFT,
            wraplength=430,
        ).pack(fill=tk.X, padx=10, pady=(0, 6))

        wrap = tk.Frame(tab, bg=CARD)
        wrap.pack(fill=tk.BOTH, expand=True, padx=8)
        columns = ("action", "no", "amount", "detail")
        self.dup_tree = ttk.Treeview(
            wrap, columns=columns, show="headings", height=12
        )
        specs = (
            ("action", "处理", 56, "center"),
            ("no", "发票号码", 120, "w"),
            ("amount", "金额", 80, "e"),
            ("detail", "来源 → 重复于", 180, "w"),
        )
        for key, title, width, anchor in specs:
            self.dup_tree.heading(key, text=title)
            self.dup_tree.column(key, width=width, anchor=anchor, stretch=False)
        scroll = ttk.Scrollbar(wrap, orient=tk.VERTICAL, command=self.dup_tree.yview)
        self.dup_tree.configure(yscrollcommand=scroll.set)
        self.dup_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.dup_tree.tag_configure("kept", background=RED_SOFT, foreground=RED)
        self.dup_tree.tag_configure("skipped", background=AMBER_SOFT, foreground="#92400e")
        self.dup_tree.bind("<Configure>", self._on_dup_tree_configure)
        self.dup_tree.bind("<<TreeviewSelect>>", self._on_dup_select)

        self.lbl_dup_footer = tk.Label(
            tab,
            text="",
            font=(self.font_family, 9),
            fg=MUTED,
            bg=CARD,
            anchor="w",
        )
        self.lbl_dup_footer.pack(fill=tk.X, padx=10, pady=(6, 10))

    def _build_help_tab(self):
        tab = self._tab_help
        text = tk.Text(
            tab,
            wrap=tk.WORD,
            bg=CARD,
            fg="#334155",
            relief=tk.FLAT,
            font=(self.font_family, 9),
            padx=12,
            pady=10,
            spacing1=2,
            spacing3=4,
            cursor="arrow",
        )
        scroll = ttk.Scrollbar(tab, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0), pady=8)
        scroll.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 8), pady=8)
        text.insert("1.0", i18n.help_text())
        text.configure(state=tk.DISABLED)

    def _build_summary_bar(self):
        bar = tk.Frame(self, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bar.grid(row=3, column=0, sticky='ew', padx=16, pady=(0, 8))
        inner = tk.Frame(bar, bg=CARD)
        inner.pack(fill=tk.X, padx=18, pady=14)

        def statistic(title, icon, color, tint):
            badge = self.theme.icon(icon, color, 42, tint)
            tk.Label(inner, image=badge, bg=CARD, bd=0).pack(side=tk.LEFT, padx=(0, 10))
            block = tk.Frame(inner, bg=CARD)
            block.pack(side=tk.LEFT)
            self._label(block, title, 12).pack(anchor='w')
            value = self._label(block, '', 22, INK, True)
            value.pack(anchor='w')
            return value

        self.lbl_total = statistic('合计金额（已识别）', 'cash', BLUE, BLUE_SOFT)
        self._divider(inner, 22)
        self.lbl_count = statistic('发票张数', 'list', '#4868cd', '#edf1ff')
        self._divider(inner, 22)
        self.lbl_pages = statistic('纸张张数', 'paper', '#7255ce', '#f1edff')
        self._divider(inner, 22)
        self.lbl_dups = statistic('重复发票', 'copy', '#128675', '#e4f7f2')
        detail = tk.Frame(inner, bg=CARD)
        detail.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(14, 0))
        self.lbl_missing = self._label(detail, '', 13, GREEN, True, anchor='e')
        self.lbl_missing.pack(fill=tk.X)
        self.lbl_page_detail = self._label(detail, '', 12, anchor='e')
        self.lbl_page_detail.pack(fill=tk.X, pady=(4, 0))
        def fit_details(event):
            for label in (self.lbl_page_detail, self.lbl_missing):
                label.configure(wraplength=max(160, event.width - 6), justify=tk.RIGHT)
        detail.bind('<Configure>', fit_details)

    def _build_status_bar(self):
        bar = tk.Frame(self, bg=BG)
        bar.grid(row=4, column=0, sticky='ew', padx=18, pady=(0, 8))
        tk.Label(bar, text='v' + APP_VERSION, font=(self.font_family, -12), fg=SUBTLE,
                 bg=BG).pack(side=tk.RIGHT)
        self.lbl_status = tk.Label(bar, text='', font=(self.font_family, -12), fg=MUTED, bg=BG, anchor='w')
        self.lbl_status.pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _set_initial_sash(self):
        try:
            self.update_idletasks()
            width = self.paned.winfo_width()
            if width < 200:
                self.after(150, self._set_initial_sash)
                return
            self.paned.sashpos(0, int(width * 0.59))
        except Exception:
            self.after(150, self._set_initial_sash)

    def _bind_shortcuts(self):
        self.bind("<Control-o>", lambda event: self._on_add_files())
        self.bind("<Control-O>", lambda event: self._on_add_folder())
        self.bind("<Control-e>", lambda event: self._on_export())
        self.bind("<Control-E>", lambda event: self._on_export())
        self.bind("<Control-p>", lambda event: self._on_print())
        self.bind("<Control-P>", lambda event: self._on_print())
        self.bind("<F5>", lambda event: self._show_preview())
        self.bind("<Control-Up>", lambda event: self._move_selected(-1))
        self.bind("<Control-Down>", lambda event: self._move_selected(1))

    def _install_excepthook(self):
        def handler(exc_type, exc_value, exc_tb):
            details = "".join(
                traceback.format_exception(exc_type, exc_value, exc_tb)
            )
            try:
                log_path = os.path.join(tempfile.gettempdir(), "发票合并打印助手_error.log")
                with open(log_path, "a", encoding="utf-8") as handle:
                    handle.write(details + "\n")
            except Exception:
                log_path = ""
            try:
                messagebox.showerror(
                    "程序出现异常",
                    "发生未预期的错误，已记录日志：\n%s\n\n%s"
                    % (log_path, details[-1200:]),
                    parent=self,
                )
            except Exception:
                pass

        sys.excepthook = handler

    # ------------------------------------------------------------------
    # 通用状态
    # ------------------------------------------------------------------

    def _set_status(self, text, kind="info"):
        colors = {"info": MUTED, "ok": GREEN, "warn": AMBER, "error": RED}
        self.lbl_status.configure(text=i18n.td(text), fg=colors.get(kind, MUTED))

    def _set_busy(self, busy, text=None):
        self.configure(cursor="watch" if busy else "")
        if text:
            self._set_status(text)
        try:
            self.update_idletasks()
        except Exception:
            pass

    def _orientation_code(self):
        label = self.var_orientation.get()
        return "landscape" if label in ("横向", i18n.t("横向")) else "portrait"

    def _layout_mode_code(self):
        label = self.var_layout_mode.get()
        for code, chinese in LAYOUT_LABELS.items():
            if label in (chinese, i18n.t(chinese)):
                return code
        return LAYOUT_TWO_VERTICAL

    def _per_page(self):
        return 1 if self._layout_mode_code() == LAYOUT_ONE_PER_PAGE else 2

    def _paper_name(self):
        value = self.var_paper.get()
        return value if value in PAPER_TYPES else "A4"

    def _layout_options(self):
        try:
            margin = float(self.var_margin.get())
        except (TypeError, ValueError):
            margin = 6.0
        try:
            gap = float(self.var_gap.get())
        except (TypeError, ValueError):
            gap = 4.0
        margin = min(max(margin, 3.0), 20.0)
        gap = min(max(gap, 0.0), 15.0)
        self.var_margin.set("%g" % margin)
        self.var_gap.set("%g" % gap)
        mode = self._layout_mode_code()
        return core.LayoutOptions(
            margin_mm=margin,
            gap_mm=gap,
            cut_line=bool(self.var_cut.get()),
            footer=bool(self.var_footer.get()),
            orientation=self._orientation_code(),
            arrangement=(
                "horizontal"
                if mode == LAYOUT_TWO_HORIZONTAL
                else "vertical"
            ),
            per_page=1 if mode == LAYOUT_ONE_PER_PAGE else 2,
            paper_size=self._paper_name(),
        ).validated()

    def _on_layout_change(self):
        try:
            self._layout_options()
        except Exception as exc:
            messagebox.showerror(
                i18n.t("版式设置无效"), str(exc), parent=self
            )
            return
        self._refresh_all()

    def _on_policy_change(self):
        policy = self._policy_code()
        self.config_data["dup_policy"] = policy
        self._set_status("重复发票处理方式已改为：%s" % self.var_policy.get())

    def _policy_code(self):
        label = self.var_policy.get()
        for code, chinese in POLICY_LABELS.items():
            if label == chinese or label == i18n.t(chinese):
                return code
        return DUP_POLICY_ASK

    def _show_about(self):
        dialog = AboutDialog(self)
        self.wait_window(dialog)

    def _startup_update_check(self):
        if updates.is_msix_packaged() or not updates.feed_url():
            return
        result_queue = queue.Queue()

        def worker():
            try:
                result_queue.put(updates.check_for_update(APP_VERSION))
            except Exception:
                result_queue.put(None)

        threading.Thread(target=worker, daemon=True).start()

        def poll():
            try:
                info = result_queue.get_nowait()
            except queue.Empty:
                self.after(100, poll)
                return
            if info is not None:
                self._notify_update(info)

        self.after(100, poll)

    def _notify_update(self, info):
        if not self.winfo_exists():
            return
        notes = info.notes or i18n.t("（无更新说明）")
        if messagebox.askyesno(
            i18n.t("发现新版本"),
            i18n.t("当前版本：v%s\n最新版本：v%s\n\n%s\n\n是否打开下载页面？")
            % (APP_VERSION, info.version, notes),
            parent=self,
        ):
            try:
                updates.open_url(info.url)
            except Exception:
                pass

    def _change_language(self, code):
        previous = self.config_data.get("language", i18n.LANGUAGE_AUTO)
        if code == previous:
            return
        target = i18n.detect_language() if code == i18n.LANGUAGE_AUTO else code
        if self.invoices and target != i18n.current_language():
            if not messagebox.askyesno(
                i18n.t("切换语言"),
                i18n.t("切换语言需要重启程序，当前清单不会保存。\n继续切换吗？"),
                parent=self,
            ):
                self.var_language.set(previous)
                return
        self.config_data["language"] = code
        save_config(self.config_data)
        if target == i18n.current_language():
            self.var_language.set(code)
            return
        self._restart_app()

    def _restart_app(self):
        """启动独立的新实例后再关闭当前窗口，避免 os.execl 继承旧解包目录。"""
        try:
            _spawn_relaunch()
        except Exception as exc:
            messagebox.showerror(
                i18n.t("切换语言"),
                i18n.t("自动重启失败，请手动关闭并重新打开程序。\n%s") % exc,
                parent=self,
            )
            return
        # 配置已保存，新实例只读取配置文件，不接管当前发票清单。
        self.destroy()

    def _is_preview_active(self):
        try:
            return self.notebook.select() == str(self._tab_preview)
        except Exception:
            return False

    # ------------------------------------------------------------------
    # 排序
    # ------------------------------------------------------------------

    def _sort_code(self):
        label = self.var_sort.get()
        mapping = (
            ("自定义", "custom"),
            ("文件名", "file"),
            ("开票日期", "date"),
            ("金额", "amount"),
            ("发票号码", "no"),
            ("发票类型", "category"),
        )
        for chinese, code in mapping:
            if label in (chinese, i18n.t(chinese)):
                return code
        return "custom"

    def _update_sort_button(self):
        direction = i18n.t("降序") if self.sort_reverse else i18n.t("升序")
        if i18n.is_english():
            direction = 'Desc' if self.sort_reverse else 'Asc'
        arrow = "↓" if self.sort_reverse else "↑"
        self.btn_sort_dir.configure(text="%s %s" % (direction, arrow))

    def _on_sort_change(self):
        self.sort_reverse = False
        self._update_sort_button()
        if self._sort_code() == "custom":
            self._set_status(
                i18n.t("已切换为自定义顺序，可用上移 / 下移调整。"), "info"
            )
            return
        self._apply_sort()

    def _toggle_sort_direction(self):
        if self._sort_code() == "custom":
            self.var_sort.set(i18n.t("文件名"))
        self.sort_reverse = not self.sort_reverse
        self._update_sort_button()
        self._apply_sort()

    def _apply_sort(self, refresh=True):
        code = self._sort_code()
        if code == "custom" or not self.invoices:
            return
        known = []
        missing = []
        for invoice in self.invoices:
            if code == "file":
                known.append((invoice.file_name.lower(), invoice))
            elif code == "category":
                if invoice.category == '未分类':
                    missing.append(invoice)
                else:
                    known.append((i18n.t(invoice.category), invoice))
            elif code == "date":
                if invoice.invoice_date:
                    known.append((invoice.invoice_date, invoice))
                else:
                    missing.append(invoice)
            elif code == "amount":
                if invoice.amount is not None:
                    known.append((invoice.amount, invoice))
                else:
                    missing.append(invoice)
            elif code == "no":
                if invoice.invoice_no:
                    known.append((invoice.invoice_no, invoice))
                else:
                    missing.append(invoice)
            else:
                known.append((invoice.file_name.lower(), invoice))
        known.sort(key=lambda item: item[0], reverse=self.sort_reverse)
        self.invoices = [item[1] for item in known] + missing
        if refresh:
            core.recompute_duplicates(self.invoices)
            self._refresh_all()
            self._set_status(
                i18n.t("已按 %s %s排序")
                % (
                    self.var_sort.get(),
                    i18n.t("降序") if self.sort_reverse else i18n.t("升序"),
                ),
                "ok",
            )

    # ------------------------------------------------------------------
    # 添加 / 移除 / 排序
    # ------------------------------------------------------------------

    def _on_add_files(self):
        initial = self.last_dir if os.path.isdir(self.last_dir) else None
        image_patterns = "*.jpg *.jpeg *.jfif *.png *.bmp *.tif *.tiff *.webp *.gif"
        all_patterns = (
            "*.pdf " + image_patterns + " *.ofd *.xml *.zip"
        )
        paths = filedialog.askopenfilenames(
            parent=self,
            title=i18n.t("选择发票文件（可多选）"),
            filetypes=(
                (i18n.t("发票文件"), all_patterns),
                (i18n.t("PDF 文件"), "*.pdf"),
                (i18n.t("图片发票文件"), image_patterns),
                (i18n.t("OFD 电子发票"), "*.ofd"),
                (i18n.t("XML 发票"), "*.xml"),
                (i18n.t("ZIP 压缩包"), "*.zip"),
                (i18n.t("所有文件"), "*.*"),
            ),
            initialdir=initial,
        )
        if paths:
            self.last_dir = os.path.dirname(paths[0])
            self._add_paths(list(paths))

    def _on_add_folder(self):
        initial = self.last_dir if os.path.isdir(self.last_dir) else None
        folder = filedialog.askdirectory(
            parent=self,
            title=i18n.t("选择包含发票文件的文件夹"),
            initialdir=initial,
        )
        if not folder:
            return
        try:
            names = [
                name
                for name in os.listdir(folder)
                if not name.startswith(".")
                and core.is_import_file(name)
                and os.path.isfile(os.path.join(folder, name))
            ]
        except OSError as exc:
            messagebox.showerror(i18n.t("无法读取文件夹"), str(exc), parent=self)
            return
        if not names:
            messagebox.showinfo(
                i18n.t("没有找到发票文件"),
                i18n.t("该文件夹中没有支持的发票文件（PDF、图片、OFD、XML、ZIP）。"),
                parent=self,
            )
            return
        names.sort(key=lambda item: item.lower())
        self.last_dir = folder
        self._add_paths([os.path.join(folder, name) for name in names])

    def _prompt_pdf_password(self, path, wrong=False, display=""):
        title = i18n.t("PDF 密码错误") if wrong else i18n.t("加密的 PDF")
        message = i18n.t("《%s》%s\n请输入打开密码：") % (
            display or os.path.basename(path),
            i18n.t("密码不正确，请重试。") if wrong else i18n.t("已加密。"),
        )
        return simpledialog.askstring(title, message, show="*", parent=self)

    def _add_paths(self, paths):
        if not paths:
            return
        # 先把 ZIP 展开成可读取的成员文件；展开失败的文件单独记入 errors。
        pending = []
        errors = []
        for raw_path in paths:
            if core.file_kind(raw_path) == "zip":
                try:
                    pending.extend(core.expand_archive(raw_path))
                except Exception as exc:
                    errors.append("%s：%s" % (os.path.basename(raw_path), exc))
            else:
                pending.append((raw_path, ""))
        new_invoices = []
        password_cache = {}
        for path, display_name in pending:
            shown = display_name or os.path.basename(path)
            password = password_cache.get(path, "")
            attempts = 0
            while True:
                try:
                    items = core.load_invoice(path, password or None)
                    password_cache[path] = password
                    if display_name:
                        for item in items:
                            item.set_archive_name(display_name)
                    new_invoices.extend(items)
                    break
                except core.PdfPasswordRequired:
                    attempts += 1
                    if attempts > 3:
                        errors.append("%s：已加密，超过密码尝试次数" % shown)
                        break
                    password = self._prompt_pdf_password(path, display=shown)
                    if password is None:
                        errors.append("%s：已跳过（未输入密码）" % shown)
                        break
                except core.PdfPasswordWrong:
                    attempts += 1
                    if attempts > 3:
                        errors.append("%s：密码错误，已跳过" % shown)
                        break
                    password = self._prompt_pdf_password(path, wrong=True, display=shown)
                    if password is None:
                        errors.append("%s：已跳过（密码错误）" % shown)
                        break
                except Exception as exc:
                    errors.append("%s：%s" % (shown, exc))
                    break

        if not new_invoices:
            detail = "\n".join(errors[:8]) if errors else "没有读取到任何发票。"
            messagebox.showwarning("没有添加发票", detail, parent=self)
            return

        matches = core.find_duplicate_matches(self.invoices, new_invoices)
        action = self._policy_code()

        if matches and action == "ask":
            dialog = DuplicateDialog(self, matches)
            self.wait_window(dialog)
            if dialog.result is None:
                self._set_status("已取消本次添加。", "warn")
                return
            action = dialog.result

        duplicate_map = {
            invoice.uid: (original, reason)
            for invoice, original, reason in matches
        }
        added = []
        skipped = []
        for invoice in new_invoices:
            duplicated = invoice.uid in duplicate_map
            if duplicated and action == "skip":
                original, reason = duplicate_map[invoice.uid]
                skipped.append(
                    {
                        "invoice": invoice,
                        "dup_invoice": original,
                        "dup_of": "%s %s" % (original.file_name, original.page_label),
                        "reason": reason,
                    }
                )
                continue
            added.append(invoice)

        self.invoices.extend(added)
        self.skipped_duplicates.extend(skipped)
        if self._sort_code() != "custom":
            self._apply_sort(refresh=False)
        core.recompute_duplicates(self.invoices)
        self._refresh_all()

        if added:
            first = added[0]
            try:
                self.tree.selection_set(str(first.uid))
                self.tree.focus(str(first.uid))
                self.tree.see(str(first.uid))
            except Exception:
                pass
        if self._tab_preview is not None and added:
            self.notebook.select(self._tab_preview)
        if added:
            self._show_preview()

        parts = ["已添加 %d 张发票" % len(added)]
        if skipped:
            parts.append("跳过 %d 张重复" % len(skipped))
        if self._per_page() == 2 and len(self.invoices) % 2 == 1 and added:
            parts.append("最后一张将单独占半页")
        self._set_status("；".join(parts) + "。", "ok" if added else "warn")

        if errors:
            messagebox.showwarning(
                "部分文件未能添加",
                "\n".join(errors[:10])
                + ("\n……" if len(errors) > 10 else ""),
                parent=self,
            )
        if not added and skipped:
            messagebox.showinfo(
                "全部为重复发票",
                "发现 %d 张重复发票，均已跳过。\n可在「重复检查」页查看明细。"
                % len(skipped),
                parent=self,
            )

    def _fit_list(self, event):
        # 窄窗口优先显示金额和操作，其他字段仍可通过横向滚动查看。
        compact = ('idx', 'file', 'category', 'amount', 'action', 'status', 'no', 'date', 'page')
        wide = ('idx', 'file', 'category', 'page', 'no', 'date', 'amount', 'status', 'action')
        display = compact if event.width < 850 else wide
        if tuple(self.tree['displaycolumns']) != display:
            self.tree.configure(displaycolumns=display)
            self.tree.xview_moveto(0)

    def _is_delete_cell(self, event):
        if self.tree.identify_region(event.x, event.y) != 'cell':
            return False
        column = self.tree.identify_column(event.x)
        return bool(column and self.tree.column(column, 'id') == 'action')

    def _on_tree_click(self, event):
        if not self._is_delete_cell(event):
            return
        row = self.tree.identify_row(event.y)
        if row:
            self._remove_single(row)
            return "break"

    def _on_tree_motion(self, event):
        cursor = 'hand2' if self._is_delete_cell(event) else ''
        if self.tree.cget('cursor') != cursor:
            self.tree.configure(cursor=cursor)

    def _remove_single(self, iid):
        invoice = self._invoice_by_uid(iid)
        if invoice is None:
            return
        self.invoices = [item for item in self.invoices if item.uid != invoice.uid]
        core.recompute_duplicates(self.invoices)
        self._refresh_all()
        self._set_status(
            i18n.t("已移除 %s（可重新添加恢复）") % invoice.file_name, "warn"
        )

    def _remove_selected(self):
        selection = [item for item in self.tree.selection() if item]
        if not selection:
            self._set_status(
                i18n.t("请先选择要移除的发票（可按住 Ctrl / Shift 多选）。"),
                "warn",
            )
            return
        if not messagebox.askyesno(
            i18n.t("移除发票"),
            i18n.t("确定从清单中移除选中的 %d 张发票吗？\n（只影响当前清单，不会删除原始文件）")
            % len(selection),
            parent=self,
        ):
            return
        uids = set()
        for iid in selection:
            try:
                uids.add(int(iid))
            except ValueError:
                pass
        self.invoices = [item for item in self.invoices if item.uid not in uids]
        core.recompute_duplicates(self.invoices)
        self._refresh_all()
        self._set_status(i18n.t("已移除 %d 张发票。") % len(selection), "warn")

    def _clear_all(self):
        if not self.invoices and not self.skipped_duplicates:
            return
        if not messagebox.askyesno(
            "清空清单",
            "确定清空当前清单吗？\n（只影响当前清单，不会删除原始文件）",
            parent=self,
        ):
            return
        self.invoices = []
        self.skipped_duplicates = []
        self.preview_index = 0
        self._refresh_all()
        self._set_status("清单已清空。")

    def _move_selected(self, delta):
        selection = self.tree.selection()
        if len(selection) != 1:
            self._set_status("请先选择一张发票再上移 / 下移。", "warn")
            return
        try:
            uid = int(selection[0])
        except ValueError:
            return
        index = None
        for position, invoice in enumerate(self.invoices):
            if invoice.uid == uid:
                index = position
                break
        if index is None:
            return
        target = index + delta
        if target < 0 or target >= len(self.invoices):
            return
        if self._sort_code() != "custom":
            self.var_sort.set(i18n.t("自定义"))
            self.sort_reverse = False
            self._update_sort_button()
        self.invoices[index], self.invoices[target] = (
            self.invoices[target],
            self.invoices[index],
        )
        core.recompute_duplicates(self.invoices)
        self._refresh_all()
        try:
            self.tree.selection_set(str(uid))
            self.tree.focus(str(uid))
            self.tree.see(str(uid))
        except Exception:
            pass
        self._set_status("已调整顺序，分页金额和预览已更新。", "ok")

    # ------------------------------------------------------------------
    # 编辑
    # ------------------------------------------------------------------

    def _on_edit_invoice(self, event):
        if self._is_delete_cell(event):
            return 'break'
        row = self.tree.identify_row(event.y)
        if not row:
            return
        invoice = self._invoice_by_uid(row)
        if invoice is None:
            return
        dialog = InvoiceEditDialog(self, invoice)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        invoice.category = dialog.result["category"]
        invoice.invoice_no = dialog.result["invoice_no"]
        invoice.invoice_date = dialog.result["invoice_date"]
        new_amount = dialog.result["amount"]
        if new_amount != invoice.amount:
            invoice.amount_manual = True
        invoice.amount = new_amount
        self._apply_sort(refresh=False)
        self._refresh_all()
        self._set_status(
            "已更新 %s 第 %d 页的信息。"
            % (invoice.file_name, invoice.page_index + 1),
            "ok",
        )

    def _invoice_by_uid(self, iid):
        try:
            uid = int(iid)
        except (TypeError, ValueError):
            return None
        for invoice in self.invoices:
            if invoice.uid == uid:
                return invoice
        return None

    # ------------------------------------------------------------------
    # 刷新界面
    # ------------------------------------------------------------------

    def _refresh_all(self):
        # 单张版式不使用间距和裁剪线，保留用户的双张偏好。
        for widget in (self.spin_gap, self.cut_check):
            widget.state(['disabled'] if self._per_page() == 1 else ['!disabled'])
        for widget in (self.btn_print, self.btn_export):
            widget.state(['!disabled'] if self.invoices else ['disabled'])
        self.btn_clear.state(['!disabled'] if self.invoices or self.skipped_duplicates else ['disabled'])
        if self.invoices:
            self.empty.place_forget()
        else:
            self.empty.place(x=0, y=0, relwidth=1, relheight=1)
        core.recompute_duplicates(self.invoices)
        self._refresh_tree()
        self._update_selection_actions()
        self._refresh_summary_bar()
        self._refresh_page_summary()
        self._refresh_duplicates()
        self._invalidate_preview(rebuild=False)
        if self._is_preview_active():
            self._schedule_preview()

    def _refresh_tree(self):
        selected = set(self.tree.selection())
        yview = self.tree.yview()
        for item in self.tree.get_children():
            self.tree.delete(item)
        for index, invoice in enumerate(self.invoices):
            status = self._status_text(invoice)
            if invoice.is_duplicate:
                tag = "dup"
            elif invoice.amount is None or invoice.warning:
                tag = "warn"
            elif index % 2 == 1:
                tag = "odd"
            else:
                tag = "normal"
            self.tree.insert(
                "",
                "end",
                iid=str(invoice.uid),
                values=(
                    index + 1,
                    invoice.file_name,
                    self._display_page_label(invoice),
                    invoice.display_no,
                    invoice.invoice_date or "—",
                    core.format_money(invoice.amount, empty=i18n.t("未识别")),
                    status,
                    i18n.t("删除"),
                    i18n.t(invoice.category),
                ),
                tags=(tag,),
            )
        for uid in selected:
            if self.tree.exists(uid):
                self.tree.selection_add(uid)
        try:
            self.tree.yview_moveto(yview[0])
        except Exception:
            pass
        self.lbl_head_count.configure(
            text=i18n.t("共 %d 张 · %d 页")
            % (
                len(self.invoices),
                (len(self.invoices) + self._per_page() - 1) // self._per_page()
                if self.invoices
                else 0,
            )
        )

    def _display_page_label(self, invoice):
        if invoice.page_count > 1:
            return i18n.t("第%d/%d页") % (invoice.page_index + 1, invoice.page_count)
        return i18n.t("第1页")

    def _status_text(self, invoice):
        parts = []
        if invoice.is_duplicate:
            parts.append(i18n.t("重复"))
        if invoice.amount is None:
            parts.append(i18n.t("待补金额"))
        if invoice.warning and "多张" in invoice.warning:
            parts.append(i18n.t("需核对"))
        if invoice.is_image_only:
            parts.append(i18n.t("图片发票"))
        elif invoice.source_format in ("ofd", "xml"):
            parts.append(invoice.format_label)
        return " · ".join(parts) if parts else i18n.t("正常")

    def _page_amount_text(self, total, missing_count, invoice_count):
        if invoice_count <= 0:
            return "—"
        if missing_count >= invoice_count:
            return i18n.t("未识别")
        text = core.format_money(total)
        if missing_count:
            text += i18n.t("（缺%d张）") % missing_count
        return text

    def _total_amount_text(self, total, missing_count, invoice_count):
        if invoice_count <= 0:
            return "¥0.00"
        if missing_count >= invoice_count:
            return i18n.t("未识别")
        text = core.format_money(total)
        if missing_count:
            text += i18n.t("（另有%d张未识别）") % missing_count
        return text

    def _refresh_summary_bar(self):
        stats = core.summarize(self.invoices, self._per_page())
        self.lbl_count.configure(text=i18n.t("%d 张") % stats.count)
        total_text = self._total_amount_text(
            stats.amount, stats.missing_amount_count, stats.count
        )
        self.lbl_total.configure(
            text=total_text, fg=AMBER if stats.missing_amount_count else BLUE
        )
        self.lbl_pages.configure(text=i18n.t("%d 张") % stats.page_count)
        self.lbl_total.configure(font=(self.font_family, -16 if len(total_text) > 15 else -22, 'bold'))

        skipped = len(self.skipped_duplicates)
        if stats.duplicate_count > 0:
            text = i18n.t("%d 张") % stats.duplicate_count
            if skipped:
                text += i18n.t(" · 拦截 %d") % skipped
            self.lbl_dups.configure(text=text, fg=RED)
        elif skipped:
            self.lbl_dups.configure(
                text=i18n.t("0 张 · 拦截 %d") % skipped, fg=AMBER
            )
        else:
            self.lbl_dups.configure(text=i18n.t("0 张"), fg=GREEN)

        if stats.missing_amount_count:
            self.lbl_missing.configure(
                text=i18n.t("有 %d 张发票金额未识别，未计入合计")
                % stats.missing_amount_count,
                fg=AMBER,
            )
        else:
            self.lbl_missing.configure(text=i18n.t("所有发票金额均已识别"), fg=GREEN)

        if not self.invoices:
            self.lbl_missing.configure(text=i18n.t('等待添加发票'), fg=MUTED)
            self.lbl_page_detail.configure(text=i18n.t('导入后自动汇总金额并检查重复'))
            return
        summaries = core.build_page_summaries(self.invoices, self._per_page())
        parts = []
        for summary in summaries[:3]:
            parts.append(
                i18n.t("第%d页 %s")
                % (
                    summary.number,
                    self._page_amount_text(
                        summary.page_total,
                        summary.missing_count,
                        len([item for item in (summary.top, summary.bottom) if item]),
                    ),
                )
            )
        if len(summaries) > 3:
            parts.append("…")
        self.lbl_page_detail.configure(
            text=i18n.t("每页金额：") + "  |  ".join(parts)
        )

    def _summary_invoice_text(self, invoice):
        """分页汇总里用较短名称，保证右侧金额列可见。"""
        if invoice is None:
            return "—"
        if invoice.invoice_no:
            label = "…" + invoice.invoice_no[-6:]
        else:
            label = os.path.splitext(invoice.file_name)[0]
            if len(label) > 8:
                label = label[:8] + "…"
        return "%s  %s" % (
            label,
            core.format_money(invoice.amount, empty=i18n.t("未识别")),
        )

    def _on_summary_tree_configure(self, event):
        width = event.width
        if width < 160:
            return
        page_width = 50
        amount_width = max(80, int(width * 0.18))
        cum_width = max(74, int(width * 0.15))
        name_width = max(58, (width - page_width - amount_width - cum_width - 4) // 2)
        self.summary_tree.column("page", width=page_width)
        self.summary_tree.column("top", width=name_width)
        self.summary_tree.column("bottom", width=name_width)
        self.summary_tree.column("amount", width=amount_width)
        self.summary_tree.column("cum", width=cum_width)

    def _on_dup_tree_configure(self, event):
        width = event.width
        if width < 160:
            return
        action_width = 56
        amount_width = max(74, int(width * 0.18))
        no_width = max(96, int(width * 0.28))
        detail_width = max(100, width - action_width - amount_width - no_width - 4)
        self.dup_tree.column("action", width=action_width)
        self.dup_tree.column("no", width=no_width)
        self.dup_tree.column("amount", width=amount_width)
        self.dup_tree.column("detail", width=detail_width)

    def _short_file_name(self, path, limit=12):
        name = os.path.basename(path)
        if len(name) > limit:
            name = name[:limit] + "…"
        return name

    def _short_invoice_no(self, invoice_no):
        if not invoice_no:
            return "无号码"
        if len(invoice_no) > 11:
            return "…" + invoice_no[-8:]
        return invoice_no

    def _on_dup_select(self, event=None):
        selection = self.dup_tree.selection()
        if not selection:
            return
        values = self.dup_tree.item(selection[0], "values")
        if not values:
            return
        self.lbl_dup_footer.configure(
            text="%s：%s ｜ 金额 %s ｜ %s"
            % (values[0], values[1], values[2], values[3])
        )

    def _update_summary_headings(self):
        mode = self._layout_mode_code()
        if mode == LAYOUT_ONE_PER_PAGE:
            top_title = i18n.t("发票（金额）")
            bottom_title = "—"
        elif mode == LAYOUT_TWO_HORIZONTAL:
            top_title = i18n.t("左侧发票（金额）")
            bottom_title = i18n.t("右侧发票（金额）")
        else:
            top_title = i18n.t("上半张发票（金额）")
            bottom_title = i18n.t("下半张发票（金额）")
        try:
            self.summary_tree.heading("top", text=top_title)
            self.summary_tree.heading("bottom", text=bottom_title)
        except Exception:
            pass

    def _refresh_page_summary(self):
        self._update_summary_headings()
        for item in self.summary_tree.get_children():
            self.summary_tree.delete(item)
        summaries = core.build_page_summaries(self.invoices, self._per_page())
        for summary in summaries:
            top_text = "—"
            bottom_text = "—"
            if summary.top is not None:
                top_text = self._summary_invoice_text(summary.top)
            if summary.bottom is not None:
                bottom_text = self._summary_invoice_text(summary.bottom)
            tag = "missing" if summary.missing_count else ""
            invoice_count = (1 if summary.top else 0) + (1 if summary.bottom else 0)
            tags = ("missing", "row") if tag else ("row",)
            self.summary_tree.insert(
                "",
                "end",
                values=(
                    i18n.t("第%d页") % summary.number,
                    top_text,
                    bottom_text,
                    self._page_amount_text(
                        summary.page_total,
                        summary.missing_count,
                        invoice_count,
                    ),
                    core.format_money(summary.cumulative),
                ),
                tags=tags,
            )
        if not summaries:
            self.lbl_summary_footer.configure(text=i18n.t("尚未添加发票。"))
            return
        total = core.summarize(self.invoices, self._per_page())
        footer = i18n.t("共 %d 页，合计 %s。") % (
            len(summaries),
            self._total_amount_text(
                total.amount, total.missing_amount_count, total.count
            ),
        )
        if total.missing_amount_count:
            footer += i18n.t(" 金额未识别的发票未计入合计，可双击补录。")
        self.lbl_summary_footer.configure(text=footer)

    def _refresh_duplicates(self):
        for item in self.dup_tree.get_children():
            self.dup_tree.delete(item)
        kept = [invoice for invoice in self.invoices if invoice.is_duplicate]
        kept_uids = set(invoice.uid for invoice in kept)
        by_uid = dict((invoice.uid, invoice) for invoice in self.invoices)
        rows = 0
        for invoice in kept:
            original = by_uid.get(invoice.duplicate_of)
            target = (
                self._short_invoice_no(original.invoice_no)
                if original is not None
                else self._short_file_name(invoice.duplicate_of_text, 10)
            )
            self.dup_tree.insert(
                "",
                "end",
                values=(
                    i18n.t("已保留"),
                    self._short_invoice_no(invoice.invoice_no),
                    core.format_money(invoice.amount, empty=i18n.t("未识别")),
                    "%s → %s"
                    % (self._short_file_name(invoice.file_name, 10), target),
                ),
                tags=("kept",),
            )
            rows += 1
        for record in self.skipped_duplicates:
            invoice = record["invoice"]
            if invoice.uid in kept_uids:
                continue
            original = record.get("dup_invoice")
            target = (
                self._short_invoice_no(original.invoice_no)
                if original is not None
                else self._short_file_name(record.get("dup_of", ""), 10)
            )
            self.dup_tree.insert(
                "",
                "end",
                values=(
                    i18n.t("已跳过"),
                    self._short_invoice_no(invoice.invoice_no),
                    core.format_money(invoice.amount, empty=i18n.t("未识别")),
                    "%s → %s"
                    % (self._short_file_name(invoice.file_name, 10), target),
                ),
                tags=("skipped",),
            )
            rows += 1

        if kept:
            heading = i18n.t("发现 %d 张重复发票（已保留并标红）") % len(kept)
            color = RED
        elif self.skipped_duplicates:
            heading = i18n.t("本次已拦截 %d 张重复发票") % len(
                self.skipped_duplicates
            )
            color = AMBER
        else:
            heading = i18n.t("未发现重复发票")
            color = GREEN
        self.lbl_dup_heading.configure(text=heading, fg=color)

        if rows:
            footer = i18n.t(
                "红色 = 已保留（会计入合计），橙色 = 已跳过（不计入合计）。"
            )
        else:
            footer = i18n.t("添加发票时自动检查，发现重复时默认询问。")
        self.lbl_dup_footer.configure(text=footer)

        self._tab_duplicates_title = (
            i18n.t("重复检查（%d）") % rows if rows else i18n.t("重复检查")
        )
        try:
            self.notebook.tab(self._tab_duplicates, text=self._tab_duplicates_title)
        except Exception:
            pass

    def _update_selection_actions(self):
        selected = self.tree.selection()
        index = self.tree.index(selected[0]) if len(selected) == 1 else -1
        self.btn_up.state(['!disabled'] if index > 0 else ['disabled'])
        self.btn_down.state(['!disabled'] if 0 <= index < len(self.invoices) - 1 else ['disabled'])
        self.btn_remove.state(['!disabled'] if selected else ['disabled'])

    def _on_tree_select(self, event=None):
        self._update_selection_actions()
        selection = self.tree.selection()
        if len(selection) != 1:
            return
        invoice = self._invoice_by_uid(selection[0])
        if invoice is None:
            return
        text = "%s ｜ %s ｜ %s ｜ %s %s" % (
            invoice.file_name,
            self._display_page_label(invoice),
            invoice.invoice_no or i18n.t("未识别发票号码"),
            i18n.t("金额"),
            core.format_money(invoice.amount, empty=i18n.t("未识别")),
        )
        if invoice.is_duplicate:
            text += i18n.t(" ｜ 与 %s 重复（%s）") % (
                invoice.duplicate_of_text,
                i18n.t(invoice.duplicate_reason),
            )
        if invoice.warning:
            text += i18n.t(" ｜ 提示：%s") % i18n.t(invoice.warning)
        text += " ｜ %s" % i18n.t(invoice.category)
        text += i18n.t(" ｜ 格式：%s") % i18n.t(invoice.format_label)
        text += " ｜ %s" % invoice.source_label
        self._set_status(text)

    # ------------------------------------------------------------------
    # 预览
    # ------------------------------------------------------------------

    def _show_preview(self):
        if not self.invoices:
            self.notebook.select(self._tab_preview)
            self._close_preview()
            self.preview_canvas.delete("all")
            self.preview_canvas.configure(scrollregion=(0, 0, 1, 1), cursor="arrow")
            self._set_preview_scrollbars(False)
            self.lbl_page_indicator.configure(text=i18n.t("第 0 / 0 页"))
            self.btn_prev.state(["disabled"])
            self.btn_next.state(["disabled"])
            self._draw_empty_preview()
            self._set_status("请先添加发票，再生成预览。", "warn")
            return
        if self._preview_job is not None:
            try:
                self.after_cancel(self._preview_job)
            except Exception:
                pass
            self._preview_job = None
        # 先丢弃旧预览，再切换/刷新，确保按当前清单和版式重新合成。
        self._close_preview()
        self.notebook.select(self._tab_preview)
        self._schedule_preview()
        self._set_status("正在刷新预览…")

    def _on_tab_changed(self, event=None):
        if self._is_preview_active():
            self._build_preview()

    def _schedule_preview(self):
        if self._preview_job is not None:
            try:
                self.after_cancel(self._preview_job)
            except Exception:
                pass
        self._preview_job = self.after(160, self._run_scheduled_preview)

    def _run_scheduled_preview(self):
        self._preview_job = None
        if self._is_preview_active():
            self._build_preview()

    def _invalidate_preview(self, rebuild=True):
        self._close_preview()
        if rebuild and self._is_preview_active() and self.invoices:
            self._schedule_preview()

    def _close_preview(self):
        if self.preview_composite is not None:
            try:
                self.preview_composite.close()
            except Exception:
                pass
        self.preview_composite = None
        self.preview_base = None
        self._preview_photo = None

    def _build_preview(self, force=False):
        if not self._is_preview_active():
            return
        if not self.invoices:
            self._close_preview()
            self.preview_canvas.delete("all")
            self.preview_canvas.configure(scrollregion=(0, 0, 1, 1), cursor="arrow")
            self._set_preview_scrollbars(False)
            self.lbl_page_indicator.configure(text=i18n.t("第 0 / 0 页"))
            self.btn_prev.state(["disabled"])
            self.btn_next.state(["disabled"])
            self.preview_zoom = 1.0
            self._update_zoom_label()
            self._draw_empty_preview()
            return
        if self.preview_composite is not None and not force:
            self._render_preview_page()
            return
        self._close_preview()
        self._set_busy(True, "正在生成预览…")
        try:
            options = self._layout_options()
            composite = core.compose_pdf(self.invoices, options)
        except Exception as exc:
            self._set_busy(False)
            self.preview_canvas.delete("all")
            self._set_status("预览生成失败：%s" % exc, "error")
            return
        self._set_busy(False)
        self.preview_composite = composite
        self._preview_options = options
        if composite.page_count <= 0:
            self.preview_canvas.delete("all")
            return
        self.preview_index = min(self.preview_index, composite.page_count - 1)
        self._render_preview_page()
        self._set_status("已生成预览：共 %d 页。" % composite.page_count, "ok")

    def _render_preview_page(self):
        if self.preview_composite is None:
            return
        total = self.preview_composite.page_count
        if total <= 0:
            return
        self.preview_index = max(0, min(self.preview_index, total - 1))
        try:
            page = self.preview_composite.document.load_page(self.preview_index)
            pixmap = page.get_pixmap(dpi=150, alpha=False)
            image = Image.frombytes(
                "RGB", (pixmap.width, pixmap.height), pixmap.samples
            )
        except Exception as exc:
            self._set_status("预览渲染失败：%s" % exc, "error")
            return
        self.preview_base = image
        self.lbl_page_indicator.configure(
            text=i18n.t("第 %d / %d 页") % (self.preview_index + 1, total)
        )
        self.btn_prev.state(["!disabled"] if self.preview_index > 0 else ["disabled"])
        self.btn_next.state(
            ["!disabled"] if self.preview_index < total - 1 else ["disabled"]
        )
        self._redraw_preview(center=True)

    def _goto_page(self, delta):
        if self.preview_composite is None:
            self._build_preview()
            return
        total = self.preview_composite.page_count
        new_index = self.preview_index + delta
        if 0 <= new_index < total:
            self.preview_index = new_index
            self._render_preview_page()

    def _on_preview_resize(self, event):
        if self._resize_job is not None:
            try:
                self.after_cancel(self._resize_job)
            except Exception:
                pass
        self._resize_job = self.after(120, self._redraw_preview)

    def _set_preview_scrollbars(self, active):
        if active:
            if not self.preview_vbar.winfo_manager():
                self.preview_vbar.grid()
            if not self.preview_hbar.winfo_manager():
                self.preview_hbar.grid()
        else:
            if self.preview_vbar.winfo_manager():
                self.preview_vbar.grid_remove()
            if self.preview_hbar.winfo_manager():
                self.preview_hbar.grid_remove()

    def _update_zoom_label(self):
        self.lbl_zoom.configure(text="%d%%" % int(round(self.preview_zoom * 100)))

    def _zoom_preview(self, delta):
        if self.preview_base is None:
            return
        new_zoom = min(4.0, max(1.0, self.preview_zoom + delta))
        if abs(new_zoom - self.preview_zoom) < 0.001:
            return
        self.preview_zoom = new_zoom
        self._update_zoom_label()
        self._redraw_preview(center=True)

    def _zoom_fit(self):
        self.preview_zoom = 1.0
        self._update_zoom_label()
        self._redraw_preview(center=True)

    def _on_preview_mousewheel(self, event):
        if event.state & 0x0004:  # Ctrl + 滚轮：缩放
            self._zoom_preview(0.25 if event.delta > 0 else -0.25)
            return "break"
        if self.preview_zoom <= 1.001:
            return "break"
        steps = max(1, abs(int(event.delta)) // 120)
        if event.state & 0x0001:  # Shift + 滚轮：横向滚动
            self.preview_canvas.xview_scroll(-steps if event.delta > 0 else steps, "units")
        else:
            self.preview_canvas.yview_scroll(-steps if event.delta > 0 else steps, "units")
        return "break"

    def _on_preview_pan_start(self, event):
        if self.preview_zoom <= 1.001:
            return
        self._preview_pan = (event.x, event.y)
        self.preview_canvas.scan_mark(event.x, event.y)

    def _on_preview_pan_move(self, event):
        if self._preview_pan is None:
            return
        self.preview_canvas.scan_dragto(event.x, event.y, gain=1)

    def _on_preview_pan_end(self, event):
        self._preview_pan = None

    def _draw_empty_preview(self):
        # 使用与合并器相同的纸张比例，不向实际 PDF 写入占位图。
        canvas = self.preview_canvas
        canvas.delete('all')
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 100 or height < 100:
            return
        paper = core.LayoutOptions(paper_size=self._paper_name(), orientation=self._orientation_code())
        pw, ph = paper.page_size()
        scale = min((width - 48) / pw, (height - 40) / ph)
        w, h = int(pw * scale), int(ph * scale)
        x, y = (width - w) // 2, (height - h) // 2
        self._paper_shadow(x, y, w, h)
        across = self._layout_mode_code() == LAYOUT_TWO_HORIZONTAL
        slots = self._per_page()
        dx, dy = (w / slots, h) if across else (w, h / slots)
        for index in range(slots):
            x0 = x + (index * dx if across else 0)
            y0 = y + (0 if across else index * dy)
            canvas.create_rectangle(x0 + 10, y0 + 10, x0 + dx - 10, y0 + dy - 10,
                                    fill='#f8faff', outline='#c6d4e9', dash=(5, 4), tags='slot')
            canvas.create_text(x0 + dx / 2, y0 + dy / 2, text=i18n.t('发票 %d') % (index + 1),
                               fill=SUBTLE, font=(self.font_family, -13))

    def _paper_shadow(self, x, y, width, height):
        for offset, color in ((4, '#e2e8f2'), (2, '#d7dfeb'), (0, CARD)):
            self.preview_canvas.create_rectangle(x - 1 + offset, y - 1 + offset,
                x + width + 1 + offset, y + height + 1 + offset, fill=color,
                outline=color if offset else '#cbd5e3')

    def _redraw_preview(self, center=False):
        self._resize_job = None
        if not self.invoices:
            self._draw_empty_preview()
            return
        if self.preview_base is None:
            return
        canvas = self.preview_canvas
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width < 20 or height < 20:
            return
        margin = 14
        fit_scale = min(
            (width - 2 * margin) / float(self.preview_base.width),
            (height - 2 * margin) / float(self.preview_base.height),
        )
        fit_scale = max(0.02, fit_scale)
        scale = fit_scale * self.preview_zoom
        new_size = (
            max(1, int(self.preview_base.width * scale)),
            max(1, int(self.preview_base.height * scale)),
        )
        try:
            resample = getattr(Image, "Resampling", Image).LANCZOS
        except Exception:
            resample = Image.LANCZOS
        resized = self.preview_base.resize(new_size, resample)
        self._preview_photo = ImageTk.PhotoImage(resized)

        old_x = canvas.xview()[0]
        old_y = canvas.yview()[0]
        canvas.delete("all")

        image_w, image_h = new_size
        active = False
        if self.preview_zoom <= 1.001:
            x0 = (width - image_w) // 2
            y0 = (height - image_h) // 2
            canvas.configure(scrollregion=(0, 0, width, height))
            canvas.xview_moveto(0)
            canvas.yview_moveto(0)
        else:
            pad = 12
            content_w = image_w + 2 * pad
            content_h = image_h + 2 * pad
            active = content_w > width + 1 or content_h > height + 1
            x0 = pad
            y0 = pad
            scroll_w = max(content_w, width)
            scroll_h = max(content_h, height)
            canvas.configure(scrollregion=(0, 0, scroll_w, scroll_h))
            if center:
                if scroll_w > width:
                    canvas.xview_moveto(
                        max(0.0, (content_w - width) / 2.0) / float(scroll_w)
                    )
                else:
                    canvas.xview_moveto(0)
                if scroll_h > height:
                    canvas.yview_moveto(
                        max(0.0, (content_h - height) / 2.0) / float(scroll_h)
                    )
                else:
                    canvas.yview_moveto(0)
            elif active:
                canvas.xview_moveto(old_x)
                canvas.yview_moveto(old_y)
            else:
                canvas.xview_moveto(0)
                canvas.yview_moveto(0)

        self._set_preview_scrollbars(active)
        canvas.configure(cursor="fleur" if active else "arrow")
        self._paper_shadow(x0, y0, image_w, image_h)
        canvas.create_image(x0, y0, image=self._preview_photo, anchor=tk.NW)

    # ------------------------------------------------------------------
    # 导出 / 打印
    # ------------------------------------------------------------------

    def _confirm_before_output(self):
        if not self.invoices:
            messagebox.showwarning("没有发票", "请先添加发票。", parent=self)
            return False
        stats = core.summarize(self.invoices, self._per_page())
        if stats.duplicate_count:
            if not messagebox.askyesno(
                "清单中有重复发票",
                "当前清单中有 %d 张重复发票（已标红）。\n仍要继续生成吗？"
                % stats.duplicate_count,
                parent=self,
            ):
                return False
        if stats.missing_amount_count:
            if not messagebox.askyesno(
                "有金额未识别",
                "有 %d 张发票未识别到金额，这部分不会计入合计和页脚金额。\n"
                "可先双击补录；也可以继续生成。\n\n仍要继续吗？"
                % stats.missing_amount_count,
                parent=self,
            ):
                return False
        return True

    def _on_export(self):
        if not self._confirm_before_output():
            return
        default_name = "发票合并_%s.pdf" % datetime.datetime.now().strftime("%Y%m%d_%H%M")
        initial_dir = self.last_dir if os.path.isdir(self.last_dir) else None
        path = filedialog.asksaveasfilename(
            parent=self,
            title=i18n.t("导出合并后的 PDF"),
            defaultextension=".pdf",
            initialfile=default_name,
            initialdir=initial_dir,
            filetypes=((i18n.t("PDF 文件"), "*.pdf"),),
        )
        if not path:
            return
        self._set_busy(True, "正在生成合并 PDF…")
        try:
            pages = core.save_merged(self.invoices, path, self._layout_options())
        except Exception as exc:
            self._set_busy(False)
            messagebox.showerror("导出失败", i18n.t(str(exc)), parent=self)
            self._set_status("导出失败：%s" % i18n.t(str(exc)), "error")
            return
        self._set_busy(False)
        self.last_dir = os.path.dirname(path)
        stats = core.summarize(self.invoices, self._per_page())
        detail = "已生成 %d 页 PDF：\n%s\n\n发票 %d 张，合计 %s" % (
            pages,
            path,
            stats.count,
            core.format_total_amount(stats.amount, stats.missing_amount_count, stats.count),
        )
        self._set_status("已导出：%s" % path, "ok")
        if messagebox.askyesno(
            "导出成功", detail + "\n\n是否立即打开该 PDF？", parent=self
        ):
            self._open_path(path)

    def _on_print(self):
        if self._printing or not self._confirm_before_output():
            return
        total_pages = (
            (len(self.invoices) + self._per_page() - 1) // self._per_page()
            if self.invoices
            else 0
        )
        current_page = min(self.preview_index, total_pages - 1) if total_pages else 0
        if not WIN_PRINT_AVAILABLE:
            self._print_via_shell()
            return
        dialog = PrintSettingsDialog(
            self, total_pages, current_page, self.last_printer, self._paper_name()
        )
        self.wait_window(dialog)
        if dialog.result is None:
            return
        self.last_printer = dialog.result["printer"]
        self.config_data['print_grayscale'] = dialog.result['grayscale']
        self.config_data['print_fast'] = dialog.result['dpi'] == 200
        self._print_direct(dialog.result)

    @staticmethod
    def _create_printer_dc(printer, orientation, paper_size="A4", grayscale=False):
        """创建与版式方向、纸张类型一致的打印机 DC。"""
        try:
            hprinter = win32print.OpenPrinter(printer)
            try:
                info = win32print.GetPrinter(hprinter, 2)
                devmode = info["pDevMode"]
                devmode.Orientation = (
                    win32con.DMORIENT_LANDSCAPE
                    if orientation == "landscape"
                    else win32con.DMORIENT_PORTRAIT
                )
                devmode.Fields |= win32con.DM_ORIENTATION
                # 逐份打印由程序控制；只修改本次任务的 DEVMODE，不改系统默认值。
                devmode.Copies = 1
                devmode.Fields |= win32con.DM_COPIES
                if grayscale:
                    devmode.Color = win32con.DMCOLOR_MONOCHROME
                    devmode.Fields |= win32con.DM_COLOR
                paper_code = PAPER_DEVMODE.get(paper_size)
                if paper_code is not None:
                    devmode.PaperSize = paper_code
                    devmode.Fields |= getattr(win32con, "DM_PAPERSIZE", 2)
                hdc = win32gui.CreateDC("WINSPOOL", printer, devmode)
                return win32ui.CreateDCFromHandle(hdc)
            finally:
                win32print.ClosePrinter(hprinter)
        except Exception:
            dc = win32ui.CreateDC()
            dc.CreatePrinterDC(printer)
            return dc

    def _run_print_job(self, settings, options, document, indices):
        """Tk 和 PyMuPDF 留在主线程；驱动和阻塞的网络打印请求在后台执行。"""
        window = tk.Toplevel(self)
        window.title(i18n.t('打印'))
        window.transient(self)
        window.configure(bg=CARD)
        window.resizable(False, False)
        label = tk.Label(window, text=i18n.td('正在准备打印…'), bg=CARD, fg=INK,
                         font=(self.font_family, 11))
        label.pack(pady=(20, 10), padx=18)
        bar = ttk.Progressbar(window, length=368, maximum=len(indices) * settings['copies'])
        bar.pack(fill=tk.X, padx=20)
        cancelled = threading.Event()
        messages = queue.Queue()
        result = Future()
        create_dc = self._create_printer_dc

        def cancel():
            cancelled.set()
            stop.state(['disabled'])
            label.configure(text=i18n.t('正在取消…'))

        stop = ttk.Button(window, text=i18n.t('取 消'), command=cancel)
        stop.pack(pady=14)
        window.protocol('WM_DELETE_WINDOW', cancel)
        window.bind('<Escape>', lambda event: cancel())
        window.update_idletasks()
        center_window(window, self, max(420, window.winfo_reqwidth()), max(148, window.winfo_reqheight()))
        window.grab_set()
        stop.focus_set()

        def request_image(index):
            reply = Future()
            messages.put(('render', (index, reply)))
            return reply.result()

        def progress(*values):
            messages.put(('progress', values))

        def worker():
            try:
                dc = create_dc(settings['printer'], options.orientation, options.paper_size,
                               settings['grayscale'])
                try:
                    spool_pages(dc, indices, settings['copies'], request_image, progress, cancelled)
                finally:
                    # 清理失败不等于作业失败，避免提示用户重复打印已发送的内容。
                    try:
                        dc.DeleteDC()
                    except Exception:
                        pass
            except Exception as exc:
                result.set_exception(exc)
            else:
                result.set_result(None)

        def poll():
            if result.done():
                window.destroy()
                return
            try:
                kind, values = messages.get_nowait()
            except queue.Empty:
                window.after(12, poll)
                return
            if kind == 'render':
                index, reply = values
                try:
                    if cancelled.is_set():
                        raise PrintCancelled()
                    reply.set_result(render_print_image(document.load_page(index), settings['dpi'],
                                                        settings['grayscale']))
                except Exception as exc:
                    reply.set_exception(exc)
            elif not cancelled.is_set():
                text = '正在打印：第 %d / %d 张（第 %d 份）…' % values
                label.configure(text=i18n.td(text))
                bar.configure(value=values[0])
                self._set_status(text)
            window.after(1, poll)

        try:
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            window.destroy()
            raise
        window.after(1, poll)
        self.wait_window(window)
        result.result()

    def _print_direct(self, settings):
        printer, copies, page_indices = settings['printer'], settings['copies'], settings['pages']
        if not page_indices or self._printing:
            return
        options = self._layout_options()
        owned = None
        error = None
        self._printing = True
        pending_preview = self._preview_job is not None
        if pending_preview:
            self.after_cancel(self._preview_job)
            self._preview_job = None
        self._set_busy(True, "正在准备打印…")
        try:
            # 预览失效时只合成所选页，绝不关闭主界面仍在使用的预览文档。
            if self.preview_composite is not None and self._preview_options == options:
                self._run_print_job(settings, options, self.preview_composite.document, page_indices)
            else:
                owned = core.compose_pdf(self.invoices, options, page_indices=page_indices)
                self._run_print_job(settings, options, owned.document, list(range(owned.page_count)))
        except PrintCancelled:
            self._set_status(i18n.t('已取消打印'), 'warn')
            return
        except Exception as exc:
            error = exc
        finally:
            if owned is not None:
                owned.close()
            self._printing = False
            self._set_busy(False)
            if pending_preview and self._is_preview_active():
                self._schedule_preview()

        if error is not None:
            self._set_status("打印失败：%s" % error, "error")
            if messagebox.askyesno(
                "直接打印失败",
                "调用打印机失败：\n%s\n\n是否改为生成临时 PDF，并用系统默认 PDF 程序打开后手动打印？"
                % error,
                parent=self,
            ):
                self._print_via_shell(settings)
            return

        selected = [inv for i in page_indices for inv in
                    self.invoices[i * options.per_page:(i + 1) * options.per_page]]
        stats = core.summarize(selected, options.per_page)
        detail = (
            i18n.t("打印机：%s\n打印页：%s（共 %d 页）\n份数：%d\n发票：%d 张，合计 %s")
            % (
                printer,
                format_page_indices(page_indices),
                len(page_indices),
                copies,
                stats.count,
                self._total_amount_text(
                    stats.amount, stats.missing_amount_count, stats.count
                ),
            )
        )
        self._set_status("已发送到打印机：%s" % printer, "ok")
        messagebox.showinfo(i18n.t("已发送打印"), detail, parent=self)

    def _print_via_shell(self, settings=None):
        """没有 pywin32 或直接打印失败时，生成临时 PDF 交给系统打印。"""
        temp_dir = os.path.join(tempfile.gettempdir(), "发票合并打印")
        try:
            os.makedirs(temp_dir, exist_ok=True)
        except OSError:
            temp_dir = tempfile.gettempdir()
        path = os.path.join(
            temp_dir,
            "发票合并_%s.pdf" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f"),
        )
        self._set_busy(True, "正在生成打印文件…")
        try:
            if settings is None:
                core.save_merged(self.invoices, path, self._layout_options())
            else:
                save_print_copy(self.invoices, self._layout_options(), settings, path)
            # 只打开阅读器，防止直接打印失败后意外把全部页发到默认打印机。
            os.startfile(path)
        except Exception as exc:
            messagebox.showerror("打印文件生成失败", str(exc), parent=self)
            return
        finally:
            self._set_busy(False)
        messagebox.showwarning(
            "请手动打印",
            "已生成打印文件并打开：\n%s\n\n请在 PDF 阅读器中按 Ctrl+P 打印。\n"
            "打印设置：纸张与方向按主界面设置，单面。" % path,
            parent=self,
        )
        self._set_status("打印文件：%s（请手动 Ctrl+P）" % path, "warn")

    def _open_path(self, path):
        try:
            os.startfile(path)
        except Exception as exc:
            messagebox.showerror("无法打开文件", str(exc), parent=self)

    # ------------------------------------------------------------------
    # 关闭
    # ------------------------------------------------------------------

    def _on_close(self):
        if self._printing:
            return
        try:
            self.config_data["margin_mm"] = float(self.var_margin.get())
            self.config_data["gap_mm"] = float(self.var_gap.get())
            self.config_data["cut_line"] = bool(self.var_cut.get())
            self.config_data["footer"] = bool(self.var_footer.get())
            self.config_data["dup_policy"] = self._policy_code()
            self.config_data["last_dir"] = self.last_dir
            self.config_data["orientation"] = self._orientation_code()
            self.config_data["layout_mode"] = self._layout_mode_code()
            self.config_data["paper_size"] = self._paper_name()
        except Exception:
            pass
        save_config(self.config_data)
        self._close_preview()
        self.destroy()


def main():
    app = InvoiceApp()
    # 支持把发票文件（PDF/图片/OFD/XML/ZIP）拖到 exe 图标上，或命令行传入路径直接打开。
    import_args = []
    for argument in sys.argv[1:]:
        if core.is_import_file(argument) and os.path.isfile(argument):
            import_args.append(argument)
    if import_args:
        app.after(400, lambda: app._add_paths(import_args))
    app.mainloop()


if __name__ == "__main__":
    main()
