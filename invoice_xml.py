# -*- coding: utf-8 -*-
"""XML 电子发票解析与打印页生成。

支持常见数电票（EInvoice/...）与旧版税控电子发票（Fphm/Kprq/Jshj 等）
以及中文标签的 XML。所有字段都从本机文件读取，不联网、不执行外部实体。
一个 XML 文件始终生成一页 A4 打印页（210mm 宽），明细较多时自动压缩行高，
仍超出时只截断显示条数并给出提示，原始 XML 不会被修改。
"""
import codecs
import os
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import fitz


MAX_XML_BYTES = 20 * 1024 * 1024
MAX_XML_ELEMENTS = 50000
MAX_XML_DEPTH = 64
MAX_ITEMS = 200
MAX_FIELD_CHARS = 4000

A4_WIDTH = 595.28
A4_HEIGHT = 841.89
MARGIN = 30.0

INK = (0.10, 0.12, 0.16)
MUTED = (0.38, 0.42, 0.48)
ACCENT = (0.08, 0.29, 0.50)
ACCENT_DARK = (0.07, 0.24, 0.42)
RULE = (0.78, 0.81, 0.86)
SOFT = (0.94, 0.96, 0.98)
ZEBRA = (0.975, 0.982, 0.990)
MISSING_COLOR = (0.64, 0.22, 0.16)


class XmlInvoiceError(ValueError):
    """XML 文件损坏、不安全或不能识别为发票时抛出。"""


# ---------------------------------------------------------------------------
# 标签名归一化与字段候选
# ---------------------------------------------------------------------------

_KEY_STRIP_RE = re.compile(r"[\s\-_.·/\\:：()（）\[\]【】{}]+")


def _local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        tag = tag.rsplit("}", 1)[-1]
    if ":" in tag:
        tag = tag.rsplit(":", 1)[-1]
    return tag.strip()


def _key(tag_or_element: Any) -> str:
    if isinstance(tag_or_element, str):
        name = tag_or_element
    else:
        name = tag_or_element.tag
    return _KEY_STRIP_RE.sub("", _local_name(name).lower())


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = (
        text.replace("\u00a0", " ")
        .replace("\u3000", " ")
        .replace("\u200b", "")
        .replace("\ufeff", "")
    )
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"[\x00-\x1f\x7f]", "", text)
    return text[:MAX_FIELD_CHARS]


_FULLWIDTH_TRANS = {ord("０") + i: ord("0") + i for i in range(10)}
for _src, _dst in (
    ("．", "."), ("，", ","), ("－", "-"), ("＋", "+"), ("（", "("), ("）", ")"),
):
    _FULLWIDTH_TRANS[ord(_src)] = ord(_dst)


def _ascii_digits(text: str) -> str:
    return text.translate(_FULLWIDTH_TRANS)


_ITEM_CONTAINERS = {
    "issuiteminformation",
    "issueiteminformation",
    "invoiceitem",
    "invoiceitems",
    "item",
    "items",
    "goodsitem",
    "goodsitems",
    "lineitem",
    "lineitems",
    "detail",
    "details",
    "itemdetail",
    "itemdetails",
    "mx",
    "发票明细",
    "商品明细",
    "货物或应税劳务",
    "货物或应税劳务服务名称",
    "明细",
    "项目",
    "项目明细",
    "货物明细",
    "服务明细",
}

_INVOICE_ROOTS = {
    "einvoice",
    "electronicinvoice",
    "einvoicexml",
    "invoice",
    "invoicexml",
    "invoiceinfo",
    "xinvoice",
    "kp",
    "fapiao",
    "发票",
    "电子发票",
    "数电票",
    "增值税发票",
    "增值税电子发票",
    "增值税电子普通发票",
    "增值税电子专用发票",
}

_ALIASES_NO = (
    "invoicenumber", "invoiceno", "invoiceid", "fphm", "发票号码", "票据号码", "发票号",
    "einvoiceid", "eiid", "invoice_num", "invoicenum", "fphm_dm",
)
_ALIASES_CODE = (
    "invoicecode", "fpdm", "发票代码", "发票代码号码", "invoice_code",
)
_ALIASES_DATE = (
    "issuetime", "kprq", "开票日期", "invoicedate", "issuedate", "billingdate",
    "requesttime", "billdate", "createdate", "tradedate", "date", "填开日期", "开票时间",
)
_ALIASES_SELLER = (
    "sellername", "xsfmc", "销方名称", "销售方名称", "销货方名称", "销售方", "销方",
    "seller", "销售单位名称", "销货单位名称", "sellername_cn",
)
_ALIASES_BUYER = (
    "buyername", "gmfmc", "购方名称", "购买方名称", "购货方名称", "购买方", "购方",
    "buyer", "购货单位名称", "购买单位名称", "buyername_cn",
)
_ALIASES_SELLER_ID = (
    "selleridnum", "xsfnsrsbh", "销方纳税人识别号", "销售方纳税人识别号",
    "销方税号", "销售方税号", "sellertaxid", "sellertaxno", "sellertaxnum",
    "sellertaxpayerid", "sellerid", "sellercreditcode", "selleruscc",
)
_ALIASES_BUYER_ID = (
    "buyeridnum", "gmfnsrsbh", "购方纳税人识别号", "购买方纳税人识别号",
    "购方税号", "购买方税号", "buyertaxid", "buyertaxno", "buyertaxnum",
    "buyertaxpayerid", "buyerid", "buyercreditcode", "buyeruscc",
)
_ALIASES_SELLER_ADDR = (
    "selleraddr", "xsfdz", "销售方地址", "销方地址", "卖方地址", "销方地址电话",
    "selleraddress", "selleraddr_cn",
)
_ALIASES_SELLER_TEL = (
    "sellertelnum", "xsfdh", "销售方电话", "销方电话", "sellertel", "sellerphone",
)
_ALIASES_BUYER_ADDR = (
    "buyeraddr", "gmfdz", "购买方地址", "购方地址", "买方地址", "购方地址电话",
    "buyeraddress", "buyeraddr_cn",
)
_ALIASES_BUYER_TEL = (
    "buyertelnum", "gmfdh", "购买方电话", "购方电话", "buyertel", "buyerphone",
)
_ALIASES_SELLER_BANK = (
    "sellerbank", "sellerbankname", "xsfyh", "销售方开户行", "销方开户行",
    "卖方开户行", "销售方开户银行", "销方开户银行",
)
_ALIASES_SELLER_ACCOUNT = (
    "sellerbankaccount", "selleraccount", "xsfzh", "销售方账号", "销方账号",
    "销售方银行账号", "销方银行账号", "卖方账号",
)
_ALIASES_BUYER_BANK = (
    "buyerbank", "buyerbankname", "gmfyh", "购买方开户行", "购方开户行",
    "买方开户行", "购买方开户银行", "购方开户银行",
)
_ALIASES_BUYER_ACCOUNT = (
    "buyerbankaccount", "buyeraccount", "gmfzh", "购买方账号", "购方账号",
    "购买方银行账号", "购方银行账号", "买方账号",
)
_ALIASES_DRAWER = ("drawer", "kpr", "开票人", "开票员", "开票人员")
_ALIASES_PAYEE = ("payee", "skr", "收款人", "收款员")
_ALIASES_REVIEWER = ("reviewer", "fhr", "复核人", "复核员", "复核")
_ALIASES_CHECK = ("checkcode", "jym", "校验码", "验证码")
_ALIASES_WORDS = (
    "totaltaxincludedamountinchinese", "jshjdx", "价税合计大写", "价税合计大写金额",
    "大写金额", "金额大写", "amountinwords", "amountinchinese", "人民币大写",
)
_ALIASES_REMARK = ("remark", "remarks", "bz", "备注", "附注")
_ALIASES_TYPE = ("invoicetype", "fplx", " fpzl".strip(), "发票类型", "发票种类", "发票名称")
_ALIASES_TITLE = ("title", "发票标题", "fpmc", "invoicename")

_ALIASES_TOTAL = (
    "totaltaxincludedamount", "jshj", "价税合计", "价税合计小写", "小写金额",
    "含税金额", "价税合计金额", "totalamountwithtax", "totalamountincludingtax",
    "totalincludedamount", "invoiceamount", "发票金额", "票面金额", "总金额", "合计价税",
)
_ALIASES_WITHOUT_TAX = (
    "totalamwithouttax", "hjje", "合计金额", "不含税金额", "金额合计",
    "totaltaxexclusiveamount", "totalamountwithouttax", "taxexclusiveamount",
    "amountwithouttax", "不含税价", "不含税总额", "合计不含税金额",
)
_ALIASES_TAX = (
    "totaltaxam", "hjse", "合计税额", "税额合计", "totaltaxamount", "totalamounttax",
    "taxamounttotal", "totaltax", "税额", "合计的税额", "税额总计",
)

_ITEM_NAME_ALIASES = (
    "itemname", "goodsname", "hwlwmc", "xmmc", "项目名称", "货物或应税劳务名称",
    "货物或应税劳务服务名称", "货物名称", "商品名称", "品名", "服务名称", "name", "名称", "fmmc",
)
_ITEM_SPEC_ALIASES = ("specification", "spec", "ggxh", "规格型号", "型号", "规格")
_ITEM_UNIT_ALIASES = ("meaunits", "unit", "dw", "单位", "计量单位")
_ITEM_QTY_ALIASES = ("quantity", "sl", "qty", "数量")
_ITEM_PRICE_ALIASES = ("unprice", "unitprice", "dj", "单价")
_ITEM_AMOUNT_ALIASES = ("amount", "je", "金额")
_ITEM_RATE_ALIASES = ("taxrate", "slv", "税率", "征收率")
_ITEM_TAX_ALIASES = ("comtaxam", "taxamount", "se", "税额")
_ITEM_TOTAL_ALIASES = ("totaltaxincludedamount", "含税金额", "价税合计", "含税销售额")


# ---------------------------------------------------------------------------
# 读取、安全校验与解析
# ---------------------------------------------------------------------------


def _decode_xml(raw: bytes) -> str:
    if not raw or not raw.strip():
        raise XmlInvoiceError("XML 文件为空，无法读取。")
    declared = None
    match = re.search(
        br'<\?xml[^>]*encoding\s*=\s*["\']([A-Za-z0-9._\-]+)["\']', raw[:600], re.I
    )
    if match:
        declared = match.group(1).decode("ascii", "ignore")
    if raw.startswith(codecs.BOM_UTF8):
        candidates = ["utf-8-sig"]
    elif raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        candidates = ["utf-16"]
    elif declared:
        name = declared.lower()
        if name in ("gbk", "gb2312", "gb18030", "cp936"):
            # 少数导出器会写错 XML 声明；先按 UTF-8 试，失败再用中文编码。
            candidates = ["utf-8-sig", "gb18030"]
        else:
            candidates = [declared, "utf-8-sig", "gb18030"]
    else:
        candidates = ["utf-8-sig", "gb18030"]
    seen = set()
    for encoding in candidates:
        key = encoding.lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            text = raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        if text.startswith("\ufeff"):
            text = text[1:]
        return text
    raise XmlInvoiceError("XML 文本编码无法识别或文件已损坏，请确认文件为有效 XML。")


def _reject_unsafe_xml_text(text: str) -> None:
    upper = text.upper()
    for marker in ("<!DOCTYPE", "<!ENTITY", "<!ELEMENT", "<!ATTLIST", "<!NOTATION"):
        if marker in upper:
            raise XmlInvoiceError("XML 含有 DTD/ENTITY 声明，已出于安全原因拒绝解析。")


def _read_xml_root(path: Any) -> ET.Element:
    if not isinstance(path, (str, bytes, os.PathLike)):
        raise XmlInvoiceError("XML 路径不正确。")
    try:
        path = os.fspath(path)
        stat = os.stat(path)
    except (OSError, ValueError) as exc:
        raise XmlInvoiceError("无法读取 XML 文件：%s" % (exc,))
    if not os.path.isfile(path):
        raise XmlInvoiceError("XML 文件不存在或不是普通文件。")
    if stat.st_size <= 0:
        raise XmlInvoiceError("XML 文件为空，无法读取。")
    if stat.st_size > MAX_XML_BYTES:
        raise XmlInvoiceError(
            "XML 文件超过 20 MB 上限（%.1f MB），已拒绝读取。"
            % (stat.st_size / (1024.0 * 1024.0),)
        )
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_XML_BYTES + 1)
    except OSError as exc:
        raise XmlInvoiceError("无法读取 XML 文件：%s" % (exc,))
    if len(raw) > MAX_XML_BYTES:
        raise XmlInvoiceError("XML 文件超过 20 MB 上限，已拒绝读取。")
    text = _decode_xml(raw)
    _reject_unsafe_xml_text(text)
    # 去掉声明后交给 ElementTree；编码已经由 Python 解码完成。
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
    if not body.strip():
        raise XmlInvoiceError("XML 文件没有根元素，无法读取。")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise XmlInvoiceError("XML 格式不正确或文件已损坏：%s" % (exc,))
    if root is None:
        raise XmlInvoiceError("XML 文件没有根元素，无法读取。")
    return root


def _collect_nodes(root: ET.Element) -> List[Tuple[ET.Element, Tuple[str, ...]]]:
    """按文档顺序收集 (元素, 祖先及自身归一化标签路径)，同时限制节点数和深度。"""
    nodes: List[Tuple[ET.Element, Tuple[str, ...]]] = []
    counter = [0]

    def visit(element: ET.Element, path: Tuple[str, ...]) -> None:
        counter[0] += 1
        if counter[0] > MAX_XML_ELEMENTS:
            raise XmlInvoiceError("XML 节点数量过多，已拒绝解析（上限 %d 个节点）。" % MAX_XML_ELEMENTS)
        if len(path) > MAX_XML_DEPTH:
            raise XmlInvoiceError("XML 嵌套层级过深，已拒绝解析（上限 %d 层）。" % MAX_XML_DEPTH)
        here = path + (_key(element),)
        nodes.append((element, here))
        for child in list(element):
            visit(child, here)

    visit(root, ())
    return nodes


def _to_decimal(raw: Any) -> Optional[Decimal]:
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        value = raw
    elif isinstance(raw, (int, float)):
        value = Decimal(str(raw))
    else:
        text = _clean_text(raw)
        if not text:
            return None
        text = _ascii_digits(text)
        negative = False
        if text.startswith("(") and text.endswith(")"):
            negative = True
            text = text[1:-1]
        text = text.replace("\u00a5", "").replace("\uffe5", "")
        text = text.replace("$", "").replace("CNY", "").replace("RMB", "")
        text = re.sub(r"[\s,，元圆整]", "", text)
        text = text.replace("−", "-")
        if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
            return None
        try:
            value = Decimal(text)
        except InvalidOperation:
            return None
        if negative:
            value = -value
    if not value.is_finite():
        return None
    return value


def _money_str(raw: Any) -> str:
    """把金额规范为两位小数的字符串；无效时返回空串。"""
    value = _to_decimal(raw)
    if value is None:
        return ""
    try:
        quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return ""
    if quantized == 0:
        quantized = abs(quantized)
    return format(quantized, "f")


def _parse_date_value(raw: Any) -> str:
    text = _clean_text(raw)
    if not text:
        return ""
    text = _ascii_digits(text)
    patterns = (
        r"([12]\d{3})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?",
        r"(?<!\d)([12]\d{3})(\d{2})(\d{2})(?:\d{6})?(?!\d)",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            try:
                year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
            except (ValueError, IndexError):
                continue
            if not (1990 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31):
                continue
            # 用日期回算校验 2 月 30 日等非法日期。
            try:
                import datetime
                datetime.date(year, month, day)
            except ValueError:
                continue
            return "%04d-%02d-%02d" % (year, month, day)
    return ""


def _make_leaf_records(
    nodes: Sequence[Tuple[ET.Element, Tuple[str, ...]]]
) -> List[Dict[str, Any]]:
    leaves: List[Dict[str, Any]] = []
    for element, path in nodes:
        if len(element) != 0:
            continue
        value = _clean_text(element.text)
        if not value:
            continue
        leaves.append(
            {
                "key": path[-1],
                "value": value,
                "path": path,
                "outside_items": not any(part in _ITEM_CONTAINERS for part in path[:-1]),
            }
        )
    return leaves


def _pick_raw(
    leaves: Sequence[Dict[str, Any]], aliases: Sequence[str], *, outside_only: bool = True
) -> Tuple[str, Optional[Dict[str, Any]]]:
    for alias in aliases:
        for leaf in leaves:
            if outside_only and not leaf["outside_items"]:
                continue
            if leaf["key"] == alias and leaf["value"]:
                return leaf["value"], leaf
    return "", None


def _pick_money(
    leaves: Sequence[Dict[str, Any]], aliases: Sequence[str]
) -> str:
    for alias in aliases:
        for leaf in leaves:
            if not leaf["outside_items"] or leaf["key"] != alias:
                continue
            result = _money_str(leaf["value"])
            if result:
                return result
    return ""


def _pick_date(leaves: Sequence[Dict[str, Any]], aliases: Sequence[str]) -> str:
    for alias in aliases:
        for leaf in leaves:
            if not leaf["outside_items"] or leaf["key"] != alias:
                continue
            result = _parse_date_value(leaf["value"])
            if result:
                return result
    return ""


def _has_container_descendant(element: ET.Element) -> bool:
    stack = list(element)
    while stack:
        node = stack.pop()
        if _key(node) in _ITEM_CONTAINERS:
            return True
        stack.extend(list(node))
    return False


def _collect_items(
    nodes: Sequence[Tuple[ET.Element, Tuple[str, ...]]]
) -> Tuple[List[Dict[str, str]], int]:
    candidates: List[ET.Element] = []
    for element, path in nodes:
        if len(element) == 0:
            continue
        if path[-1] not in _ITEM_CONTAINERS:
            continue
        # 外层 <Items>/<Mx> 若还包含真正的明细容器，就跳过，只取最内层。
        if _has_container_descendant(element):
            continue
        candidates.append(element)
    total = len(candidates)
    items: List[Dict[str, str]] = []
    for container in candidates[:MAX_ITEMS]:
        values: Dict[str, str] = {}
        stack: List[ET.Element] = list(container)
        while stack:
            node = stack.pop(0)
            if len(node) == 0:
                key = _key(node)
                value = _clean_text(node.text)
                if key and value and key not in values:
                    values[key] = value
            else:
                stack = list(node) + stack

        def pick(aliases: Sequence[str]) -> str:
            for alias in aliases:
                if values.get(alias):
                    return values[alias]
            return ""

        item = {
            "name": pick(_ITEM_NAME_ALIASES),
            "spec": pick(_ITEM_SPEC_ALIASES),
            "unit": pick(_ITEM_UNIT_ALIASES),
            "quantity": pick(_ITEM_QTY_ALIASES),
            "unit_price": pick(_ITEM_PRICE_ALIASES),
            "amount": pick(_ITEM_AMOUNT_ALIASES),
            "tax_rate": pick(_ITEM_RATE_ALIASES),
            "tax_amount": pick(_ITEM_TAX_ALIASES),
            "total": pick(_ITEM_TOTAL_ALIASES),
        }
        meaningful = any(
            item[key] for key in ("name", "amount", "tax_amount", "quantity", "total", "unit_price")
        )
        if meaningful:
            items.append(item)
    return items, total


def _external_refs(root: ET.Element) -> bool:
    # ElementTree 默认不解析外部实体；这里再做一层保守检查。
    for element in root.iter():
        tag = _local_name(element.tag)
        if tag not in ("EInvoice", "Invoice", "Kp", "root"):
            pass
        for attr, value in element.attrib.items():
            lowered = (str(value) or "").lower()
            if str(attr).lower().endswith("href") and ("http://" in lowered or "https://" in lowered):
                return True
    return False


def load_xml_data(path: Any) -> Dict[str, Any]:
    """读取 XML 发票并返回结构化字段。

    无法识别为发票、文件损坏、含 DTD/ENTITY 或超过大小限制时抛出 XmlInvoiceError。
    amount_without_tax / tax_amount / amount 为两位小数字符串，缺失时为 None。
    """
    root = _read_xml_root(path)
    root_key = _key(root)
    nodes = _collect_nodes(root)
    leaves = _make_leaf_records(nodes)
    outside_leaves = [leaf for leaf in leaves if leaf["outside_items"]]

    invoice_no_raw, _ = _pick_raw(outside_leaves, _ALIASES_NO)
    invoice_no = re.sub(r"\s+", "", _ascii_digits(invoice_no_raw))
    invoice_code, _ = _pick_raw(outside_leaves, _ALIASES_CODE)
    invoice_date = _pick_date(outside_leaves, _ALIASES_DATE)
    buyer, _ = _pick_raw(outside_leaves, _ALIASES_BUYER)
    seller, _ = _pick_raw(outside_leaves, _ALIASES_SELLER)
    buyer_tax_id, _ = _pick_raw(outside_leaves, _ALIASES_BUYER_ID)
    seller_tax_id, _ = _pick_raw(outside_leaves, _ALIASES_SELLER_ID)

    amount = _pick_money(outside_leaves, _ALIASES_TOTAL)
    amount_without_tax = _pick_money(outside_leaves, _ALIASES_WITHOUT_TAX)
    tax_amount = _pick_money(outside_leaves, _ALIASES_TAX)
    if not amount and amount_without_tax and tax_amount:
        derived = _money_str(str(Decimal(amount_without_tax) + Decimal(tax_amount)))
        if derived:
            amount = derived

    items, items_total = _collect_items(nodes)
    # 明细存在但容器标签未被识别时，至少让后续“是发票”的证据更充分。
    has_known_keys = any(
        leaf["key"] in (
            "einvoice", "eiid", "invoicenumber", "fphm", "issuiteminformation",
            "totaltaxincludedamount", "jshj", "价税合计", "发票号码", "购买方名称", "销售方名称",
        )
        for leaf in leaves
    )
    markers = set()
    if invoice_no:
        markers.add("no")
    if buyer:
        markers.add("buyer")
    if seller:
        markers.add("seller")
    if amount or any(leaf["key"] in _ALIASES_TOTAL for leaf in outside_leaves):
        markers.add("total")
    if items:
        markers.add("items")
    root_ok = root_key in _INVOICE_ROOTS
    recognized = False
    if root_ok:
        recognized = bool(markers - {"items"}) or (len(markers) >= 2)
    else:
        recognized = bool(
            (invoice_no and (buyer or seller or amount or "total" in markers))
            or (len(markers) >= 3)
            or (invoice_no and ("invoice" in root_key or "发票" in root_key))
            or (has_known_keys and ("einvoice" in root_key or "invoice" in root_key or "发票" in root_key))
        )
    if not recognized:
        raise XmlInvoiceError("无法识别为发票：XML 中缺少发票号码、购销方或金额等关键字段。")

    warning_parts: List[str] = ["XML 发票已按结构化数据生成打印页，请核对。"]
    if not amount:
        warning_parts.append("XML 中未提供价税合计金额，请手动补录。")
    if len(items) < items_total:
        warning_parts.append(
            "明细较多，打印页仅显示前 %d 条（共 %d 条），完整数据见原 XML。" % (len(items), items_total)
        )

    explicit_type, _ = _pick_raw(outside_leaves, _ALIASES_TYPE)
    if explicit_type:
        invoice_type = explicit_type
    elif root_key in ("einvoice", "electronicinvoice", "einvoicexml", "数电票", "电子发票") or (
        any(leaf["key"] == "eiid" for leaf in leaves)
    ):
        invoice_type = "电子发票（数电票）"
    elif root_key in ("kp", "fapiao", "发票", "增值税电子发票", "增值税发票") or (
        any(leaf["key"] == "fphm" for leaf in leaves)
    ):
        invoice_type = "增值税电子发票"
    else:
        invoice_type = "电子发票"
    explicit_title, _ = _pick_raw(outside_leaves, _ALIASES_TITLE)
    title = explicit_title or invoice_type
    if explicit_title and explicit_type and explicit_title == explicit_type:
        title = explicit_title

    amount_words, _ = _pick_raw(outside_leaves, _ALIASES_WORDS)
    drawer, _ = _pick_raw(outside_leaves, _ALIASES_DRAWER)
    payee, _ = _pick_raw(outside_leaves, _ALIASES_PAYEE)
    reviewer, _ = _pick_raw(outside_leaves, _ALIASES_REVIEWER)
    check_code, _ = _pick_raw(outside_leaves, _ALIASES_CHECK)
    remark, _ = _pick_raw(outside_leaves, _ALIASES_REMARK)
    seller_addr, _ = _pick_raw(outside_leaves, _ALIASES_SELLER_ADDR)
    seller_tel, _ = _pick_raw(outside_leaves, _ALIASES_SELLER_TEL)
    buyer_addr, _ = _pick_raw(outside_leaves, _ALIASES_BUYER_ADDR)
    buyer_tel, _ = _pick_raw(outside_leaves, _ALIASES_BUYER_TEL)
    seller_bank, _ = _pick_raw(outside_leaves, _ALIASES_SELLER_BANK)
    seller_account, _ = _pick_raw(outside_leaves, _ALIASES_SELLER_ACCOUNT)
    buyer_bank, _ = _pick_raw(outside_leaves, _ALIASES_BUYER_BANK)
    buyer_account, _ = _pick_raw(outside_leaves, _ALIASES_BUYER_ACCOUNT)

    data: Dict[str, Any] = {
        "title": title,
        "invoice_type": invoice_type,
        "invoice_no": invoice_no,
        "invoice_code": invoice_code,
        "invoice_date": invoice_date,
        "amount": amount or None,
        "amount_without_tax": amount_without_tax or None,
        "tax_amount": tax_amount or None,
        "amount_in_words": amount_words,
        "buyer": buyer,
        "seller": seller,
        "buyer_tax_id": buyer_tax_id,
        "seller_tax_id": seller_tax_id,
        "buyer_addr": buyer_addr,
        "buyer_tel": buyer_tel,
        "seller_addr": seller_addr,
        "seller_tel": seller_tel,
        "buyer_bank": buyer_bank,
        "buyer_account": buyer_account,
        "seller_bank": seller_bank,
        "seller_account": seller_account,
        "drawer": drawer,
        "payee": payee,
        "reviewer": reviewer,
        "check_code": check_code,
        "remark": remark,
        "items": items,
        "items_total": items_total,
    }
    data["warning"] = "".join(warning_parts)
    data["raw_text"] = _build_raw_text(data)
    return data


def _build_raw_text(data: Dict[str, Any]) -> str:
    """生成给 invoice_core.parse_invoice_text 使用的文本。

    注意顺序：价税合计（大写）放在前面、小写金额放在最后，保证
    “价税合计”的最后一次出现就是小写金额那一行；金额缺失时全文不放 ¥，
    避免文本解析器误取其他金额。
    """
    lines: List[str] = []
    if data.get("invoice_no"):
        lines.append("发票号码：%s" % data["invoice_no"])
    if data.get("invoice_code"):
        lines.append("发票代码：%s" % data["invoice_code"])
    if data.get("invoice_date"):
        lines.append("开票日期：%s" % data["invoice_date"])
    if data.get("buyer"):
        lines.append("购买方：%s" % data["buyer"])
    if data.get("buyer_tax_id"):
        lines.append("购买方纳税人识别号：%s" % data["buyer_tax_id"])
    if data.get("seller"):
        lines.append("销售方：%s" % data["seller"])
    if data.get("seller_tax_id"):
        lines.append("销售方纳税人识别号：%s" % data["seller_tax_id"])
    if data.get("amount_in_words"):
        lines.append("价税合计（大写）：%s" % data["amount_in_words"])
    if data.get("amount"):
        lines.append("价税合计（小写）¥%s" % data["amount"])
    else:
        lines.append("价税合计（小写）：未提供")
    if data.get("amount_without_tax"):
        lines.append("合计金额（不含税）：%s" % data["amount_without_tax"])
    if data.get("tax_amount"):
        lines.append("合计税额：%s" % data["tax_amount"])
    items = data.get("items") or []
    if items:
        lines.append("明细：")
        for index, item in enumerate(items, 1):
            parts = []
            for key in ("name", "spec", "unit"):
                if item.get(key):
                    parts.append(item[key])
            if item.get("quantity"):
                parts.append("数量%s" % item["quantity"])
            if item.get("unit_price"):
                parts.append("单价%s" % item["unit_price"])
            if item.get("amount"):
                parts.append("金额%s" % item["amount"])
            if item.get("tax_rate"):
                parts.append("税率%s" % item["tax_rate"])
            if item.get("tax_amount"):
                parts.append("税额%s" % item["tax_amount"])
            lines.append("%d. %s" % (index, " ".join(parts)))
    if data.get("drawer"):
        lines.append("开票人：%s" % data["drawer"])
    if data.get("remark"):
        lines.append("备注：%s" % data["remark"])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 打印页渲染
# ---------------------------------------------------------------------------


def _find_font_paths(bold: bool) -> List[str]:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    font_dir = os.path.join(windir, "Fonts")
    names = (
        ["msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc", "Dengb.ttf", "Deng.ttf"]
        if bold
        else ["msyh.ttc", "simhei.ttf", "simsun.ttc", "Deng.ttf", "simfang.ttf"]
    )
    paths = [os.path.join(font_dir, name) for name in names]
    paths += [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    return paths


def _register_font(doc: "fitz.Document", page: "fitz.Page", alias: str, bold: bool) -> Optional[str]:
    for path in _find_font_paths(bold):
        if not os.path.isfile(path):
            continue
        try:
            page.insert_font(fontname=alias, fontfile=path)
            return alias
        except Exception:
            continue
    return None


def _pdf_safe(text: Any) -> str:
    if text is None:
        return ""
    text = str(text)
    text = (
        text.replace("\u00a0", " ")
        .replace("\u3000", " ")
        .replace("\u200b", "")
        .replace("\ufeff", "")
        .replace("\u00ad", "")
    )
    text = re.sub(r"\s+", " ", text)
    cleaned = []
    for ch in text:
        code = ord(ch)
        if code < 32 or code == 0x7F or 0x80 <= code < 0xA0:
            continue
        if 0xD800 <= code <= 0xDFFF or code > 0xFFFF:
            continue
        cleaned.append(ch)
    return "".join(cleaned).strip()


_NARROW_CHARS = set("ilI.,:;'|!()[]{}")
_WIDE_CHARS = set("mwMW@%")


def _text_width(text: str, size: float) -> float:
    width = 0.0
    for ch in text:
        if ch == " ":
            width += 0.28
        elif ord(ch) < 128:
            if ch in _NARROW_CHARS:
                width += 0.28
            elif ch in _WIDE_CHARS:
                width += 0.82
            elif ch.isupper():
                width += 0.64
            elif ch.isdigit():
                width += 0.56
            else:
                width += 0.53
        else:
            width += 1.0
    return width * size


def _fit_text(text: str, max_width: float, size: float, ellipsis: str = "…") -> str:
    text = _pdf_safe(text)
    if max_width <= 0:
        return ""
    if _text_width(text, size) <= max_width:
        return text
    ell_width = _text_width(ellipsis, size)
    out = ""
    used = 0.0
    for ch in text:
        w = _text_width(ch, size)
        if used + w + ell_width > max_width:
            break
        out += ch
        used += w
    return out.rstrip() + ellipsis if out else ""


class _Painter:
    def __init__(self, page: "fitz.Page", regular: str, bold: str):
        self.page = page
        self.regular = regular
        self.bold = bold

    def text(
        self,
        x: float,
        y: float,
        text: Any,
        size: float,
        *,
        bold: bool = False,
        color: Tuple[float, float, float] = INK,
        align: str = "left",
        max_width: Optional[float] = None,
    ) -> float:
        value = _pdf_safe(text)
        if not value:
            return 0.0
        if max_width is not None:
            value = _fit_text(value, max_width, size)
        width = _text_width(value, size)
        if align == "right":
            x -= width
        elif align == "center":
            x -= width / 2.0
        try:
            self.page.insert_text(
                (x, y),
                value,
                fontname=self.bold if bold else self.regular,
                fontsize=size,
                color=color,
                overlay=True,
            )
        except Exception:
            # 极少数生僻字符不被系统字体支持时，逐字降级，避免整页失败。
            safe = "".join(ch if ord(ch) < 128 else "?" for ch in value)
            try:
                self.page.insert_text(
                    (x, y),
                    safe,
                    fontname=self.bold if bold else self.regular,
                    fontsize=size,
                    color=color,
                    overlay=True,
                )
            except Exception:
                return 0.0
        return width

    def rect(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        *,
        fill: Optional[Tuple[float, float, float]] = None,
        color: Optional[Tuple[float, float, float]] = None,
        width: float = 0.6,
    ) -> None:
        rect = fitz.Rect(x0, y0, x1, y1)
        if rect.is_empty or rect.is_infinite:
            return
        try:
            self.page.draw_rect(rect, color=color, fill=fill, width=width, overlay=True)
        except Exception:
            return

    def line(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        *,
        color: Tuple[float, float, float] = RULE,
        width: float = 0.5,
    ) -> None:
        try:
            self.page.draw_line(fitz.Point(x0, y0), fitz.Point(x1, y1), color=color, width=width, overlay=True)
        except Exception:
            return


def _fmt_money(raw: Any, *, group: bool = True) -> str:
    value = _to_decimal(raw)
    if value is None:
        text = _pdf_safe(raw)
        return text or "—"
    try:
        quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return _pdf_safe(raw) or "—"
    if quantized == 0:
        quantized = abs(quantized)
    return ("{:,.2f}" if group else "{:.2f}").format(quantized)


def _fmt_quantity(raw: Any) -> str:
    value = _to_decimal(raw)
    if value is None:
        return _pdf_safe(raw) or "—"
    text = format(value.normalize(), "f")
    return text if text else "0"


def _fmt_price(raw: Any) -> str:
    value = _to_decimal(raw)
    if value is None:
        return _pdf_safe(raw) or "—"
    try:
        quantized = value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return _pdf_safe(raw) or "—"
    text = format(quantized, "f")
    if "." in text:
        whole, frac = text.split(".", 1)
        frac = frac.rstrip("0")
        if len(frac) < 2:
            frac = (frac + "00")[:2]
        text = whole + "." + frac
    return text


def _fmt_rate(raw: Any) -> str:
    text = _pdf_safe(raw)
    if not text:
        return "—"
    if text.endswith("%"):
        return text
    value = _to_decimal(text)
    if value is None:
        return text
    if Decimal("0") <= value <= Decimal("1"):
        percent = (value * Decimal("100")).normalize()
        return format(percent, "f") + "%"
    return format(value.normalize(), "f") + "%"


def _party_lines(data: Dict[str, Any], buyer: bool) -> List[Tuple[str, bool]]:
    prefix = "buyer" if buyer else "seller"
    name = data.get(prefix, "")
    tax_id = data.get(prefix + "_tax_id", "")
    addr = data.get(prefix + "_addr", "")
    tel = data.get(prefix + "_tel", "")
    bank = data.get(prefix + "_bank", "")
    account = data.get(prefix + "_account", "")
    lines: List[Tuple[str, bool]] = []
    lines.append(("名称：" + (name or "（未提供）"), True))
    lines.append(("纳税人识别号：" + (tax_id or "—"), False))
    if addr or tel:
        parts = []
        if addr:
            parts.append(addr)
        if tel:
            parts.append("电话：" + tel)
        lines.append(("地址、电话：" + "  ".join(parts), False))
    if bank or account:
        parts = []
        if bank:
            parts.append(bank)
        if account:
            parts.append("账号：" + account)
        lines.append(("开户行及账号：" + "  ".join(parts), False))
    return lines


def _draw_header(
    painter: _Painter, data: Dict[str, Any], content_width: float, right: float
) -> float:
    """绘制标题、发票号码/日期/代码等。返回购销方信息框的起始 y。"""
    painter.rect(MARGIN, 26, MARGIN + 3.2, 51, fill=ACCENT, color=None)
    painter.text(MARGIN + 9, 36, "XML 电子发票打印页", 7.4, bold=True, color=ACCENT)
    painter.text(
        right, 36, "结构化数据生成 · 非发票原件版式", 7.0, color=MUTED, align="right"
    )
    title = data.get("title") or data.get("invoice_type") or "电子发票"
    title = _fit_text(title, content_width - 20, 18.0)
    painter.text(MARGIN + content_width / 2.0, 62, title, 18.0, bold=True, align="center")
    subtitle = "由 XML 发票数据自动排版生成，请核对号码、日期、金额及明细"
    painter.text(
        MARGIN + content_width / 2.0,
        77,
        subtitle,
        7.2,
        color=MUTED,
        align="center",
        max_width=content_width,
    )
    painter.line(MARGIN, 86, right, 86, color=ACCENT, width=1.1)

    # 第一行：发票号码（左）与开票日期（右）。
    y = 103.0
    invoice_no = data.get("invoice_no") or "（未提供）"
    date = data.get("invoice_date") or "（未提供）"
    label_w = painter.text(MARGIN, y, "发票号码：", 7.4, color=MUTED)
    painter.text(MARGIN + label_w + 1, y, invoice_no, 9.2, bold=True)
    date_text = "开票日期：" + date
    painter.text(right, y, date_text, 8.6, align="right")

    code = data.get("invoice_code") or ""
    check = data.get("check_code") or ""
    if code or check:
        y2 = y + 14.0
        if code:
            lw = painter.text(MARGIN, y2, "发票代码：", 7.4, color=MUTED)
            painter.text(MARGIN + lw + 1, y2, code, 8.0)
        if check:
            painter.text(right, y2, "校验码：" + check, 7.6, color=MUTED, align="right")
        return y2 + 10.0
    return y + 11.0


def _draw_parties(
    painter: _Painter, data: Dict[str, Any], top: float, content_width: float, right: float
) -> float:
    gap = 10.0
    col_width = (content_width - gap) / 2.0
    buyer_lines = _party_lines(data, True)
    seller_lines = _party_lines(data, False)
    line_count = max(len(buyer_lines), len(seller_lines))
    box_height = 33.0 + (line_count - 1) * 11.5
    for index, (lines, label) in enumerate(((buyer_lines, "购买方信息"), (seller_lines, "销售方信息"))):
        x0 = MARGIN + index * (col_width + gap)
        x1 = x0 + col_width
        painter.rect(x0, top, x1, top + box_height, fill=SOFT, color=RULE, width=0.5)
        painter.rect(x0, top, x0 + 2.2, top + box_height, fill=ACCENT, color=None)
        painter.text(x0 + 8, top + 13.5, label, 7.4, bold=True, color=ACCENT)
        cursor = top + 28.0
        for text, is_name in lines:
            size = 8.7 if is_name else 7.1
            color = INK if is_name else MUTED
            painter.text(
                x0 + 8,
                cursor,
                text,
                size,
                bold=is_name,
                color=color,
                max_width=col_width - 15.0,
            )
            cursor += 11.5
    return top + box_height


_TABLE_COLUMNS: Tuple[Tuple[str, float, str], ...] = (
    ("序号", 22.0, "c"),
    ("项目名称", 172.0, "l"),
    ("规格型号", 70.0, "l"),
    ("单位", 28.0, "c"),
    ("数量", 40.0, "r"),
    ("单价", 58.0, "r"),
    ("金额", 58.0, "r"),
    ("税率", 38.0, "c"),
    ("税额", 49.28, "r"),
)


def _draw_items(
    painter: _Painter,
    data: Dict[str, Any],
    top: float,
    content_width: float,
    right: float,
    bottom_limit: float,
) -> float:
    """绘制明细表，返回表格底边 y。"""
    header_height = 17.0
    painter.rect(MARGIN, top, right, top + header_height, fill=ACCENT, color=None)
    x_positions: List[Tuple[float, float]] = []
    cursor = MARGIN
    for title, width, align in _TABLE_COLUMNS:
        x_positions.append((cursor, cursor + width))
        cursor += width
    x_positions[-1] = (x_positions[-1][0], right)
    header_baseline = top + header_height / 2.0 + 7.0 * 0.35
    for (title, width, align), (x0, x1) in zip(_TABLE_COLUMNS, x_positions):
        if align == "l":
            tx, talign, mw = x0 + 3.5, "left", x1 - x0 - 6.0
        elif align == "r":
            tx, talign, mw = x1 - 3.5, "right", x1 - x0 - 6.0
        else:
            tx, talign, mw = (x0 + x1) / 2.0, "center", x1 - x0 - 4.0
        painter.text(tx, header_baseline, title, 6.9, bold=True, color=(1, 1, 1), align=talign, max_width=mw)
    rows_top = top + header_height
    items = data.get("items") or []
    items_total = int(data.get("items_total") or len(items))
    max_area = max(0.0, bottom_limit - rows_top)
    min_row_height = 5.2
    max_rows = int(max_area / min_row_height) if max_area > 0 else 0
    if not items:
        row_height = min(24.0, max_area) if max_area > 0 else 0.0
        if row_height > 0:
            painter.rect(MARGIN, rows_top, right, rows_top + row_height, fill=ZEBRA, color=None)
            painter.text(
                MARGIN + content_width / 2.0,
                rows_top + row_height / 2.0 + 7.6 * 0.35,
                "XML 中未包含明细项目，完整内容请查看原文件",
                7.6,
                color=MUTED,
                align="center",
                max_width=content_width - 20,
            )
        return rows_top + row_height

    truncated = False
    visible = items
    if len(items) > max_rows:
        truncated = True
        reserve = 1 if max_rows >= 3 else 0
        visible = items[: max(1, max_rows - reserve)]
        if max_rows < 3:
            # 极端窄的可用区域：仍至少画一条并明确说明未显示完整明细。
            truncated = True
    total_rows = len(visible) + (1 if truncated else 0)
    row_height = min(12.0, max_area / max(1, total_rows))
    if row_height < 1.0:
        return rows_top
    font_size = min(7.6, max(4.4, row_height * 0.68))
    baseline_offset = row_height / 2.0 + font_size * 0.35
    for row_index, item in enumerate(visible):
        row_top = rows_top + row_index * row_height
        if row_index % 2 == 1:
            painter.rect(MARGIN, row_top, right, row_top + row_height, fill=ZEBRA, color=None)
        painter.line(MARGIN, row_top + row_height, right, row_top + row_height, color=RULE, width=0.35)
        y = row_top + baseline_offset
        values = (
            str(row_index + 1),
            item.get("name") or "—",
            item.get("spec") or "—",
            item.get("unit") or "—",
            _fmt_quantity(item.get("quantity")),
            _fmt_price(item.get("unit_price")),
            _fmt_money(item.get("amount")),
            _fmt_rate(item.get("tax_rate")),
            _fmt_money(item.get("tax_amount")),
        )
        for value, (_title, _width, align), (x0, x1) in zip(values, _TABLE_COLUMNS, x_positions):
            text = _pdf_safe(value)
            max_width = x1 - x0 - 6.0
            if align == "l":
                painter.text(x0 + 3.5, y, text, font_size, color=INK, align="left", max_width=max_width)
            elif align == "r":
                painter.text(x1 - 3.5, y, text, font_size, color=INK, align="right", max_width=max_width)
            else:
                painter.text(
                    (x0 + x1) / 2.0, y, text, font_size, color=INK, align="center", max_width=max_width
                )
    rows_bottom = rows_top + len(visible) * row_height
    if truncated:
        hidden = max(0, items_total - len(visible))
        row_top = rows_bottom
        painter.rect(MARGIN, row_top, right, row_top + row_height, fill=(0.985, 0.965, 0.94), color=None)
        painter.line(MARGIN, row_top + row_height, right, row_top + row_height, color=RULE, width=0.35)
        painter.text(
            MARGIN + content_width / 2.0,
            row_top + baseline_offset,
            "另有 %d 条明细未在此页显示（共 %d 条），完整数据见原 XML" % (hidden, items_total),
            min(7.0, font_size + 0.4),
            color=MISSING_COLOR,
            align="center",
            max_width=content_width - 10,
        )
        rows_bottom += row_height
    return rows_bottom


def _draw_summary(
    painter: _Painter,
    data: Dict[str, Any],
    table_bottom: float,
    content_width: float,
    right: float,
    page_height: float,
) -> None:
    painter.line(MARGIN, table_bottom, right, table_bottom, color=ACCENT, width=0.9)
    total_y = min(table_bottom + 18.0, page_height - MARGIN - 30.0)
    amount = data.get("amount")
    has_amount = bool(amount)
    currency = "¥" if has_amount else ""
    # 左侧：不含税金额与税额。
    left_parts: List[str] = []
    if data.get("amount_without_tax"):
        left_parts.append("合计金额（不含税）：%s%s" % (currency, _fmt_money(data["amount_without_tax"])))
    if data.get("tax_amount"):
        left_parts.append("合计税额：%s%s" % (currency, _fmt_money(data["tax_amount"])))
    left_text = "    ".join(left_parts) if left_parts else "价税合计（小写）"
    painter.text(MARGIN, total_y, left_text, 7.5, color=INK, max_width=content_width * 0.52)
    if has_amount:
        total_text = "价税合计（小写）¥" + _fmt_money(amount)
        painter.text(right, total_y + 0.8, total_text, 11.6, bold=True, color=ACCENT_DARK, align="right")
    else:
        painter.text(
            right,
            total_y + 0.4,
            "价税合计（小写）：未提供，请对照原 XML 手动补录",
            9.6,
            bold=True,
            color=MISSING_COLOR,
            align="right",
            max_width=content_width * 0.46,
        )
    upper_y = total_y + 15.0
    upper = data.get("amount_in_words") or ""
    painter.text(
        MARGIN,
        upper_y,
        "价税合计（大写）：" + (upper if upper else "—"),
        8.2,
        color=INK,
        max_width=content_width,
    )
    info_parts: List[str] = []
    if data.get("drawer"):
        info_parts.append("开票人：" + data["drawer"])
    if data.get("payee"):
        info_parts.append("收款人：" + data["payee"])
    if data.get("reviewer"):
        info_parts.append("复核人：" + data["reviewer"])
    if data.get("remark"):
        info_parts.append("备注：" + data["remark"])
    if info_parts:
        painter.text(
            MARGIN,
            upper_y + 12.0,
            "    ".join(info_parts),
            7.0,
            color=MUTED,
            max_width=content_width,
        )
    note_y = page_height - MARGIN
    note = "本页由 XML 结构化数据生成，非发票原件版式；请核对号码、日期、金额与原始电子发票。"
    painter.text(MARGIN, note_y, note, 6.2, color=MUTED, max_width=content_width - 46.0)
    painter.text(right, note_y, "第 1 / 1 页", 6.2, color=MUTED, align="right")


def xml_to_pdf_bytes(data: Dict[str, Any]) -> bytes:
    """把 load_xml_data() 的结果排版为单页 A4 PDF 字节。"""
    if not isinstance(data, dict):
        data = load_xml_data(data)
    doc = fitz.open()
    try:
        page = doc.new_page(width=A4_WIDTH, height=A4_HEIGHT)
        regular_alias = _register_font(doc, page, "FREG", False)
        bold_alias = _register_font(doc, page, "FBLD", True)
        custom_font = bool(regular_alias)
        if not regular_alias:
            regular_alias = "china-s"
        if not bold_alias:
            bold_alias = regular_alias
        painter = _Painter(page, regular_alias, bold_alias)
        content_width = A4_WIDTH - 2 * MARGIN
        right = A4_WIDTH - MARGIN
        painter.rect(0, 0, A4_WIDTH, A4_HEIGHT, fill=(1, 1, 1), color=None)
        boxes_top = _draw_header(painter, data, content_width, right)
        boxes_bottom = _draw_parties(painter, data, boxes_top, content_width, right)
        table_top = boxes_bottom + 11.0
        footer_reserve = 66.0
        bottom_limit = A4_HEIGHT - MARGIN - footer_reserve
        table_bottom = _draw_items(painter, data, table_top, content_width, right, bottom_limit)
        _draw_summary(painter, data, table_bottom, content_width, right, A4_HEIGHT)
        if custom_font:
            try:
                doc.subset_fonts()
            except Exception:
                pass
        output = doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        try:
            doc.close()
        except Exception:
            pass
    if not output.startswith(b"%PDF"):
        raise XmlInvoiceError("XML 打印页生成失败：PDF 输出无效。")
    return output


__all__ = [
    "XmlInvoiceError",
    "load_xml_data",
    "xml_to_pdf_bytes",
    "MAX_XML_BYTES",
    "MAX_ITEMS",
]
