# -*- coding: utf-8 -*-
"""
发票合并打印助手 —— 核心逻辑

功能：
  * 读取 PDF 发票，自动识别发票号码 / 开票日期 / 价税合计金额
  * 重复发票检测（优先按发票号码，无号码时按页面内容指纹）
  * 两张发票上下排列合并到一张 A4，可选裁剪虚线和页脚金额
  * 汇总总金额、每张 A4 纸的发票金额、分页明细

本模块不依赖任何 GUI，方便单元测试与后续扩展。
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from itertools import count
from typing import Dict, List, Optional, Sequence, Tuple

import fitz  # PyMuPDF


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

MM = 72.0 / 25.4                      # 1 毫米 = 2.8346 pt
A4_WIDTH = 595.2755905511812          # 210 mm
A4_HEIGHT = 841.8897637795277         # 297 mm

# 纸张尺寸（纵向，单位 pt）
PAPER_SIZES = {
    "A4": (A4_WIDTH, A4_HEIGHT),
    "A5": (148 * MM, 210 * MM),
    "B5": (176 * MM, 250 * MM),
    "Letter": (612.0, 792.0),
    "Legal": (612.0, 1008.0),
}

FOOTER_HEIGHT = 13.0                  # 页脚文字区域高度（pt）
FOOTER_GAP = 4.0                      # 页脚与发票区域的间距（pt）

MONEY_QUANT = Decimal("0.01")

_uid_counter = count(1)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------

class InvoiceError(Exception):
    """发票文件无法读取等一般错误。"""


class PdfPasswordRequired(InvoiceError):
    """PDF 已加密，需要密码。"""


class PdfPasswordWrong(InvoiceError):
    """PDF 密码不正确。"""


# ---------------------------------------------------------------------------
# 金额工具
# ---------------------------------------------------------------------------

def parse_money_value(raw: object) -> Optional[Decimal]:
    """把用户输入/文本中的金额转换成 Decimal；空值返回 None。"""
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return raw.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    if isinstance(raw, (int, float)):
        return Decimal(str(raw)).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    text = str(raw).strip()
    if not text:
        return None
    text = (
        text.replace("￥", "")
        .replace("¥", "")
        .replace(",", "")
        .replace("，", "")
        .replace("元", "")
        .strip()
    )
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError("金额格式不正确：%s" % raw)
    return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def format_money(amount: Optional[Decimal], with_symbol: bool = True,
                 empty: str = "—") -> str:
    """金额格式化，例如 ¥1,234.56。"""
    if amount is None:
        return empty
    value = amount.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    text = "{:,.2f}".format(value)
    return ("¥" + text) if with_symbol else text


def format_page_amount(total: Decimal, missing_count: int,
                       invoice_count: int) -> str:
    """分页金额显示：全部未识别时明确提示，部分未识别时附加说明。"""
    if invoice_count <= 0:
        return "—"
    if missing_count >= invoice_count:
        return "未识别"
    text = format_money(total)
    if missing_count:
        text += "（缺%d张）" % missing_count
    return text


def format_total_amount(total: Decimal, missing_count: int,
                        invoice_count: int) -> str:
    """总金额显示，未识别时给出提示。"""
    if invoice_count <= 0:
        return "¥0.00"
    if missing_count >= invoice_count:
        return "未识别"
    text = format_money(total)
    if missing_count:
        text += "（另有%d张未识别）" % missing_count
    return text


# ---------------------------------------------------------------------------
# 文本识别
# ---------------------------------------------------------------------------

_FULLWIDTH_TRANS = str.maketrans(
    "０１２３４５６７８９．，：（）＋－／％",
    "0123456789.,:()+-/%",
)


def normalize_text(text: str) -> str:
    """统一全角字符、不换行空格等，便于正则识别。"""
    if not text:
        return ""
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = text.translate(_FULLWIDTH_TRANS)
    return text


_INVOICE_NO_PATTERNS = (
    # 部分电子发票把号码、开票日期和标题排成同一视觉行。排序提取后，
    # 20 位号码后紧接 4 位年份，不能要求号码末尾必须是字符串结尾。
    re.compile(r"发票号码\s*[:：]?\s*((?:\d[ \t]?){20})"),
    re.compile(r"发票号码\s*[:：]?\s*((?:\d[ \t]?){8})"),
)


def extract_invoice_no(text: str) -> str:
    """识别发票号码。数电票为 20 位，旧版电子发票为 8 位。"""
    for pattern in _INVOICE_NO_PATTERNS:
        match = pattern.search(text)
        if match:
            digits = re.sub(r"\D", "", match.group(1))
            if len(digits) in (8, 20):
                return digits
    return ""


_DATE_LABEL = r"(?:开票日期|填开日期|发票日期|填制日期)"
_DATE_PATTERNS = (
    re.compile(
        _DATE_LABEL + r"\s*[:：]?\s*(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?"
    ),
    re.compile(_DATE_LABEL + r"\s*[:：]?\s*(\d{4})(\d{2})(\d{2})(?!\d)"),
    # 同一视觉行的多个字段可能先输出标签、再连续输出号码和日期。
    re.compile(r"([12]\d{3})\s*年\s*(\d{1,2})\s*月\s*(?:日\s*)?(\d{1,2})\s*日?"),
    re.compile(r"(?<!\d)([12]\d{3})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})(?!\d)"),
)


def extract_date(text: str) -> str:
    """识别开票/填开日期，统一输出 YYYY-MM-DD。"""
    for pattern in _DATE_PATTERNS:
        for match in pattern.finditer(text):
            year, month, day = match.groups()
            try:
                y, m, d = int(year), int(month), int(day)
            except ValueError:
                continue
            if 1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31:
                return "%04d-%02d-%02d" % (y, m, d)
    return ""


_AMOUNT_TOKEN = r"(-?\d[\d,]*(?:\.\d{1,2})?)"


def _decimal_from_token(token: str) -> Optional[Decimal]:
    try:
        value = Decimal(token.replace(",", ""))
    except InvalidOperation:
        return None
    if value != value:  # NaN
        return None
    return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def extract_total_amount(text: str) -> Optional[Decimal]:
    """
    识别价税合计金额。

    优先定位“价税合计”后的小写金额；其次取该区域的货币金额；
    再退化为全文货币金额中绝对值最大者。识别失败返回 None。
    """
    if not text:
        return None

    # 1) 价税合计（大写）……（小写）¥1,130.00
    for label in ("价税合计", "价税合计(小写)"):
        index = text.rfind(label)
        if index < 0:
            continue
        tail = text[index:index + 260]
        match = re.search(
            r"小写\s*[)）]?\s*[:：]?\s*[¥￥]?\s*" + _AMOUNT_TOKEN,
            tail,
            re.S,
        )
        if match:
            value = _decimal_from_token(match.group(1))
            if value is not None:
                return value
        # 同一区域里带货币符号的金额，取最后一个
        tokens = re.findall(r"[¥￥]\s*" + _AMOUNT_TOKEN, tail)
        if tokens:
            value = _decimal_from_token(tokens[-1])
            if value is not None:
                return value

    # 2) 行程单等票据使用“发票金额”，后面可能没有货币符号。
    for label in ("发票金额", "票面金额"):
        for match in re.finditer(label + r"\s*[:：]?\s*[¥￥]?\s*" + _AMOUNT_TOKEN, text):
            value = _decimal_from_token(match.group(1))
            if value is not None:
                return value

    # 3) 只有“合计”标签的版式；兼容航空行程单的 CNY 金额。
    index = text.rfind("合计")
    if index >= 0:
        tail = text[index:index + 240]
        tokens = re.findall(r"(?:[¥￥]|CNY|RMB)\s*" + _AMOUNT_TOKEN, tail)
        if tokens:
            value = _decimal_from_token(tokens[-1])
            if value is not None:
                return value

    # 4) 兜底：全文人民币金额中绝对值最大的一个
    tokens = re.findall(r"(?:[¥￥]|CNY|RMB)\s*" + _AMOUNT_TOKEN, text)
    values = []
    for token in tokens:
        value = _decimal_from_token(token)
        if value is not None:
            values.append(value)
    if values:
        return max(values, key=lambda item: abs(item))
    return None


def parse_invoice_text(text: str) -> Tuple[str, str, Optional[Decimal], str]:
    """从发票文本中识别号码、日期、金额，返回 (号码, 日期, 金额, 提示)。"""
    normalized = normalize_text(text or "")
    # 部分 PDF 提取文本时会在每个数字/符号之间插入空格，
    # 例如“2 4 3 1 ...”，先压掉所有空白再识别，兼容性更好。
    compact = re.sub(r"\s+", "", normalized)
    invoice_no = extract_invoice_no(compact)
    invoice_date = extract_date(compact)
    amount = extract_total_amount(compact)

    warning = ""
    if compact.count("发票号码") > 1:
        warning = "疑似包含多张发票"
    return invoice_no, invoice_date, amount, warning


def _merge_parse_results(primary, fallback):
    """保留排序提取结果，只用原始顺序补齐空缺字段。"""
    no, date, amount, warning = primary
    raw_no, raw_date, raw_amount, raw_warning = fallback
    return (
        no or raw_no,
        date or raw_date,
        amount if amount is not None else raw_amount,
        warning or raw_warning,
    )


# ---------------------------------------------------------------------------
# 发票数据模型
# ---------------------------------------------------------------------------

@dataclass
class Invoice:
    """一张发票（对应 PDF 中的一页）。"""

    path: str
    page_index: int = 0
    page_count: int = 1
    invoice_no: str = ""
    invoice_date: str = ""
    amount: Optional[Decimal] = None
    text_hash: str = ""
    image_hash: str = ""
    is_image_only: bool = False
    warning: str = ""
    pdf_password: str = ""
    amount_manual: bool = False
    duplicate_of: Optional[int] = None
    duplicate_of_text: str = ""
    duplicate_reason: str = ""
    uid: int = field(default_factory=lambda: next(_uid_counter))

    # ---- 展示辅助 -----------------------------------------------------
    @property
    def file_name(self) -> str:
        return os.path.basename(self.path)

    @property
    def page_label(self) -> str:
        if self.page_count > 1:
            return "第%d/%d页" % (self.page_index + 1, self.page_count)
        return "第1页"

    @property
    def is_duplicate(self) -> bool:
        return self.duplicate_of is not None

    @property
    def display_no(self) -> str:
        return self.invoice_no or "—"

    def match_key(self) -> Optional[Tuple[str, str]]:
        """重复检测用的键：优先发票号码，其次页面指纹。"""
        if self.invoice_no:
            return ("no", self.invoice_no)
        if self.text_hash:
            return ("text", self.text_hash)
        if self.image_hash:
            return ("img", self.image_hash)
        return None

    def short_label(self) -> str:
        """用于分页明细的简短名称。"""
        if self.invoice_no:
            return self.invoice_no
        name = os.path.splitext(self.file_name)[0]
        if len(name) > 12:
            name = name[:12] + "…"
        return "%s %s" % (name, self.page_label)


# ---------------------------------------------------------------------------
# PDF 读取
# ---------------------------------------------------------------------------

def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _page_fingerprints(page: "fitz.Page", text: str) -> Tuple[str, str, bool]:
    """返回 (文本指纹, 图片指纹, 是否纯图片页)。"""
    normalized = normalize_text(text)
    stripped = normalized.strip()
    if stripped:
        payload = (stripped + "|%.1fx%.1f" % (page.rect.width, page.rect.height))
        return _hash_bytes(payload.encode("utf-8")), "", False
    try:
        pixmap = page.get_pixmap(dpi=72, colorspace=fitz.csGRAY, alpha=False)
        return "", _hash_bytes(pixmap.samples), True
    except Exception:
        return "", "", True


def load_pdf(path: str, password: Optional[str] = None) -> List[Invoice]:
    """
    读取一个 PDF 文件，把每一页作为一张发票返回。

    加密文件：未提供密码抛 PdfPasswordRequired；密码错误抛 PdfPasswordWrong。
    """
    if not os.path.isfile(path):
        raise InvoiceError("文件不存在：%s" % path)
    try:
        doc = fitz.open(path)
    except Exception as exc:
        raise InvoiceError("无法打开 PDF：%s" % exc)

    try:
        if doc.needs_pass:
            if not password:
                raise PdfPasswordRequired("PDF 已加密，需要密码")
            if not doc.authenticate(password):
                raise PdfPasswordWrong("PDF 密码不正确")
        if doc.page_count <= 0:
            raise InvoiceError("PDF 中没有页面")

        invoices: List[Invoice] = []
        for page_index in range(doc.page_count):
            page = doc.load_page(page_index)
            raw_text = ""
            sorted_text = ""
            try:
                raw_text = page.get_text("text") or ""
            except Exception:
                pass
            try:
                # 真实电子发票常把标签、号码、日期和金额分别作为独立文本块，
                # 默认内容顺序可能错位。PyMuPDF 的 sort 模式按页面几何位置重排。
                sorted_text = page.get_text("text", sort=True) or ""
            except Exception:
                pass
            text = sorted_text or raw_text
            parsed = parse_invoice_text(text)
            if raw_text and raw_text != text:
                parsed = _merge_parse_results(parsed, parse_invoice_text(raw_text))
            invoice_no, invoice_date, amount, warning = parsed
            text_hash, image_hash, is_image_only = _page_fingerprints(page, text)
            if is_image_only:
                warning = (warning + "；" if warning else "") + "图片发票，金额需手动补录"
            invoices.append(
                Invoice(
                    path=os.path.abspath(path),
                    page_index=page_index,
                    page_count=doc.page_count,
                    invoice_no=invoice_no,
                    invoice_date=invoice_date,
                    amount=amount,
                    text_hash=text_hash,
                    image_hash=image_hash,
                    is_image_only=is_image_only,
                    warning=warning,
                    pdf_password=password or "",
                )
            )
        return invoices
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# 重复检测
# ---------------------------------------------------------------------------

def recompute_duplicates(invoices: Sequence[Invoice]) -> int:
    """
    按当前清单顺序重新计算重复标记（保留第一次出现，后续标记为重复）。

    返回重复发票数量。
    """
    seen: Dict[Tuple[str, str], Invoice] = {}
    duplicates = 0
    for invoice in invoices:
        invoice.duplicate_of = None
        invoice.duplicate_of_text = ""
        invoice.duplicate_reason = ""
        key = invoice.match_key()
        if key is None:
            continue
        original = seen.get(key)
        if original is not None:
            invoice.duplicate_of = original.uid
            invoice.duplicate_of_text = "%s %s" % (
                original.file_name, original.page_label
            )
            invoice.duplicate_reason = (
                "发票号码相同" if invoice.invoice_no else "页面内容相同"
            )
            duplicates += 1
        else:
            seen[key] = invoice
    return duplicates


def find_duplicate_matches(existing: Sequence[Invoice],
                           new_invoices: Sequence[Invoice]
                           ) -> List[Tuple[Invoice, Invoice, str]]:
    """
    检查待添加的发票是否与已有清单（及本批次内部）重复。

    返回 [(新发票, 原始发票, 原因), ...]，不修改任何对象。
    """
    seen: Dict[Tuple[str, str], Invoice] = {}
    for invoice in existing:
        key = invoice.match_key()
        if key is not None:
            seen.setdefault(key, invoice)

    matches: List[Tuple[Invoice, Invoice, str]] = []
    for invoice in new_invoices:
        key = invoice.match_key()
        if key is None:
            continue
        original = seen.get(key)
        if original is not None:
            reason = "发票号码相同" if invoice.invoice_no else "页面内容相同"
            matches.append((invoice, original, reason))
        else:
            seen[key] = invoice
    return matches


# ---------------------------------------------------------------------------
# 排版与合并
# ---------------------------------------------------------------------------

@dataclass
class LayoutOptions:
    margin_mm: float = 6.0
    gap_mm: float = 4.0
    cut_line: bool = True
    footer: bool = True
    orientation: str = "portrait"          # portrait / landscape
    arrangement: str = "vertical"          # vertical / horizontal
    per_page: int = 2                      # 1 / 2
    paper_size: str = "A4"                 # A4 / A5 / B5 / Letter / Legal

    def page_size(self) -> Tuple[float, float]:
        width, height = PAPER_SIZES.get(self.paper_size, PAPER_SIZES["A4"])
        if self.orientation == "landscape":
            return height, width
        return width, height

    def validated(self) -> "LayoutOptions":
        margin = min(max(float(self.margin_mm), 3.0), 20.0)
        gap = min(max(float(self.gap_mm), 0.0), 15.0)
        orientation = (
            self.orientation if self.orientation in ("portrait", "landscape") else "portrait"
        )
        arrangement = (
            self.arrangement if self.arrangement in ("vertical", "horizontal") else "vertical"
        )
        per_page = 2 if int(self.per_page) == 2 else 1
        paper_size = self.paper_size if self.paper_size in PAPER_SIZES else "A4"
        options = LayoutOptions(
            margin, gap, bool(self.cut_line), bool(self.footer),
            orientation, arrangement, per_page, paper_size,
        )
        margin_pt = margin * MM
        footer_pt = (FOOTER_HEIGHT + FOOTER_GAP) if options.footer else 0.0
        page_width, page_height = options.page_size()
        content_width = page_width - 2 * margin_pt
        content_height = page_height - 2 * margin_pt - footer_pt
        if per_page == 2:
            if arrangement == "vertical":
                cell_width = content_width
                cell_height = (content_height - gap * MM) / 2.0
            else:
                cell_width = (content_width - gap * MM) / 2.0
                cell_height = content_height
        else:
            cell_width = content_width
            cell_height = content_height
        if cell_width < 80 or cell_height < 80:
            raise ValueError("页边距/间距设置过大，无法容纳发票")
        return options


@dataclass
class PagePlan:
    number: int
    slots: List[Optional[Invoice]]

    @property
    def top(self) -> Optional[Invoice]:
        return self.slots[0] if self.slots else None

    @property
    def bottom(self) -> Optional[Invoice]:
        return self.slots[1] if len(self.slots) > 1 else None

    @property
    def invoices(self) -> List[Invoice]:
        return [item for item in self.slots if item is not None]

    @property
    def missing_count(self) -> int:
        return sum(1 for item in self.invoices if item.amount is None)

    @property
    def total(self) -> Decimal:
        return sum(
            (item.amount for item in self.invoices if item.amount is not None),
            Decimal("0.00"),
        )


def plan_pages(invoices: Sequence[Invoice],
               per_page: int = 2) -> List[PagePlan]:
    """按每页发票数量生成排版计划（不足的位置为 None）。"""
    per_page = 2 if int(per_page) == 2 else 1
    plans: List[PagePlan] = []
    for offset in range(0, len(invoices), per_page):
        slots = list(invoices[offset:offset + per_page])
        while len(slots) < per_page:
            slots.append(None)
        plans.append(PagePlan(number=len(plans) + 1, slots=slots))
    return plans


@dataclass
class PageSummary:
    number: int
    slots: List[Optional[Invoice]]
    page_total: Decimal
    missing_count: int
    cumulative: Decimal

    @property
    def top(self) -> Optional[Invoice]:
        return self.slots[0] if self.slots else None

    @property
    def bottom(self) -> Optional[Invoice]:
        return self.slots[1] if len(self.slots) > 1 else None


def build_page_summaries(invoices: Sequence[Invoice],
                         per_page: int = 2) -> List[PageSummary]:
    """生成分页汇总（每页金额 + 累计金额）。"""
    summaries: List[PageSummary] = []
    cumulative = Decimal("0.00")
    for plan in plan_pages(invoices, per_page):
        cumulative += plan.total
        summaries.append(
            PageSummary(
                number=plan.number,
                slots=plan.slots,
                page_total=plan.total,
                missing_count=plan.missing_count,
                cumulative=cumulative,
            )
        )
    return summaries


@dataclass
class InvoiceTotals:
    count: int
    amount: Decimal
    missing_amount_count: int
    duplicate_count: int
    page_count: int


def summarize(invoices: Sequence[Invoice], per_page: int = 2) -> InvoiceTotals:
    per_page = 2 if int(per_page) == 2 else 1
    amount = sum(
        (item.amount for item in invoices if item.amount is not None),
        Decimal("0.00"),
    )
    return InvoiceTotals(
        count=len(invoices),
        amount=amount,
        missing_amount_count=sum(1 for item in invoices if item.amount is None),
        duplicate_count=sum(1 for item in invoices if item.is_duplicate),
        page_count=(len(invoices) + per_page - 1) // per_page,
    )


def fit_rect(cell: "fitz.Rect", source_width: float,
             source_height: float) -> "fitz.Rect":
    """在单元格内按比例最大化居中放置发票页面。"""
    if source_width <= 0 or source_height <= 0:
        return fitz.Rect(cell)
    scale = min(cell.width / source_width, cell.height / source_height)
    width = source_width * scale
    height = source_height * scale
    x0 = cell.x0 + (cell.width - width) / 2.0
    y0 = cell.y0 + (cell.height - height) / 2.0
    return fitz.Rect(x0, y0, x0 + width, y0 + height)


class CompositePDF:
    """合并后的 PDF 以及构建时用到的源文档（需一起关闭）。"""

    def __init__(self, document: "fitz.Document",
                 sources: Sequence["fitz.Document"]):
        self.document = document
        self._sources = list(sources)
        self._closed = False

    @property
    def page_count(self) -> int:
        return self.document.page_count

    def save(self, path: str) -> None:
        # 嵌入的中文字体可能包含整个字体文件，先做子集化，避免输出 PDF 过大。
        try:
            self.document.subset_fonts()
        except Exception:
            pass
        self.document.save(path, garbage=3, deflate=True)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for source in self._sources:
            try:
                source.close()
            except Exception:
                pass
        try:
            self.document.close()
        except Exception:
            pass

    def __enter__(self) -> "CompositePDF":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _open_source(path: str, password: str) -> "fitz.Document":
    doc = fitz.open(path)
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise InvoiceError("无法打开加密发票：%s" % os.path.basename(path))
    return doc


_CN_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)


def _find_cjk_font() -> str:
    """查找系统中文字体，用于页脚中文。"""
    for path in _CN_FONT_CANDIDATES:
        if os.path.isfile(path):
            return path
    return ""


def _footer_text(plan: PagePlan, total_pages: int, grand_total: Decimal,
                 missing_total: int, invoice_count: int) -> str:
    page_money = format_page_amount(
        plan.total, plan.missing_count, len(plan.invoices)
    )
    total_money = format_total_amount(
        grand_total, missing_total, invoice_count
    )
    return "第 %d / %d 页    本页金额 %s    全部合计 %s" % (
        plan.number,
        total_pages,
        page_money,
        total_money,
    )


def _insert_footer(page: "fitz.Page", rect: "fitz.Rect", text: str) -> None:
    """使用系统中文字体写页脚；找不到字体时退回英文页码，避免乱码。"""
    global _CJK_FONT_PATH
    if _CJK_FONT_PATH is None:
        _CJK_FONT_PATH = _find_cjk_font()
    if _CJK_FONT_PATH:
        try:
            page.insert_font(fontname="cnfooter", fontfile=_CJK_FONT_PATH)
            page.insert_textbox(
                rect,
                text,
                fontsize=7.4,
                fontname="cnfooter",
                color=(0.38, 0.42, 0.48),
                align=fitz.TEXT_ALIGN_CENTER,
            )
            return
        except Exception:
            pass
    try:
        page.insert_textbox(
            rect,
            "Page %d" % page.number,
            fontsize=7.4,
            fontname="helv",
            color=(0.38, 0.42, 0.48),
            align=fitz.TEXT_ALIGN_CENTER,
        )
    except Exception:
        pass


_CJK_FONT_PATH = None


def compose_pdf(invoices: Sequence[Invoice],
                options: Optional[LayoutOptions] = None) -> CompositePDF:
    """
    合成打印版 PDF。按版式设置排列：上下/左右两张，或每页一张；
    支持 A4 纵向/横向。

    返回 CompositePDF；调用方使用完毕后必须 close()（或使用 with）。
    """
    opts = (options or LayoutOptions()).validated()
    plans = plan_pages(invoices, opts.per_page)
    document = fitz.open()
    if not plans:
        return CompositePDF(document, [])

    page_width, page_height = opts.page_size()
    margin = opts.margin_mm * MM
    gap = opts.gap_mm * MM
    footer_space = (FOOTER_HEIGHT + FOOTER_GAP) if opts.footer else 0.0
    content_top = margin
    content_bottom = page_height - margin - footer_space
    content_width = page_width - 2 * margin
    content_height = content_bottom - content_top
    if opts.per_page == 2:
        if opts.arrangement == "vertical":
            cell_width = content_width
            cell_height = (content_height - gap) / 2.0
        else:
            cell_width = (content_width - gap) / 2.0
            cell_height = content_height
    else:
        cell_width = content_width
        cell_height = content_height

    totals = summarize(invoices, opts.per_page)
    sources: Dict[str, "fitz.Document"] = {}
    try:
        for plan in plans:
            page = document.new_page(width=page_width, height=page_height)
            for slot, invoice in enumerate(plan.slots):
                if invoice is None:
                    continue
                source = sources.get(invoice.path)
                if source is None:
                    source = _open_source(invoice.path, invoice.pdf_password)
                    sources[invoice.path] = source
                source_page = source.load_page(invoice.page_index)
                if opts.per_page == 1:
                    cell = fitz.Rect(
                        margin,
                        content_top,
                        margin + cell_width,
                        content_top + cell_height,
                    )
                elif opts.arrangement == "vertical":
                    cell_top = content_top + slot * (cell_height + gap)
                    cell = fitz.Rect(
                        margin,
                        cell_top,
                        margin + cell_width,
                        cell_top + cell_height,
                    )
                else:
                    cell_left = margin + slot * (cell_width + gap)
                    cell = fitz.Rect(
                        cell_left,
                        content_top,
                        cell_left + cell_width,
                        content_top + cell_height,
                    )
                target = fit_rect(
                    cell, source_page.rect.width, source_page.rect.height
                )
                page.show_pdf_page(
                    target, source, invoice.page_index, keep_proportion=True
                )

            if opts.cut_line and opts.per_page == 2:
                if opts.arrangement == "vertical":
                    line_y = content_top + cell_height + gap / 2.0
                    _draw_cut_line(page, margin, line_y, page_width - margin)
                else:
                    line_x = margin + cell_width + gap / 2.0
                    _draw_cut_line_vertical(
                        page, line_x, content_top, content_bottom
                    )

            if opts.footer:
                footer_rect = fitz.Rect(
                    margin,
                    content_bottom + FOOTER_GAP - 1.0,
                    page_width - margin,
                    content_bottom + FOOTER_GAP + FOOTER_HEIGHT,
                )
                page.draw_line(
                    fitz.Point(margin, content_bottom + 1.0),
                    fitz.Point(page_width - margin, content_bottom + 1.0),
                    color=(0.82, 0.85, 0.89),
                    width=0.4,
                )
                text = _footer_text(
                    plan,
                    len(plans),
                    totals.amount,
                    totals.missing_amount_count,
                    totals.count,
                )
                _insert_footer(page, footer_rect, text)
        document.set_metadata({
            "title": "发票合并打印",
            "subject": "每页 %d 张发票" % opts.per_page,
            "creator": "发票合并打印助手",
            "producer": "PyMuPDF %s / MuPDF %s (Artifex Software)" % (fitz.VersionBind, fitz.VersionFitz),
        })
        return CompositePDF(document, list(sources.values()))
    except Exception:
        document.close()
        for source in sources.values():
            try:
                source.close()
            except Exception:
                pass
        raise


def _draw_cut_line(page: "fitz.Page", x0: float, y: float, x1: float) -> None:
    """画一条浅灰裁剪虚线。"""
    try:
        page.draw_line(
            fitz.Point(x0, y),
            fitz.Point(x1, y),
            color=(0.72, 0.75, 0.80),
            width=0.5,
            dashes="[3 3] 0",
        )
    except Exception:
        page.draw_line(
            fitz.Point(x0, y),
            fitz.Point(x1, y),
            color=(0.72, 0.75, 0.80),
            width=0.5,
        )
    # 左右边缘的小刻线，方便对齐裁切
    for x in (x0, x1):
        page.draw_line(
            fitz.Point(x, y - 4.0),
            fitz.Point(x, y + 4.0),
            color=(0.60, 0.64, 0.70),
            width=0.5,
        )


def _draw_cut_line_vertical(page: "fitz.Page", x: float,
                            y0: float, y1: float) -> None:
    """画左右两张之间的竖向裁剪虚线。"""
    try:
        page.draw_line(
            fitz.Point(x, y0),
            fitz.Point(x, y1),
            color=(0.72, 0.75, 0.80),
            width=0.5,
            dashes="[3 3] 0",
        )
    except Exception:
        page.draw_line(
            fitz.Point(x, y0),
            fitz.Point(x, y1),
            color=(0.72, 0.75, 0.80),
            width=0.5,
        )
    for y in (y0, y1):
        page.draw_line(
            fitz.Point(x - 4.0, y),
            fitz.Point(x + 4.0, y),
            color=(0.60, 0.64, 0.70),
            width=0.5,
        )


def save_merged(invoices: Sequence[Invoice], output_path: str,
                options: Optional[LayoutOptions] = None) -> int:
    """合成并保存 PDF，返回页数。"""
    if not invoices:
        raise InvoiceError("没有可合并的发票")
    # 保护导出及备用打印路径，避免覆盖正在合并的源发票（含同一文件的硬链接）。
    if os.path.exists(output_path):
        for source in {invoice.path for invoice in invoices}:
            if os.path.samefile(source, output_path):
                raise InvoiceError("不能覆盖原始发票，请另选文件名。")
    composite = compose_pdf(invoices, options)
    try:
        composite.save(output_path)
        return composite.page_count
    finally:
        composite.close()


def render_preview_png(invoices: Sequence[Invoice], page_index: int,
                       options: Optional[LayoutOptions] = None,
                       dpi: int = 130) -> Tuple[bytes, int]:
    """渲染某页预览图，返回 (PNG 字节, 总页数)。供 GUI/测试使用。"""
    composite = compose_pdf(invoices, options)
    try:
        total = composite.page_count
        if total == 0:
            raise InvoiceError("没有可预览的页面")
        page_index = max(0, min(page_index, total - 1))
        page = composite.document.load_page(page_index)
        pixmap = page.get_pixmap(dpi=dpi, alpha=False)
        return pixmap.tobytes("png"), total
    finally:
        composite.close()
