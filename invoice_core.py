# -*- coding: utf-8 -*-
"""
发票合并打印助手 —— 核心逻辑

功能：
  * 读取 PDF / 图片 / OFD / XML 发票，自动识别发票号码 / 开票日期 / 价税合计金额
  * 支持 ZIP 压缩包批量导入（压缩包内可混合多种格式）
  * 重复发票检测（优先按发票号码，无号码时按页面内容指纹）
  * 两张发票上下排列合并到一张 A4，可选裁剪虚线和页脚金额
  * 汇总总金额、每张 A4 纸的发票金额、分页明细

本模块不依赖任何 GUI，方便单元测试与后续扩展。
"""

from __future__ import annotations

import atexit
import hashlib
import io
import os
import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from itertools import count
from typing import Dict, List, Optional, Sequence, Tuple

import fitz  # PyMuPDF
from PIL import Image, ImageOps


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

# 支持导入的发票格式（扩展名统一小写）。
PDF_EXTENSIONS = (".pdf",)
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".tif", ".tiff", ".webp", ".gif")
OFD_EXTENSIONS = (".ofd",)
XML_EXTENSIONS = (".xml",)
ARCHIVE_EXTENSIONS = (".zip",)
INVOICE_EXTENSIONS = PDF_EXTENSIONS + IMAGE_EXTENSIONS + OFD_EXTENSIONS + XML_EXTENSIONS
IMPORT_EXTENSIONS = INVOICE_EXTENSIONS + ARCHIVE_EXTENSIONS

# 图片转 PDF 参数。长边超过上限时等比缩小，避免超大扫描件占满内存。
IMAGE_MAX_SIDE = 3200
IMAGE_DPI = 150.0
IMAGE_JPEG_QUALITY = 90
_CONVERT_VERSION = "v1"

# 压缩包安全上限，防止误选超大目录或恶意压缩包。
MAX_ARCHIVE_ENTRIES = 500
MAX_ARCHIVE_TOTAL_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_DEPTH = 2

FORMAT_LABELS = {
    "pdf": "PDF",
    "image": "图片",
    "ofd": "OFD",
    "xml": "XML",
    "zip": "ZIP",
}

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

# 仅用于清单分类和排序，不参与号码、金额、重复检查或打印原文。
# 优先使用票面项目而非购销方名称；泛化词和文件名只作最后的提示。
_CATEGORY_RULES = {
    '住宿': r'住宿(?:服务|费|业|費|服務)|房费|房費|客房(?:费|服务)|酒店预订|賓館住宿|roomcharge|accommodation',
    '打车': r'出租(?:汽车|车|客运)|网约(?:出租)?车|网络预约出租汽车|打车|的士费|代驾服务|乘车服务|客运出租|网路预约车|計程車資|计程车|計程車|taxifare|ridehailing',
    '加油': r'汽油|柴油|加油(?:费|服务|費)|燃油费|车用天然气|gasoline|dieselfuel',
    '充电': r'充电(?:服务|费|电费|桩服务)|充換電|换电服务|evcharging',
    '火车票': r'铁路(?:电子客票|旅客运输|客运)|火车票|高铁票|动车票|鐵路電子客票|trainticket',
    '机票': r'航空运输电子客票|航空旅客运输|航空客运|机票|機票|airfare|flightticket',
    '停车': r'停车(?:场服务|服务|费|场费|场管理费)|泊车费|车位费|停車費|parkingfee',
    '路桥费': r'通行费|过路费|过桥费|路桥费|高速费|通行費|tollfee',
    '餐饮': r'餐饮服务|餐费|餐飲服務|餐費|工作餐|外卖餐饮|餐饮费|mealcharge',
    '办公': r'办公(?:用品|耗材|文具|用纸)|打印纸|复印纸|文具用品|officesupplies',
    '快递': r'快递(?:费|服务)|收派服务|寄件费|邮寄费|快遞費|courierservice',
    '通讯': r'电信服务|通信服务|通讯费|通信费|话费|宽带费|電話費|telecomservice',
    '市内交通': r'地铁票|地铁客运|城市轨道交通|公交车票|公共汽电车|公共交通服务|公交费',
}
_CATEGORY_PATTERNS = tuple((name, re.compile(pattern)) for name, pattern in _CATEGORY_RULES.items())
CATEGORY_OPTIONS = ('未分类', *_CATEGORY_RULES, '多类别', '其他')
_CATEGORY_HINTS = {
    '住宿': ('住宿', '酒店', '宾馆', '民宿', '旅馆', 'hotel'),
    '打车': ('打车', '网约车', '滴滴', '曹操出行', '享道出行', 't3出行', '首汽约车', '出租车', 'taxi', 'uber'),
    '加油': ('加油', '汽油', '柴油', '中国石油', '中国石化'), '充电': ('充电', '特来电'),
    '火车票': ('高铁', '铁路', '火车', '12306'), '机票': ('航班', '航空公司'),
    '停车': ('停车', '泊车'), '路桥费': ('高速通行', '路桥', '过路'),
    '餐饮': ('餐饮', '餐厅', '饭店', '外卖'), '快递': ('快递', '顺丰速运'),
    '办公': ('办公', '文具'), '通讯': ('宽带', '通讯'), '市内交通': ('地铁', '公交'),
}


def detect_category(text: str, filename: str = '') -> str:
    """从项目、票种和文件名推断报销用途；不因某个商户名覆盖实际项目。"""
    normalized = normalize_text(text or '').lower()
    compact = re.sub(r'\s+', '', normalized)
    # 普通发票中购买方、销售方和备注可能碰巧提及其他消费类别。
    body = re.split(r'项目名称|货物或应税劳务、服务名称|明细[:：]', compact, maxsplit=1)[-1]
    if body == compact:
        # 无明细表头的票据按行剔除购销方，避免把公司名称当作费用。
        rows = [line for line in normalized.splitlines()
                if not re.match(r'\s*(?:购买方|购方|销售方|销方|买方|卖方|纳税人识别号|地址电话)', line)]
        body = re.sub(r'\s+', '', ''.join(rows))
    body = re.split(r'价税合计|备注[:：]|开票人[:：]', body, maxsplit=1)[0]
    matches = [name for name, pattern in _CATEGORY_PATTERNS if pattern.search(body)]
    if not matches and body.strip('*:：') in _CATEGORY_RULES:
        return body.strip('*:：')
    if matches:
        return matches[0] if len(matches) == 1 else '多类别'
    # 带票种的标题有时在表头之前；避免把一般“客运服务”一律当作网约车。
    if '铁路电子客票' in compact:
        return '火车票'
    if '航空运输电子客票' in compact:
        return '机票'
    if any(k in compact for k in ('旅客运输', '客运服务', '客运费', '行程单', '乘车费', '运输服务')):
        if any(k in compact for k in _CATEGORY_HINTS['打车']):
            return '打车'
    name = os.path.splitext(os.path.basename(filename.replace('\\', '/')))[0].lower()
    if name:
        hints = {key for key, words in _CATEGORY_HINTS.items() if any(w in name for w in words)}
        hints.update(key for key, pattern in _CATEGORY_PATTERNS if pattern.search(name))
        if len(hints) == 1:
            return hints.pop()
    return '未分类'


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
    # 来源格式：pdf / image / ofd / xml；非 PDF 源在合并时使用 render_path
    # 指向的缓存 PDF 页面（原始文件始终只读、不被修改）。
    source_format: str = "pdf"
    render_path: str = ""
    # ZIP 内成员等场景的显示名（例如 "报销.zip / 发票.jpg"）。
    display_name: str = ""
    category: str = "未分类"

    def set_archive_name(self, display_name: str) -> None:
        self.display_name = display_name
        if self.category == '未分类':
            self.category = detect_category('', display_name)

    # ---- 展示辅助 -----------------------------------------------------
    @property
    def file_name(self) -> str:
        if self.display_name:
            return self.display_name
        return os.path.basename(self.path)

    @property
    def source_label(self) -> str:
        """状态栏/详情里显示的来源路径。"""
        if self.display_name:
            return self.display_name
        return self.path

    @property
    def format_label(self) -> str:
        """当前来源格式的中文短标签（界面层可再经 i18n.t 翻译）。"""
        return FORMAT_LABELS.get(self.source_format, self.source_format.upper())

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
                    category=detect_category(text, path),
                )
            )
        return invoices
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# 多格式导入：格式识别、图片 / OFD / XML 转换与 ZIP 批量展开
# ---------------------------------------------------------------------------

def file_kind(path: str) -> str:
    """按扩展名判断导入格式：pdf / image / ofd / xml / zip，未知返回 ""。"""
    ext = os.path.splitext(str(path or ""))[1].lower()
    if ext in PDF_EXTENSIONS:
        return "pdf"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in OFD_EXTENSIONS:
        return "ofd"
    if ext in XML_EXTENSIONS:
        return "xml"
    if ext in ARCHIVE_EXTENSIONS:
        return "zip"
    return ""


def is_invoice_file(path: str) -> bool:
    """是否为可直接读取的发票文件（PDF / 图片 / OFD / XML）。"""
    return file_kind(path) in ("pdf", "image", "ofd", "xml")


def is_import_file(path: str) -> bool:
    """是否可交给导入流程（发票文件或 ZIP 压缩包）。"""
    return file_kind(path) != ""


_TEMP_CLEANED = {"converted": False, "archives": False}
_TEMP_MAX_AGE_SECONDS = 7 * 24 * 3600


def _prune_temp_dir(directory: str, prefixes: Tuple[str, ...]) -> None:
    """清理本程序临时目录里超过 7 天的旧缓存，避免长期占用磁盘。"""
    cutoff = time.time() - _TEMP_MAX_AGE_SECONDS
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        if not name.startswith(prefixes):
            continue
        path = os.path.join(directory, name)
        try:
            if os.path.getmtime(path) < cutoff:
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    os.remove(path)
        except OSError:
            pass


def _converted_dir() -> str:
    directory = os.path.join(
        tempfile.gettempdir(), "InvoicePrintAssistant", "converted"
    )
    os.makedirs(directory, exist_ok=True)
    if not _TEMP_CLEANED["converted"]:
        _TEMP_CLEANED["converted"] = True
        _prune_temp_dir(directory, ("",))
    return directory


def _cache_key(source_path: str, kind: str) -> str:
    """按源文件路径、大小、修改时间和转换版本生成稳定缓存名。"""
    stat = os.stat(source_path)
    mtime_ns = getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1000000000))
    payload = "%s|%d|%d|%s|%s|%.1f" % (
        os.path.abspath(source_path), stat.st_size, mtime_ns, kind,
        _CONVERT_VERSION, IMAGE_DPI,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]


def _store_cached_pdf(source_path: str, kind: str, data: bytes) -> str:
    """把转换后的 PDF 字节写入临时缓存，返回缓存路径。"""
    if not isinstance(data, (bytes, bytearray)) or not bytes(data).startswith(b"%PDF"):
        raise InvoiceError("转换结果不是有效的 PDF：%s" % os.path.basename(source_path))
    target = os.path.join(_converted_dir(), _cache_key(source_path, kind) + ".pdf")
    if os.path.isfile(target) and os.path.getsize(target) > 100:
        return target
    fd, tmp_path = tempfile.mkstemp(
        prefix="tmp_", suffix=".pdf", dir=os.path.dirname(target)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_path, target)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return target


def _normalize_image_frame(image: "Image.Image") -> "Image.Image":
    """把一帧图片转为白底 RGB，并按 EXIF 方向摆正、限制最大边长。"""
    try:
        frame = ImageOps.exif_transpose(image)
    except Exception:
        frame = image.copy()
    if frame is image:
        frame = frame.copy()
    has_alpha = frame.mode in ("RGBA", "LA") or (
        frame.mode == "P" and "transparency" in frame.info
    )
    if has_alpha:
        rgba = frame.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        frame = background
    elif frame.mode != "RGB":
        frame = frame.convert("RGB")
    width, height = frame.size
    longest = max(width, height)
    if longest > IMAGE_MAX_SIDE:
        scale = float(IMAGE_MAX_SIDE) / float(longest)
        frame = frame.resize(
            (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
            Image.LANCZOS,
        )
    return frame


def _image_to_pdf_bytes(path: str) -> bytes:
    """把图片转为 PDF 字节：每帧一页（多页 TIFF 会拆成多张发票）。"""
    try:
        with Image.open(path) as image:
            frame_count = int(getattr(image, "n_frames", 1) or 1)
            # 仅多页 TIFF 视为多张发票；GIF/WebP 动画只取第一帧。
            if image.format == "TIFF" and frame_count > 1:
                frames = []
                for index in range(frame_count):
                    image.seek(index)
                    frames.append(_normalize_image_frame(image))
            else:
                frames = [_normalize_image_frame(image)]
    except InvoiceError:
        raise
    except Exception as exc:
        raise InvoiceError("无法打开图片：%s（%s）" % (os.path.basename(path), exc))

    document = fitz.open()
    try:
        for frame in frames:
            width, height = frame.size
            if width <= 0 or height <= 0:
                continue
            page_width = max(1.0, width * 72.0 / IMAGE_DPI)
            page_height = max(1.0, height * 72.0 / IMAGE_DPI)
            page = document.new_page(width=page_width, height=page_height)
            buffer = io.BytesIO()
            frame.save(
                buffer, "JPEG", quality=IMAGE_JPEG_QUALITY, optimize=True
            )
            page.insert_image(page.rect, stream=buffer.getvalue())
        if document.page_count <= 0:
            raise InvoiceError("图片中没有可用内容：%s" % os.path.basename(path))
        return document.tobytes(garbage=3, deflate=True)
    finally:
        document.close()


def _build_ofd_pdf_bytes(path: str) -> bytes:
    try:
        import invoice_ofd
    except Exception as exc:
        raise InvoiceError("OFD 解析模块不可用：%s" % exc)
    try:
        return invoice_ofd.ofd_to_pdf_bytes(path)
    except invoice_ofd.OfdError as exc:
        raise InvoiceError(str(exc))
    except InvoiceError:
        raise
    except Exception as exc:
        raise InvoiceError("无法读取 OFD 发票：%s（%s）" % (os.path.basename(path), exc))


def _build_xml_pdf_bytes(path: str) -> bytes:
    try:
        import invoice_xml
    except Exception as exc:
        raise InvoiceError("XML 解析模块不可用：%s" % exc)
    try:
        info = invoice_xml.load_xml_data(path)
        return invoice_xml.xml_to_pdf_bytes(info)
    except invoice_xml.XmlInvoiceError as exc:
        raise InvoiceError(str(exc))
    except InvoiceError:
        raise
    except Exception as exc:
        raise InvoiceError("无法读取 XML 发票：%s（%s）" % (os.path.basename(path), exc))


def _ensure_converted_pdf(source_path: str, kind: str) -> str:
    """返回源文件对应的缓存 PDF 路径；不存在时即时转换。"""
    if not os.path.isfile(source_path):
        raise InvoiceError("文件不存在：%s" % source_path)
    target = os.path.join(_converted_dir(), _cache_key(source_path, kind) + ".pdf")
    if os.path.isfile(target) and os.path.getsize(target) > 100:
        return target
    if kind == "image":
        data = _image_to_pdf_bytes(source_path)
    elif kind == "ofd":
        data = _build_ofd_pdf_bytes(source_path)
    elif kind == "xml":
        data = _build_xml_pdf_bytes(source_path)
    else:
        raise InvoiceError("不支持转换的文件类型：%s" % os.path.basename(source_path))
    return _store_cached_pdf(source_path, kind, data)


def _make_text_invoice(source_path: str, kind: str, cache_path: str,
                      page_index: int, page_count: int, text: str,
                      page: "fitz.Page", extra_warning: str = "") -> Invoice:
    """根据文本渲染页（OFD / XML）构造 Invoice。"""
    invoice_no, invoice_date, amount, warning = parse_invoice_text(text)
    text_hash, image_hash, is_image_only = _page_fingerprints(page, text)
    if is_image_only:
        warning = (warning + "；" if warning else "") + "图片发票，金额需手动补录"
    if extra_warning:
        warning = (warning + "；" if warning else "") + extra_warning
    return Invoice(
        path=os.path.abspath(source_path),
        page_index=page_index,
        page_count=page_count,
        invoice_no=invoice_no,
        invoice_date=invoice_date,
        amount=amount,
        text_hash=text_hash,
        image_hash=image_hash,
        is_image_only=is_image_only,
        warning=warning,
        render_path=cache_path,
        source_format=kind,
        category=detect_category(text, source_path),
    )


def load_image(path: str) -> List[Invoice]:
    """读取一张图片发票（多页 TIFF 每帧一张），无文字层，需手动补录金额。"""
    if not os.path.isfile(path):
        raise InvoiceError("文件不存在：%s" % path)
    absolute = os.path.abspath(path)
    cache_path = _ensure_converted_pdf(absolute, "image")
    items = load_pdf(cache_path)
    for item in items:
        item.path = absolute
        item.category = detect_category('', absolute)
        item.render_path = cache_path
        item.source_format = "image"
        item.pdf_password = ""
        # load_pdf 已把无文字层页面标为图片发票并写入补录提示。
        if not item.is_image_only:
            item.is_image_only = True
            item.warning = "图片发票，金额需手动补录"
    return items


def load_ofd(path: str) -> List[Invoice]:
    """读取 OFD 电子发票：逐页渲染为缓存 PDF 并从 OFD XML 提取文字识别。"""
    if not os.path.isfile(path):
        raise InvoiceError("文件不存在：%s" % path)
    absolute = os.path.abspath(path)
    cache_path = _ensure_converted_pdf(absolute, "ofd")
    page_texts: List[str] = []
    try:
        import invoice_ofd
        page_texts = list(invoice_ofd.ofd_text_pages(absolute) or [])
    except Exception:
        page_texts = []

    doc = fitz.open(cache_path)
    try:
        if doc.page_count <= 0:
            raise InvoiceError("OFD 中没有页面：%s" % os.path.basename(path))
        if len(page_texts) != doc.page_count:
            page_texts = [
                doc.load_page(index).get_text("text", sort=True) or ""
                for index in range(doc.page_count)
            ]
        invoices: List[Invoice] = []
        for page_index in range(doc.page_count):
            page = doc.load_page(page_index)
            text = page_texts[page_index] if page_index < len(page_texts) else ""
            if not text.strip():
                text = page.get_text("text", sort=True) or ""
            extra_warning = "OFD 已转换为打印页，请核对版式。"
            normalized_page = normalize_text(text)
            is_continuation = (
                page_index > 0 and "价税合计" not in normalized_page
            )
            if is_continuation:
                extra_warning += (
                    "该页为续页或清单页，未单独识别价税合计，"
                    "金额不计入合计；如为独立发票请手动补录金额。"
                )
            item = _make_text_invoice(
                absolute, "ofd", cache_path, page_index, doc.page_count,
                text, page, extra_warning,
            )
            if is_continuation:
                # 续页上的“小计”“总计”属于清单分段合计，不能作为另一张
                # 发票的价税合计参与金额汇总，否则会重复统计同一张发票。
                item.amount = None
            invoices.append(item)
        return invoices
    finally:
        doc.close()


def load_xml(path: str) -> List[Invoice]:
    """读取 XML 电子发票：解析结构化字段并生成一页可打印 PDF。"""
    if not os.path.isfile(path):
        raise InvoiceError("文件不存在：%s" % path)
    absolute = os.path.abspath(path)
    try:
        import invoice_xml
    except Exception as exc:
        raise InvoiceError("XML 解析模块不可用：%s" % exc)
    try:
        info = invoice_xml.load_xml_data(absolute)
        pdf_bytes = invoice_xml.xml_to_pdf_bytes(info)
    except invoice_xml.XmlInvoiceError as exc:
        raise InvoiceError(str(exc))
    except InvoiceError:
        raise
    except Exception as exc:
        raise InvoiceError("无法读取 XML 发票：%s（%s）" % (os.path.basename(absolute), exc))
    cache_path = _store_cached_pdf(absolute, "xml", pdf_bytes)

    doc = fitz.open(cache_path)
    try:
        if doc.page_count <= 0:
            raise InvoiceError("XML 发票未能生成打印页：%s" % os.path.basename(path))
        page = doc.load_page(0)
        # XML 发票固定为“一份文件一张发票”，即使渲染异常分页也只看第 1 页，
        # 避免把同一张发票的续页误当成另一张发票参与配对。
        text = str(info.get("raw_text") or "").strip()
        if not text:
            text = page.get_text("text", sort=True) or ""
        base_warning = str(
            info.get("warning") or "XML 发票已按结构化数据生成打印页，请核对。"
        )
        invoice = _make_text_invoice(
            absolute, "xml", cache_path, 0, 1, text, page,
            base_warning,
        )
        # 结构化字段优先于正则结果，避免不同 XML 版式造成识别偏差。
        raw_no = str(info.get("invoice_no") or "").strip()
        raw_date = str(info.get("invoice_date") or "").strip()
        raw_amount = info.get("amount")
        if raw_no:
            invoice.invoice_no = raw_no
        if raw_date:
            invoice.invoice_date = raw_date
        if raw_amount not in (None, ""):
            try:
                invoice.amount = parse_money_value(raw_amount)
            except (ValueError, InvalidOperation):
                pass
        # 保留缺金额/明细截断等结构化提示；XML 固定为一份文件一张发票。
        invoice.warning = base_warning
        return [invoice]
    finally:
        doc.close()


def reparse_invoice(invoice: Invoice) -> Invoice:
    """按原文件格式重新读取指定页，返回新的 Invoice（不改动原对象）。"""
    items = load_invoice(invoice.path, invoice.pdf_password or None)
    for item in items:
        if item.page_index == invoice.page_index:
            if invoice.display_name:
                item.set_archive_name(invoice.display_name)
            return item
    raise InvoiceError("找不到对应页面")


# ---- ZIP 压缩包批量导入 ---------------------------------------------------

def _archive_root() -> str:
    directory = os.path.join(
        tempfile.gettempdir(), "InvoicePrintAssistant", "archives"
    )
    os.makedirs(directory, exist_ok=True)
    if not _TEMP_CLEANED["archives"]:
        _TEMP_CLEANED["archives"] = True
        _prune_temp_dir(directory, ("zip_",))
    return directory


def _extract_zip_member(archive: "zipfile.ZipFile", info: "zipfile.ZipInfo",
                        dest_path: str, remaining: int, archive_name: str) -> None:
    written = 0
    try:
        with archive.open(info) as source, open(dest_path, "wb") as target:
            while True:
                chunk = source.read(256 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > remaining:
                    raise InvoiceError("压缩包内容过大，已跳过：%s" % archive_name)
                target.write(chunk)
    except InvoiceError:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        raise
    except (RuntimeError, zipfile.BadZipFile) as exc:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        raise InvoiceError("无法读取压缩包：%s（%s）" % (archive_name, exc))


def expand_archive(path: str, _depth: int = 0,
                   _prefix: str = "") -> List[Tuple[str, str]]:
    """
    把 ZIP 压缩包中支持的发票文件安全解压到临时目录。

    返回 [(解压后的临时文件路径, 显示名), ...]；显示名形如
    "报销.zip / 子目录/发票.jpg"。只读取压缩包，不修改原文件；临时文件
    在程序退出时清理。嵌套 ZIP 最多展开 MAX_ARCHIVE_DEPTH 层。
    """
    if not os.path.isfile(path):
        raise InvoiceError("文件不存在：%s" % path)
    absolute = os.path.abspath(path)
    archive_name = os.path.basename(absolute)
    label_prefix = _prefix or archive_name
    if _depth > MAX_ARCHIVE_DEPTH:
        raise InvoiceError("压缩包嵌套过深，已跳过：%s" % label_prefix)
    try:
        archive = zipfile.ZipFile(absolute)
    except (zipfile.BadZipFile, OSError) as exc:
        raise InvoiceError("无法读取压缩包：%s（%s）" % (archive_name, exc))

    target_dir = tempfile.mkdtemp(prefix="zip_", dir=_archive_root())
    atexit.register(shutil.rmtree, target_dir, True)
    results: List[Tuple[str, str]] = []
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise InvoiceError("压缩包内文件过多，已跳过：%s" % archive_name)
        total_size = sum(max(0, int(info.file_size)) for info in infos)
        if total_size > MAX_ARCHIVE_TOTAL_BYTES:
            raise InvoiceError("压缩包内容过大，已跳过：%s" % archive_name)
        infos.sort(key=lambda item: item.filename.lower())
        counter = 0
        for info in infos:
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise InvoiceError("压缩包已加密，无法读取：%s" % archive_name)
            raw_name = info.filename.replace("\\", "/")
            parts = [
                part for part in raw_name.split("/")
                if part not in ("", ".", "..")
            ]
            if not parts or parts[0] == "__MACOSX":
                continue
            if any(part.startswith(".") for part in parts):
                continue
            relative = "/".join(parts)
            ext = os.path.splitext(relative)[1].lower()
            if ext not in IMPORT_EXTENSIONS:
                continue
            counter += 1
            member_path = os.path.join(target_dir, "member_%03d%s" % (counter, ext))
            remaining = max(1, MAX_ARCHIVE_TOTAL_BYTES - total_size + int(info.file_size))
            _extract_zip_member(archive, info, member_path, remaining, archive_name)
            if ext in ARCHIVE_EXTENSIONS:
                if _depth >= MAX_ARCHIVE_DEPTH:
                    continue
                results.extend(
                    expand_archive(
                        member_path, _depth + 1,
                        label_prefix + " / " + relative,
                    )
                )
            else:
                results.append((member_path, label_prefix + " / " + relative))
    if not results:
        raise InvoiceError("压缩包为空或不包含支持的发票文件：%s" % label_prefix)
    return results


def load_invoice(path: str, password: Optional[str] = None) -> List[Invoice]:
    """
    统一导入入口：按扩展名分发到 PDF / 图片 / OFD / XML / ZIP。

    ZIP 会展开后逐个读取；个别成员损坏时跳过，全部失败才报错。
    """
    if not os.path.isfile(path):
        raise InvoiceError("文件不存在：%s" % path)
    kind = file_kind(path)
    if kind == "pdf":
        return load_pdf(path, password)
    if kind == "image":
        return load_image(path)
    if kind == "ofd":
        return load_ofd(path)
    if kind == "xml":
        return load_xml(path)
    if kind == "zip":
        members = expand_archive(path)
        invoices: List[Invoice] = []
        errors: List[str] = []
        for member_path, display_name in members:
            try:
                items = load_invoice(member_path)
            except Exception as exc:
                errors.append("%s：%s" % (display_name, exc))
                continue
            for item in items:
                item.set_archive_name(display_name)
            invoices.extend(items)
        if not invoices:
            detail = ("；" + errors[0]) if errors else ""
            raise InvoiceError(
                "压缩包中没有可读取的发票：%s%s" % (os.path.basename(path), detail)
            )
        return invoices
    raise InvoiceError(
        "不支持的文件类型：%s（支持 PDF、图片、OFD、XML、ZIP）"
        % os.path.basename(path)
    )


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


def _source_pdf_path(invoice: Invoice) -> str:
    """返回用于合并/预览的 PDF 路径。

    PDF 发票直接读取原文件；图片 / OFD / XML 发票读取转换缓存（必要时按
    原文件重建缓存）。原始发票文件始终只读，不会被修改。
    """
    kind = invoice.source_format or "pdf"
    if kind == "pdf":
        return invoice.path
    candidates = [invoice.render_path]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    if not os.path.isfile(invoice.path):
        raise InvoiceError("发票源文件不存在，请重新添加：%s" % invoice.file_name)
    if kind in ("image", "ofd", "xml"):
        invoice.render_path = _ensure_converted_pdf(invoice.path, kind)
        return invoice.render_path
    return invoice.path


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
                options: Optional[LayoutOptions] = None, *,
                page_indices: Optional[Sequence[int]] = None) -> CompositePDF:
    """
    合成打印版 PDF。按版式设置排列：上下/左右两张，或每页一张；
    支持 A4 纵向/横向。

    返回 CompositePDF；调用方使用完毕后必须 close()（或使用 with）。
    """
    opts = (options or LayoutOptions()).validated()
    plans = plan_pages(invoices, opts.per_page)
    # 打印子集只打开选中页的源文件，页脚仍按整份文档编号、合计。
    total_pages = len(plans)
    if page_indices is not None:
        if any(not 0 <= page < total_pages for page in page_indices):
            raise ValueError("打印页码超出范围")
        plans = [plans[page] for page in page_indices]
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
                source_path = _source_pdf_path(invoice)
                source = sources.get(source_path)
                if source is None:
                    password = invoice.pdf_password if invoice.source_format == "pdf" else ""
                    source = _open_source(source_path, password)
                    sources[source_path] = source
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
                    total_pages,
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
