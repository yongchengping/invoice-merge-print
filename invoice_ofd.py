# -*- coding: utf-8 -*-
"""OFD 电子发票解析与打印页转换。

OFD 本质上是一个 ZIP 容器，内部由 OFD.xml、Document.xml、页面 / 模板
Content.xml、资源文件（字体、图片、颜色、绘制参数）组成。本模块只依赖
标准库、PyMuPDF 与 Pillow，不调用任何外部程序，也不把压缩包解压到磁盘。

处理原则：
* 文本以 OFD 页面与模板中的 TextObject 为准，按坐标整理为可被
  invoice_core.parse_invoice_text 识别的文本（模板与页面合并）。
* 打印页按页生成：文本优先使用 Windows 系统中文字体（内嵌字体会先检查
  字形覆盖，避免把缺字字体用成乱码），图片做安全归一化后嵌入，路径按
  AbbreviatedData 重绘。旋转文本、模板、多页、大小写路径差异均支持。
* 遇到损坏对象、不支持的图片、退化矩阵等单独降级跳过，不让整份文件崩溃。
* XML 解析禁用 DTD/ENTITY，ZIP 限制成员数量、总大小与单成员大小，防止
  压缩炸弹与路径穿越；不信任包内任何路径。
"""
from __future__ import annotations

import io
import math
import os
import posixpath
import re
import zipfile
import zlib
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import fitz
from PIL import Image, ImageOps


class OfdError(ValueError):
    """OFD 读取 / 转换失败的统一异常（消息可直接展示给用户）。"""


class _FatalOfdError(OfdError):
    """安全或资源限制类错误，不允许被可选对象的容错逻辑吞掉。"""


# ---- 安全限制 -------------------------------------------------------------
MAX_ARCHIVE_ENTRIES = 2000
MAX_ARCHIVE_LISTING = 5000
MAX_ARCHIVE_TOTAL_BYTES = 256 * 1024 * 1024
MAX_XML_BYTES = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 48 * 1024 * 1024
MAX_FONT_BYTES = 24 * 1024 * 1024
MAX_XML_NODES = 180000
MAX_XML_DEPTH = 64
MAX_TEXT_CHARS = 20000
MAX_PATH_TOKENS = 20000
MAX_PATHS_PER_PAGE = 1200
MAX_IMAGES_PER_PAGE = 80
MAX_IMAGE_PIXELS = 40000000
IMAGE_MAX_SIDE = 3200
MM_TO_PT = 72.0 / 25.4

_DRAWING_COMMANDS = ("M", "S", "L", "Q", "B", "C", "A")
_OBJECT_TAGS = ("TextObject", "ImageObject", "PathObject", "CompositeObject")


# ---- 基础工具 -------------------------------------------------------------
def _local(tag: Any) -> str:
    """返回去掉命名空间后的本地标签名。"""
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    if ":" in tag:
        return tag.rsplit(":", 1)[-1]
    return tag


def _first_child(element: Any, local: str) -> Any:
    if element is None:
        return None
    for child in element:
        if _local(child.tag) == local:
            return child
    return None


def _find_desc(element: Any, local: str) -> Any:
    if element is None:
        return None
    for node in element.iter():
        if _local(node.tag) == local:
            return node
    return None


def _find_desc_all(element: Any, local: str) -> List[Any]:
    if element is None:
        return []
    return [node for node in element.iter() if _local(node.tag) == local]


def _attr(element: Any, name: str, default: str = "") -> str:
    if element is None:
        return default
    value = element.attrib.get(name)
    if value is None:
        return default
    return str(value)


def _child_text(element: Any, local: str, attr_names: Sequence[str] = ()) -> str:
    """读取子节点文本；若没有，再尝试属性。返回去空白字符串。"""
    if element is None:
        return ""
    for child in element:
        if _local(child.tag) == local:
            text = (child.text or "").strip()
            if text:
                return text
            for name in attr_names:
                value = child.attrib.get(name)
                if value:
                    return str(value).strip()
    for name in attr_names:
        value = element.attrib.get(name)
        if value:
            return str(value).strip()
    return ""


def _parse_float(value: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _parse_box(value: Any) -> Optional[Tuple[float, float, float, float]]:
    """解析 "x y w h" 形式的 Boundary / PhysicalBox（mm）。"""
    if value is None:
        return None
    if isinstance(value, (tuple, list)):
        parts = list(value)
    else:
        parts = str(value).replace(",", " ").split()
    if len(parts) < 2:
        return None
    nums = []
    for part in parts[:4]:
        number = _parse_float(part, None)
        if number is None:
            return None
        nums.append(number)
    if len(nums) == 2:
        return (nums[0], nums[1], 0.0, 0.0)
    if len(nums) == 3:
        return (nums[0], nums[1], nums[2], 0.0)
    return (nums[0], nums[1], nums[2], nums[3])


def _parse_ctm(value: Any) -> Optional[Tuple[float, float, float, float, float, float]]:
    if value is None:
        return None
    parts = str(value).replace(",", " ").split()
    if len(parts) < 6:
        return None
    nums = []
    for part in parts[:6]:
        number = _parse_float(part, None)
        if number is None:
            return None
        nums.append(number)
    return (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])


def _ctm_scale(ctm: Any) -> Tuple[float, float]:
    if ctm is None:
        return 1.0, 1.0
    a, b, c, d, _e, _f = ctm
    return math.hypot(a, b), math.hypot(c, d)


def _transform(ctm: Any, x: float, y: float) -> Optional[Tuple[float, float]]:
    """用 OFD 的 CTM (a b c d e f) 变换局部坐标；退化矩阵返回 None。"""
    if ctm is None:
        return (x, y)
    a, b, c, d, e, f = ctm
    sx, sy = math.hypot(a, b), math.hypot(c, d)
    if sx <= 1e-9 or sy <= 1e-9:
        return None
    return (a * x + c * y + e, b * x + d * y + f)


def _area_box(root: Any) -> Optional[Tuple[float, float]]:
    """从 Page / Template 根的 Area/PhysicalBox 读取页面尺寸（mm）。"""
    if root is None:
        return None
    area = _first_child(root, "Area")
    if area is None:
        area = _find_desc(root, "Area")
        # 避免误取嵌套模板中的 Area：仅当它确实在当前根的直接结构下。
        if area is not None and _local(root.tag) not in ("Page", "Template"):
            area = None
    box = _first_child(area, "PhysicalBox") if area is not None else None
    parsed = _parse_box(_child_text(area, "PhysicalBox", ("PhysicalBox",)) if box is not None else None)
    if parsed is None and area is not None:
        parsed = _parse_box(_attr(area, "PhysicalBox") or None)
    if not parsed:
        return None
    _x, _y, width, height = parsed
    if width <= 0 or height <= 0 or width > 5000 or height > 5000:
        return None
    return (width, height)


# ---- 颜色 / Delta ----------------------------------------------------------
def parse_delta(text: Any) -> List[float]:
    """解析 TextCode 的 DeltaX / DeltaY 队列。

    OFD 中 ``g count value`` 表示把 value 重复 count 次；普通数字为单个值。
    坐标单位 mm。遇到非法 token 跳过，保证坏数据不会导致崩溃。
    """
    if text is None:
        return []
    tokens = str(text).replace(",", " ").split()
    values: List[float] = []
    index = 0
    total = len(tokens)
    while index < total:
        token = tokens[index]
        if token == "g" or token == "G":
            if index + 2 >= total:
                break
            count_value = _parse_float(tokens[index + 1], None)
            step = _parse_float(tokens[index + 2], None)
            index += 3
            if count_value is None or step is None:
                continue
            count = int(count_value)
            if count <= 0:
                continue
            if count > 100000:
                count = 100000
            if len(values) + count > 200000:
                count = max(0, 200000 - len(values))
            values.extend([step] * count)
        else:
            step = _parse_float(token, None)
            index += 1
            if step is not None:
                values.append(step)
        if len(values) >= 200000:
            break
    return values


def _delta_at(values: Sequence[float], index: int) -> float:
    """第 index（从 1 开始，代表“非首字符”）个字符相对前一字符的偏移。"""
    if not values:
        return 0.0
    zero_based = index - 1
    if zero_based < 0:
        return 0.0
    if zero_based < len(values):
        return values[zero_based]
    return values[-1]


def _natural_advance(ch: str, size_mm: float) -> float:
    if ch in (" ", "\u3000", "\t"):
        return size_mm * 0.5
    try:
        if ord(ch) > 0x2E80:
            return size_mm
    except TypeError:
        pass
    return size_mm * 0.55


# ---- ZIP 安全读取 ---------------------------------------------------------
def _norm_rel(value: Any) -> str:
    """规范化 ZIP 成员路径；去掉绝对路径前导 /、. 与 ..，防止路径穿越。"""
    if value is None:
        return ""
    text = str(value).replace("\\", "/").strip()
    if not text:
        return ""
    parts: List[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/".join(parts)


def _join_rel(base: Any, rel: Any) -> str:
    ref = str(rel or "").replace("\\", "/").strip()
    if not ref:
        return ""
    if ref.startswith("/"):
        return _norm_rel(ref)
    base_text = str(base or "").replace("\\", "/").strip().strip("/")
    if not base_text:
        return _norm_rel(ref)
    return _norm_rel(base_text + "/" + ref)


class _Package:
    """OFD 的 ZIP 容器只读封装（大小写不敏感查找、硬性资源限制）。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self.zf: Optional[zipfile.ZipFile] = None
        self._entries: Dict[str, Tuple[str, zipfile.ZipInfo]] = {}
        self._by_name: Dict[str, str] = {}
        try:
            if not os.path.isfile(path):
                raise OfdError("无法读取 OFD 文件：文件不存在或不是普通文件")
            self.zf = zipfile.ZipFile(path, "r")
            infos = self.zf.infolist()
        except OfdError:
            raise
        except (zipfile.BadZipFile, OSError, ValueError, EOFError) as exc:
            raise OfdError("无法读取 OFD 文件：不是有效的 OFD（ZIP）容器（%s）" % exc)
        try:
            if len(infos) > MAX_ARCHIVE_LISTING:
                raise _FatalOfdError("OFD 文件包含过多条目，已拒绝处理")
            files = [info for info in infos if not info.is_dir()]
            if len(files) > MAX_ARCHIVE_ENTRIES:
                raise _FatalOfdError("OFD 文件包含过多条目，已拒绝处理")
            total_size = 0
            encrypted = False
            for info in files:
                if info.flag_bits & 0x1:
                    encrypted = True
                size = int(info.file_size or 0)
                total_size += max(0, size)
                if total_size > MAX_ARCHIVE_TOTAL_BYTES:
                    raise _FatalOfdError("OFD 文件解压后内容过大，已拒绝处理")
            if encrypted or any(info.flag_bits & 0x1 for info in infos):
                raise OfdError("OFD 文件已加密，暂不支持读取")
            for info in files:
                if info.filename.endswith("/"):
                    continue
                name = _norm_rel(info.filename)
                if not name:
                    continue
                key = name.casefold()
                if key not in self._entries:
                    self._entries[key] = (name, info)
                    self._by_name[name] = name
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self.zf is not None:
            try:
                self.zf.close()
            except Exception:
                pass
            self.zf = None

    def find(self, rel: Any) -> Optional[str]:
        name = _norm_rel(rel)
        if not name:
            return None
        entry = self._entries.get(name.casefold())
        if entry is None:
            return None
        return entry[0]

    def read(self, rel: Any, limit: int = MAX_XML_BYTES,
             required: bool = False) -> Optional[bytes]:
        actual = self.find(rel)
        if actual is None:
            if required:
                raise OfdError("OFD 文件缺少必要内容：%s" % (_norm_rel(rel) or "未知"))
            return None
        entry = self._entries.get(actual.casefold())
        if entry is None or self.zf is None:
            if required:
                raise OfdError("OFD 文件缺少必要内容：%s" % actual)
            return None
        _name, info = entry
        size = int(info.file_size or 0)
        if size > limit:
            message = "OFD 文件内容过大，已拒绝处理：%s" % posixpath.basename(actual)
            if required:
                raise _FatalOfdError(message)
            return None
        try:
            data = self.zf.read(info)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError,
                EOFError, ValueError, zlib.error):
            if required:
                raise OfdError("OFD 文件已损坏，无法读取：%s" % posixpath.basename(actual))
            return None
        if data is None:
            return None
        if len(data) > limit:
            message = "OFD 文件内容过大，已拒绝处理：%s" % posixpath.basename(actual)
            if required:
                raise _FatalOfdError(message)
            return None
        return data


# ---- 安全 XML --------------------------------------------------------------
_UNSAFE_XML_RE = re.compile(r"<\s*!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _decode_for_security(data: bytes) -> str:
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        encoding = "utf-16"
    elif data.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        match = re.search(br"encoding\s*=\s*[\"']\s*([A-Za-z0-9_.\-]+)", data[:2048], re.I)
        encoding = match.group(1).decode("ascii", "ignore") if match else "utf-8"
    try:
        return data.decode(encoding, "replace")
    except (LookupError, UnicodeError):
        return data.decode("utf-8", "replace")


def _check_xml_tree(root: Any) -> None:
    count = 0
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > MAX_XML_NODES:
            raise _FatalOfdError("OFD 文件中的 XML 节点过多，已拒绝处理")
        if depth > MAX_XML_DEPTH:
            raise _FatalOfdError("OFD 文件中的 XML 嵌套过深，已拒绝处理")
        for child in list(node):
            stack.append((child, depth + 1))


def _parse_xml_bytes(data: bytes, label: str = "XML") -> Any:
    if data is None:
        raise OfdError("OFD 文件中的 %s 为空" % label)
    if len(data) > MAX_XML_BYTES:
        raise _FatalOfdError("OFD 文件中的 %s 过大，已拒绝处理" % label)
    decoded = _decode_for_security(data)
    if _UNSAFE_XML_RE.search(decoded):
        raise _FatalOfdError("OFD 文件包含不安全的 XML 声明（DTD/ENTITY），已拒绝处理")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise OfdError("OFD 文件中的 %s 无法解析（%s）" % (label, exc))
    except (ValueError, LookupError) as exc:
        raise OfdError("OFD 文件中的 %s 编码无效（%s）" % (label, exc))
    _check_xml_tree(root)
    return root


# ---- 文档 / 资源解析 -------------------------------------------------------
class _OfdDocument:
    def __init__(self, path: str) -> None:
        self.path = path
        self.pkg = _Package(path)
        self.doc_dir = ""
        self.page_area: Optional[Tuple[float, float]] = None
        self.pages: List[Dict[str, Any]] = []
        self.templates: Dict[str, Dict[str, Any]] = {}
        self.fonts: Dict[str, Dict[str, Any]] = {}
        self.images: Dict[str, Dict[str, Any]] = {}
        self.colors: Dict[str, str] = {}
        self.drawparams: Dict[str, Dict[str, Any]] = {}
        self._embedded_fonts: Dict[str, Optional[Any]] = {}
        try:
            self._init()
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        try:
            self.pkg.close()
        except Exception:
            pass

    # -- XML / 路径 ---------------------------------------------------------
    def _read_xml_actual(self, actual: Any, label: str = "XML") -> Any:
        if not actual:
            raise OfdError("OFD 文件缺少%s" % label)
        data = self.pkg.read(actual, MAX_XML_BYTES, required=True)
        if data is None:
            raise OfdError("OFD 文件缺少%s" % label)
        return _parse_xml_bytes(data, label)

    def _resolve_rel(self, base_dir: str, ref: Any) -> Optional[str]:
        ref_text = str(ref or "").replace("\\", "/").strip()
        if not ref_text:
            return None
        candidates: List[str] = []
        if ref_text.startswith("/"):
            candidates.append(_norm_rel(ref_text))
        else:
            candidates.append(_join_rel(base_dir, ref_text))
            candidates.append(_norm_rel(ref_text))
            if self.doc_dir:
                candidates.append(_join_rel(self.doc_dir, ref_text))
        seen = set()
        for candidate in candidates:
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            actual = self.pkg.find(candidate)
            if actual:
                return actual
        return None

    def _resource_file(self, res: Dict[str, Any], filename: Any) -> Optional[str]:
        """按资源 XML 的 BaseLoc、资源目录、文档目录依次查找资源文件。"""
        ref_text = str(filename or "").replace("\\", "/").strip()
        if not ref_text:
            return None
        bases: List[str] = []
        if not ref_text.startswith("/"):
            bases.append(str(res.get("dir") or ""))
            bases.append(posixpath.dirname(str(res.get("path") or "")))
            if self.doc_dir:
                bases.append(self.doc_dir)
            bases.append("")
        candidates: List[str] = []
        if ref_text.startswith("/"):
            candidates.append(_norm_rel(ref_text))
        else:
            for base in bases:
                candidates.append(_join_rel(base, ref_text))
        seen = set()
        for candidate in candidates:
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            actual = self.pkg.find(candidate)
            if actual:
                return actual
        return None

    # -- 初始化 -------------------------------------------------------------
    def _init(self) -> None:
        ofd_actual = self.pkg.find("OFD.xml")
        if not ofd_actual:
            raise OfdError("不是有效的 OFD 文件：缺少 OFD.xml")
        ofd_root = self._read_xml_actual(ofd_actual, "OFD.xml")
        if _local(ofd_root.tag) != "OFD":
            raise OfdError("不是有效的 OFD 文件：OFD.xml 根节点不正确")

        doc_ref = ""
        for body in ofd_root.iter():
            if _local(body.tag) != "DocBody":
                continue
            for child in body:
                if _local(child.tag) == "DocRoot":
                    doc_ref = (child.text or "").strip() or _attr(child, "DocRoot")
                    if doc_ref:
                        break
            if doc_ref:
                break
        if not doc_ref:
            raise OfdError("OFD 文件无效：缺少 DocRoot")

        doc_actual = self._resolve_rel("", doc_ref) or self.pkg.find("Doc_0/Document.xml")
        if not doc_actual:
            raise OfdError("OFD 文件无效：缺少 Document.xml")
        self.doc_dir = posixpath.dirname(doc_actual)
        doc_root = self._read_xml_actual(doc_actual, "Document.xml")
        if _local(doc_root.tag) != "Document":
            raise OfdError("OFD 文件无效：Document.xml 根节点不正确")

        common = _first_child(doc_root, "CommonData")
        if common is None:
            common = doc_root

        # 页面尺寸兜底：CommonData/PageArea/PhysicalBox。
        page_area = _find_desc(common, "PageArea")
        area_box = _parse_box(_child_text(page_area, "PhysicalBox", ("PhysicalBox",))) if page_area is not None else None
        if area_box and area_box[2] > 0 and area_box[3] > 0:
            self.page_area = (area_box[2], area_box[3])

        # 公共资源 / 文档资源。
        resource_refs: List[str] = []
        for node in common.iter():
            if _local(node.tag) not in ("PublicRes", "DocumentRes"):
                continue
            ref = (node.text or "").strip() or _attr(node, "BaseLoc")
            if ref:
                resource_refs.append(ref)

        # 模板页映射。
        for node in common.iter():
            if _local(node.tag) != "TemplatePage":
                continue
            template_id = _attr(node, "ID")
            if not template_id:
                continue
            base_loc = _child_text(node, "BaseLoc", ("BaseLoc",))
            actual = self._resolve_rel(self.doc_dir, base_loc) if base_loc else None
            self.templates[template_id] = {"actual": actual, "root": None, "id": template_id}

        # 页面清单。
        pages_node = _first_child(doc_root, "Pages")
        if pages_node is None:
            pages_node = _find_desc(doc_root, "Pages")
        page_nodes: List[Any] = []
        if pages_node is not None:
            for child in pages_node:
                if _local(child.tag) == "Page":
                    page_nodes.append(child)
        if not page_nodes:
            # 极少数文档把 Page 放在 CommonData；避免误把模板页当成正文页。
            for node in common.iter():
                if _local(node.tag) == "Page":
                    page_nodes.append(node)
        if not page_nodes:
            raise OfdError("OFD 文件无效或缺少页面")
        for node in page_nodes:
            base_loc = _child_text(node, "BaseLoc", ("BaseLoc",))
            actual = self._resolve_rel(self.doc_dir, base_loc) if base_loc else None
            page_id = _attr(node, "ID")
            self.pages.append({"actual": actual, "id": page_id})
        if not self.pages:
            raise OfdError("OFD 文件无效或缺少页面")

        # 资源解析失败（非安全类）只影响对应对象，不让整份文档失败。
        seen_refs = set()
        for ref in resource_refs:
            actual = self._resolve_rel(self.doc_dir, ref)
            if not actual or actual in seen_refs:
                continue
            seen_refs.add(actual)
            try:
                root = self._read_xml_actual(actual, "资源文件")
            except _FatalOfdError:
                raise
            except OfdError:
                continue
            self._parse_resource_root(root, actual)

    def _parse_resource_root(self, root: Any, actual: str) -> None:
        base_dir = posixpath.dirname(actual)
        base_loc = _attr(root, "BaseLoc").replace("\\", "/").strip()
        if base_loc:
            if base_loc.startswith("/"):
                res_dir = _norm_rel(base_loc)
            else:
                res_dir = _join_rel(base_dir, base_loc)
        else:
            res_dir = base_dir
        res = {"path": actual, "dir": res_dir}

        for node in root.iter():
            tag = _local(node.tag)
            if tag == "Font":
                font_id = _attr(node, "ID")
                if not font_id:
                    continue
                font_file = _child_text(node, "FontFile", ("FontFile", "FileName"))
                if not font_file:
                    font_file = _attr(node, "FontFile")
                self.fonts[font_id] = {
                    "id": font_id,
                    "name": _attr(node, "FontName") or _attr(node, "FamilyName"),
                    "file": font_file,
                    "res": res,
                }
            elif tag == "MultiMedia":
                media_id = _attr(node, "ID")
                if not media_id:
                    continue
                media_file = _child_text(node, "MediaFile", ("MediaFile", "FileName", "src"))
                if not media_file:
                    media_file = _attr(node, "MediaFile")
                self.images[media_id] = {
                    "id": media_id,
                    "type": _attr(node, "Type"),
                    "format": _attr(node, "Format"),
                    "file": media_file,
                    "res": res,
                }
            elif tag == "ColorSpace":
                cs_id = _attr(node, "ID")
                cs_type = _attr(node, "Type").strip().upper()
                if cs_id and cs_type:
                    self.colors[cs_id] = cs_type
            elif tag == "DrawParam":
                dp_id = _attr(node, "ID")
                if not dp_id:
                    continue
                dp: Dict[str, Any] = {}
                for key in ("LineWidth", "Join", "Cap", "MiterLimit", "DashPattern",
                            "Relative", "Fill", "Stroke", "FillOpacity", "StrokeOpacity"):
                    if key in node.attrib:
                        dp[key] = node.attrib.get(key)
                for child in node:
                    child_tag = _local(child.tag)
                    if child_tag in ("FillColor", "StrokeColor"):
                        dp[child_tag] = {
                            "value": child.attrib.get("Value", ""),
                            "cs": child.attrib.get("ColorSpace", ""),
                        }
                if "FillColor" in node.attrib and "FillColor" not in dp:
                    dp["FillColor"] = {"value": node.attrib.get("FillColor", ""),
                                       "cs": node.attrib.get("ColorSpace", "")}
                if "StrokeColor" in node.attrib and "StrokeColor" not in dp:
                    dp["StrokeColor"] = {"value": node.attrib.get("StrokeColor", ""),
                                         "cs": node.attrib.get("ColorSpace", "")}
                self.drawparams[dp_id] = dp

    # -- 资源查询 -----------------------------------------------------------
    def _get_font_data(self, font_id: Any) -> Optional[bytes]:
        info = self.fonts.get(str(font_id or "").strip())
        if not info or not info.get("file"):
            return None
        actual = self._resource_file(info["res"], info["file"])
        if not actual:
            return None
        try:
            return self.pkg.read(actual, MAX_FONT_BYTES, required=False)
        except _FatalOfdError:
            raise
        except OfdError:
            return None

    def get_embedded_font(self, font_id: Any) -> Optional[Any]:
        """返回可用的 fitz.Font；不可用/缺字覆盖检查由渲染层完成。"""
        key = str(font_id or "").strip()
        if key in self._embedded_fonts:
            return self._embedded_fonts[key]
        font_obj = None
        try:
            data = self._get_font_data(key)
            if data:
                candidate = fitz.Font(fontbuffer=data)
                # 构造成功但完全不支持中文时仍保留，渲染层会检查具体字符。
                font_obj = candidate
        except Exception:
            font_obj = None
        self._embedded_fonts[key] = font_obj
        return font_obj

    def get_image_data(self, media_id: Any) -> Tuple[Optional[bytes], Optional[Dict[str, Any]]]:
        info = self.images.get(str(media_id or "").strip())
        if not info or not info.get("file"):
            return None, None
        actual = self._resource_file(info["res"], info["file"])
        if not actual:
            return None, info
        try:
            data = self.pkg.read(actual, MAX_IMAGE_BYTES, required=False)
        except _FatalOfdError:
            raise
        except OfdError:
            data = None
        return data, info

    # -- 颜色 / 样式 --------------------------------------------------------
    def parse_color(self, value: Any, cs: Any = None) -> Optional[Tuple[float, float, float]]:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        # 部分生成器直接写 #RRGGBB / #RGB（或 0xRRGGBB）；这不是 OFD
        # 规范里的“多分量颜色”，不能按单分量灰度解释，否则会变成白色。
        hex_match = re.fullmatch(
            r"(?:#|0x)([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", text
        )
        if hex_match:
            digits = hex_match.group(1)
            if len(digits) == 3:
                digits = "".join(ch * 2 for ch in digits)
            if len(digits) == 8:
                digits = digits[:6]
            return (
                int(digits[0:2], 16) / 255.0,
                int(digits[2:4], 16) / 255.0,
                int(digits[4:6], 16) / 255.0,
            )
        tokens = [token for token in re.split(r"[\s,]+", text) if token]
        numbers: List[float] = []
        has_hex = False
        for token in tokens[:8]:
            if token.startswith("#"):
                try:
                    numbers.append(float(int(token[1:], 16)))
                    has_hex = True
                except ValueError:
                    return None
            elif token.lower().startswith("0x"):
                try:
                    numbers.append(float(int(token, 16)))
                    has_hex = True
                except ValueError:
                    return None
            else:
                number = _parse_float(token, None)
                if number is None:
                    return None
                numbers.append(number)
        if not numbers:
            return None
        cs_type = "RGB"
        cs_key = str(cs or "").strip()
        if cs_key:
            cs_type = self.colors.get(cs_key, cs_key).upper()
        if "CMYK" in cs_type:
            if len(numbers) < 4:
                return None
            if has_hex or max(numbers) > 1.0:
                scale = 255.0
            else:
                scale = 1.0
            c, m, y, k = [min(1.0, max(0.0, value / scale)) for value in numbers[:4]]
            r = (1.0 - c) * (1.0 - k)
            g = (1.0 - m) * (1.0 - k)
            b = (1.0 - y) * (1.0 - k)
            return (r, g, b)
        if "GRAY" in cs_type or "GREY" in cs_type or len(numbers) == 1:
            if has_hex or max(numbers) > 1.0:
                scale_g = 255.0
            else:
                scale_g = 1.0
            gray = min(1.0, max(0.0, numbers[0] / scale_g))
            return (gray, gray, gray)
        if len(numbers) < 3:
            # 两分量等异常颜色：按灰度取首分量兜底。
            scale = 255.0 if (has_hex or max(numbers) > 1.0) else 1.0
            gray = min(1.0, max(0.0, numbers[0] / scale))
            return (gray, gray, gray)
        scale = 255.0 if (has_hex or max(numbers) > 1.0) else 1.0
        r, g, b = [min(1.0, max(0.0, value / scale)) for value in numbers[:3]]
        return (r, g, b)

    def _resolve_dp(self, attrs: Dict[str, Any], parent: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        dp: Dict[str, Any] = dict(parent or {})
        ref = attrs.get("DrawParam")
        if ref is not None:
            target = self.drawparams.get(str(ref).strip())
            if target:
                dp.update(target)
        return dp

    def object_dp(self, obj: Any, layer_dp: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        return self._resolve_dp(obj.attrib, layer_dp)

    def color_for(self, obj: Any, dp: Dict[str, Any], which: str) -> Optional[Tuple[float, float, float]]:
        """取对象自身子节点 / 属性 / DrawParam 的颜色；fill 或 stroke。"""
        child_name = "FillColor" if which == "fill" else "StrokeColor"
        value: Any = None
        cs: Any = None
        for child in obj:
            if _local(child.tag) == child_name:
                value = child.attrib.get("Value")
                cs = child.attrib.get("ColorSpace") or obj.attrib.get("ColorSpace")
                break
        if value is None and obj.attrib.get(child_name):
            value = obj.attrib.get(child_name)
            cs = cs or obj.attrib.get("ColorSpace")
        if value is None and dp:
            entry = dp.get(child_name)
            if isinstance(entry, dict):
                value = entry.get("value")
                cs = entry.get("cs") or cs
            elif entry is not None:
                value = entry
        if value is None:
            return None
        return self.parse_color(value, cs)

    # -- 结构 ---------------------------------------------------------------
    def _collect_groups(self, root: Any) -> List[Dict[str, Any]]:
        groups: List[Dict[str, Any]] = []
        layers = [node for node in root.iter() if _local(node.tag) == "Layer"]
        if layers:
            for layer in layers:
                objects: List[Any] = []

                def walk(parent: Any) -> None:
                    for child in parent:
                        tag = _local(child.tag)
                        if tag == "Layer":
                            continue
                        if tag in _OBJECT_TAGS:
                            objects.append(child)
                        else:
                            walk(child)

                walk(layer)
                if objects:
                    dp = self._resolve_dp(layer.attrib, None)
                    groups.append({"dp": dp, "objects": objects})
        else:
            objects = [node for node in root.iter() if _local(node.tag) in _OBJECT_TAGS]
            if objects:
                groups.append({"dp": {}, "objects": objects})
        return groups

    # -- 文本布局 -----------------------------------------------------------
    def _text_runs(self, obj: Any) -> List[Dict[str, Any]]:
        """把一个 TextObject 拆成若干 TextCode run，并逐字符计算局部坐标。"""
        boundary = _parse_box(_attr(obj, "Boundary") or None)
        if boundary is None:
            boundary = (0.0, 0.0, 0.0, 0.0)
        ctm = _parse_ctm(_attr(obj, "CTM") or None)
        base_size = _parse_float(_attr(obj, "Size"), 3.175) or 3.175
        if base_size <= 0:
            base_size = 3.175
        base_font = _attr(obj, "Font")
        hscale = _parse_float(_attr(obj, "HScale"), 1.0)
        if hscale is None or hscale <= 0.0:
            hscale = 1.0
        hscale = max(0.05, min(10.0, hscale))
        runs: List[Dict[str, Any]] = []
        prev_x = 0.0
        prev_y = 0.0
        for code in obj:
            if _local(code.tag) != "TextCode":
                continue
            text = code.text if code.text is not None else ""
            text = str(text).replace("\r\n", "\n").replace("\r", "\n")
            if not text:
                continue
            if len(text) > MAX_TEXT_CHARS:
                text = text[:MAX_TEXT_CHARS]
            if code.attrib.get("X") is not None:
                number = _parse_float(code.attrib.get("X"), prev_x)
                prev_x = number if number is not None else prev_x
            if code.attrib.get("Y") is not None:
                number = _parse_float(code.attrib.get("Y"), prev_y)
                prev_y = number if number is not None else prev_y
            x = prev_x
            y = prev_y
            deltax = parse_delta(code.attrib.get("DeltaX"))
            deltay = parse_delta(code.attrib.get("DeltaY"))
            size = _parse_float(code.attrib.get("Size"), base_size) or base_size
            if size <= 0:
                size = base_size
            font_id = code.attrib.get("Font") or base_font
            glyphs: List[Tuple[str, float, float]] = []
            cur_x = x
            cur_y = y
            for index, ch in enumerate(text):
                if index > 0:
                    if deltax:
                        cur_x += _delta_at(deltax, index)
                    else:
                        cur_x += _natural_advance(text[index - 1], size) * hscale
                    if deltay:
                        cur_y += _delta_at(deltay, index)
                glyphs.append((ch, cur_x, cur_y))
            runs.append({
                "text": text,
                "x": x,
                "y": y,
                "glyphs": glyphs,
                "size": size,
                "font": font_id,
                "obj": obj,
                "boundary": boundary,
                "ctm": ctm,
                "hscale": hscale,
            })
        return runs

    def _text_dev_pos(self, boundary: Tuple[float, float, float, float], ctm: Any,
                      lx: float, ly: float, fallback: bool = True) -> Optional[Tuple[float, float]]:
        """文本局部坐标 -> 页面 mm 坐标。fallback=True 时退化矩阵退化为原点偏移。"""
        bx, by, _bw, _bh = boundary
        mapped = _transform(ctm, lx, ly)
        if mapped is None:
            if not fallback:
                return None
            return (bx + lx, by + ly)
        return (bx + mapped[0], by + mapped[1])

    def _layout_text(self, layout: Dict[str, Any]) -> str:
        rows: List[Dict[str, Any]] = []
        for group in layout.get("groups", []):
            for obj in group.get("objects", []):
                if _local(obj.tag) != "TextObject":
                    continue
                try:
                    runs = self._text_runs(obj)
                except Exception:
                    continue
                for run in runs:
                    if not run["text"].strip():
                        continue
                    glyph = run["glyphs"][0] if run["glyphs"] else (run["text"][0], run["x"], run["y"])
                    try:
                        pos = self._text_dev_pos(run["boundary"], run["ctm"], glyph[1], glyph[2], fallback=True)
                    except Exception:
                        pos = None
                    if pos is None:
                        continue
                    text = run["text"].replace("\n", " ").strip()
                    if not text:
                        continue
                    rows.append({"x": pos[0], "y": pos[1], "text": text})
        rows.sort(key=lambda item: (item["y"], item["x"]))
        tolerance = 1.5
        lines: List[Dict[str, Any]] = []
        for item in rows:
            if lines and abs(item["y"] - lines[-1]["y"]) <= tolerance:
                lines[-1]["items"].append(item)
            else:
                lines.append({"y": item["y"], "items": [item]})
        result: List[str] = []
        for line in lines:
            pieces = [entry["text"] for entry in sorted(line["items"], key=lambda item: item["x"])]
            joined = " ".join(piece for piece in pieces if piece).strip()
            if joined:
                result.append(re.sub(r"[ \t]+", " ", joined))
        return "\n".join(result)

    # -- 页面布局 -----------------------------------------------------------
    def _load_template_root(self, template: Dict[str, Any]) -> Any:
        if template.get("root") is not None:
            return template["root"]
        actual = template.get("actual")
        if not actual:
            return None
        try:
            root = self._read_xml_actual(actual, "模板页")
        except _FatalOfdError:
            raise
        except OfdError:
            root = None
        template["root"] = root
        return root

    def page_layout(self, index: int) -> Dict[str, Any]:
        page = self.pages[index]
        width: Optional[float] = None
        height: Optional[float] = None
        groups: List[Dict[str, Any]] = []
        tpl_refs: List[Any] = []
        page_root = None
        actual = page.get("actual")
        if actual:
            try:
                page_root = self._read_xml_actual(actual, "页面")
            except _FatalOfdError:
                raise
            except OfdError:
                page_root = None
        if page_root is not None:
            area = _area_box(page_root)
            if area:
                width, height = area
            for node in page_root.iter():
                if _local(node.tag) == "Template" and _attr(node, "TemplateID"):
                    tpl_refs.append(node)
            groups.extend(self._collect_groups(page_root))
        if width is None and self.page_area:
            width, height = self.page_area

        background: List[Dict[str, Any]] = []
        foreground: List[Dict[str, Any]] = []
        for ref in tpl_refs:
            template = self.templates.get(_attr(ref, "TemplateID").strip())
            if not template:
                continue
            troot = self._load_template_root(template)
            if troot is None:
                continue
            if width is None or width <= 0:
                area = _area_box(troot)
                if area:
                    width, height = area
            tgroups = self._collect_groups(troot)
            if _attr(ref, "ZOrder").strip().lower() == "foreground":
                foreground.extend(tgroups)
            else:
                background.extend(tgroups)
        groups = background + groups + foreground
        if not width or width <= 0 or height is None or height <= 0:
            width, height = self.page_area or (210.0, 297.0)
        return {"width": float(width), "height": float(height), "groups": groups}

    @property
    def page_count(self) -> int:
        return len(self.pages)


# ---- 图片归一化 ------------------------------------------------------------
def _normalize_ofd_image(data: bytes) -> Optional[bytes]:
    """把 OFD 内嵌图片安全转为可嵌入 PDF 的 PNG/JPEG；失败返回 None。"""
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            try:
                frames = int(getattr(image, "n_frames", 1) or 1)
                if frames > 1:
                    image.seek(0)
            except Exception:
                pass
            width, height = image.size
            if width <= 0 or height <= 0:
                return None
            if width * height > MAX_IMAGE_PIXELS:
                return None
            try:
                image.load()
            except Exception:
                return None
            try:
                image = ImageOps.exif_transpose(image)
            except Exception:
                pass
            has_alpha = image.mode in ("RGBA", "LA", "PA") or (
                image.mode == "P" and "transparency" in image.info
            )
            longest = max(image.size)
            if longest > IMAGE_MAX_SIDE:
                ratio = float(IMAGE_MAX_SIDE) / float(longest)
                new_size = (max(1, int(round(image.size[0] * ratio))),
                            max(1, int(round(image.size[1] * ratio))))
                image = image.resize(new_size, Image.LANCZOS)
            buffer = io.BytesIO()
            if has_alpha:
                if image.mode != "RGBA":
                    image = image.convert("RGBA")
                image.save(buffer, "PNG", optimize=True)
            else:
                if image.mode not in ("RGB", "L"):
                    image = image.convert("RGB")
                image.save(buffer, "JPEG", quality=90, optimize=True)
            return buffer.getvalue()
    except Exception:
        return None


# ---- 打印页渲染 ------------------------------------------------------------
def _system_font_candidates() -> List[str]:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    fonts_dir = os.path.join(windir, "Fonts")
    candidates = [
        os.path.join(fonts_dir, "msyh.ttc"),
        os.path.join(fonts_dir, "msyhbd.ttc"),
        os.path.join(fonts_dir, "simsun.ttc"),
        os.path.join(fonts_dir, "simhei.ttf"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    ]
    return [path for path in candidates if path and os.path.isfile(path)]


def _line_join(value: Any) -> int:
    text = str(value or "").strip().lower()
    if text == "round":
        return 1
    if text == "bevel":
        return 2
    return 0


def _line_cap(value: Any) -> int:
    text = str(value or "").strip().lower()
    if text == "round":
        return 1
    if text == "square":
        return 2
    return 0


def _to_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("true", "1", "yes"):
        return True
    if text in ("false", "0", "no"):
        return False
    return None


class _PageRenderer:
    def __init__(self, pdf: Any, page: Any, document: _OfdDocument,
                 layout: Dict[str, Any]) -> None:
        self.pdf = pdf
        self.page = page
        self.doc = document
        self.layout = layout
        self.width = layout["width"]
        self.height = layout["height"]
        self._page_rect = fitz.Rect(0, 0, self.width * MM_TO_PT, self.height * MM_TO_PT)
        self._sys_font_name: Optional[str] = None
        self._embedded_names: Dict[str, Optional[str]] = {}
        self._next_embed = 0
        self._image_count = 0
        self._path_count = 0

    # -- 字体 ---------------------------------------------------------------
    def _get_sys_font(self) -> str:
        if self._sys_font_name is not None:
            return self._sys_font_name
        for path in _system_font_candidates():
            try:
                self.page.insert_font(fontname="FSYS", fontfile=path)
                self._sys_font_name = "FSYS"
                return self._sys_font_name
            except Exception:
                continue
        self._sys_font_name = "china-s"
        return self._sys_font_name

    def _font_for(self, font_id: Any, text: str) -> str:
        """选择支持 text 中所有非空白字符的字体：优先验证过的内嵌字体。"""
        key = str(font_id or "").strip()
        if key and key not in self._embedded_names:
            embedded = self.doc.get_embedded_font(key)
            usable = False
            if embedded is not None:
                try:
                    usable = True
                    for ch in text:
                        if ch.isspace():
                            continue
                        if not embedded.has_glyph(ord(ch)):
                            usable = False
                            break
                except Exception:
                    usable = False
            if usable:
                data = self.doc._get_font_data(key)
                name: Optional[str] = None
                if data:
                    candidate_name = "FE%d" % self._next_embed
                    try:
                        self.page.insert_font(fontname=candidate_name, fontbuffer=data)
                        name = candidate_name
                        self._next_embed += 1
                    except Exception:
                        name = None
                self._embedded_names[key] = name
            else:
                self._embedded_names[key] = None
        embedded_name = self._embedded_names.get(key)
        if embedded_name:
            return embedded_name
        return self._get_sys_font()

    # -- 对象 ---------------------------------------------------------------
    def render(self) -> None:
        for group in self.layout.get("groups", []):
            layer_dp = group.get("dp") or {}
            for obj in group.get("objects", []):
                tag = _local(obj.tag)
                try:
                    if tag == "TextObject":
                        self._render_text(obj, layer_dp)
                    elif tag == "ImageObject":
                        self._render_image(obj, layer_dp)
                    elif tag == "PathObject":
                        self._render_path(obj, layer_dp)
                except _FatalOfdError:
                    raise
                except Exception:
                    # 单个对象损坏不影响整页。
                    continue

    def _render_text(self, obj: Any, layer_dp: Dict[str, Any]) -> None:
        runs = self.doc._text_runs(obj)
        if not runs:
            return
        dp = self.doc.object_dp(obj, layer_dp)
        color = self.doc.color_for(obj, dp, "fill")
        if color is None:
            color = self.doc.color_for(obj, dp, "stroke")
        if color is None:
            color = (0.0, 0.0, 0.0)
        for run in runs:
            text = run["text"]
            if not text.strip():
                continue
            ctm = run["ctm"]
            boundary = run["boundary"]
            bx, by, _bw, _bh = boundary
            sx, sy = _ctm_scale(ctm)
            # 退化矩阵（缩放为零）不崩，也不丢字：与文字提取的 fallback
            # 保持一致，按 Boundary 原点 + 局部坐标水平绘制。
            degenerate = ctm is not None and (sx <= 1e-9 or sy <= 1e-9)
            font_name = self._font_for(run["font"], text)
            size_pt = run["size"] * (1.0 if degenerate else sy) * MM_TO_PT
            if size_pt <= 0.01 or size_pt > 2000:
                continue
            angle = 0.0
            if ctm is not None and not degenerate:
                angle = math.atan2(ctm[1], ctm[0])
            rotated = abs(angle) > 1e-4
            hscale = float(run.get("hscale") or 1.0)
            squeezed = abs(hscale - 1.0) > 1e-3
            matrix = None
            if rotated or squeezed:
                cos_a = math.cos(angle) if rotated else 1.0
                sin_a = math.sin(angle) if rotated else 0.0
                # 水平缩放发生在文字自身的坐标系内，再叠加旋转。
                matrix = fitz.Matrix(cos_a * hscale, sin_a * hscale,
                                     -sin_a, cos_a, 0, 0)
            for ch, gx, gy in run["glyphs"]:
                if ch in ("\n", "\r", "\t"):
                    continue
                mapped = ((gx, gy) if degenerate
                          else _transform(ctm, gx, gy))
                if mapped is None:
                    continue
                px = (bx + mapped[0]) * MM_TO_PT
                py = (by + mapped[1]) * MM_TO_PT
                if px < -200000 or py < -200000 or px > 200000 or py > 200000:
                    continue
                try:
                    kwargs: Dict[str, Any] = {
                        "fontsize": size_pt,
                        "fontname": font_name,
                        "color": color,
                    }
                    if (rotated or squeezed) and matrix is not None:
                        kwargs["morph"] = (fitz.Point(px, py), matrix)
                    self.page.insert_text((px, py), ch, **kwargs)
                except Exception:
                    try:
                        self.page.insert_text((px, py), ch, fontsize=size_pt,
                                              fontname=self._get_sys_font(), color=color)
                    except Exception:
                        continue

    def _render_image(self, obj: Any, layer_dp: Dict[str, Any]) -> None:
        if self._image_count >= MAX_IMAGES_PER_PAGE:
            return
        media_id = _attr(obj, "ResourceID") or _attr(obj, "ImageID")
        if not media_id:
            return
        data, info = self.doc.get_image_data(media_id)
        if not data:
            return
        boundary = _parse_box(_attr(obj, "Boundary") or None)
        if boundary is None:
            return
        bx, by, bw, bh = boundary
        ctm = _parse_ctm(_attr(obj, "CTM") or None)
        if ctm is not None:
            sx, sy = _ctm_scale(ctm)
            if sx <= 1e-9 or sy <= 1e-9:
                return
            corners = []
            for lx, ly in ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)):
                point = _transform(ctm, lx, ly)
                if point is None:
                    return
                corners.append((bx + point[0], by + point[1]))
            xs = [point[0] for point in corners]
            ys = [point[1] for point in corners]
            x0, x1 = min(xs), max(xs)
            y0, y1 = min(ys), max(ys)
        else:
            x0, x1 = bx, bx + bw
            y0, y1 = by, by + bh
        if x1 - x0 <= 0.01 or y1 - y0 <= 0.01:
            return
        rect = fitz.Rect(x0 * MM_TO_PT, y0 * MM_TO_PT, x1 * MM_TO_PT, y1 * MM_TO_PT)
        normalized = _normalize_ofd_image(data)
        if normalized is None:
            return
        try:
            self.page.insert_image(rect, stream=normalized, keep_proportion=False, overlay=True)
            self._image_count += 1
        except Exception:
            return

    def _render_path(self, obj: Any, layer_dp: Dict[str, Any]) -> None:
        if self._path_count >= MAX_PATHS_PER_PAGE:
            return
        boundary = _parse_box(_attr(obj, "Boundary") or None)
        ctm = _parse_ctm(_attr(obj, "CTM") or None)
        if boundary is None:
            boundary = (0.0, 0.0, 0.0, 0.0)
        bx, by, _bw, _bh = boundary
        dp = self.doc.object_dp(obj, layer_dp)
        fill_color = self.doc.color_for(obj, dp, "fill")
        stroke_color = self.doc.color_for(obj, dp, "stroke")
        fill_flag = _to_bool(obj.attrib.get("Fill"))
        stroke_flag = _to_bool(obj.attrib.get("Stroke"))
        if fill_flag is None and layer_dp:
            fill_flag = _to_bool(layer_dp.get("Fill"))
        if stroke_flag is None and layer_dp:
            stroke_flag = _to_bool(layer_dp.get("Stroke"))
        line_width = _parse_float(obj.attrib.get("LineWidth"), None)
        if line_width is None:
            line_width = _parse_float(dp.get("LineWidth"), None)
        if fill_flag is None and stroke_flag is None:
            if fill_color is not None and stroke_color is not None:
                fill_flag, stroke_flag = True, True
            elif fill_color is not None:
                fill_flag, stroke_flag = True, False
            elif stroke_color is not None:
                fill_flag, stroke_flag = False, True
            elif line_width is not None:
                fill_flag, stroke_flag = False, True
            else:
                fill_flag, stroke_flag = True, False
        fill_flag = bool(fill_flag)
        stroke_flag = bool(stroke_flag)
        if fill_flag and fill_color is None:
            fill_color = (0.0, 0.0, 0.0)
        if stroke_flag and stroke_color is None:
            # 只声明了描边颜色或线宽时用描边色 / 黑色兜底。
            stroke_color = stroke_color or fill_color or (0.0, 0.0, 0.0)
        if not fill_flag and not stroke_flag:
            return
        if fill_color is None and not stroke_flag:
            return
        if stroke_color is None and not fill_flag:
            return
        if fill_color is not None:
            fill_color = tuple(min(1.0, max(0.0, value)) for value in fill_color)
        if stroke_color is not None:
            stroke_color = tuple(min(1.0, max(0.0, value)) for value in stroke_color)

        sx, sy = _ctm_scale(ctm)
        if ctm is not None and (sx <= 1e-9 or sy <= 1e-9):
            return
        scale = math.sqrt(abs(sx * sy)) if ctm is not None else 1.0
        if not math.isfinite(scale) or scale <= 0:
            scale = 1.0
        if line_width is None:
            line_width = 0.25
        if line_width <= 0:
            line_width = 0.1
        width_pt = line_width * MM_TO_PT * min(scale, 50.0)
        join = _line_join(obj.attrib.get("Join") or dp.get("Join"))
        cap = _line_cap(obj.attrib.get("Cap") or dp.get("Cap"))

        data = _child_text(obj, "AbbreviatedData")
        if not data:
            return
        tokens = data.replace(",", " ").split()
        if not tokens or len(tokens) > MAX_PATH_TOKENS:
            return

        # 子路径以页面坐标表示：每项为 {"start": (x,y), "ops": [("L", p0, p1), ...], "closed": bool}
        subpaths: List[Dict[str, Any]] = []
        current_sub: Optional[Dict[str, Any]] = None
        current_point: Optional[Tuple[float, float]] = None
        sub_start: Optional[Tuple[float, float]] = None

        def map_point(lx: float, ly: float) -> Optional[Tuple[float, float]]:
            mapped = _transform(ctm, lx, ly)
            if mapped is None:
                return None
            return ((bx + mapped[0]) * MM_TO_PT, (by + mapped[1]) * MM_TO_PT)

        def finish_sub(closed: bool = False) -> None:
            nonlocal current_sub, current_point, sub_start
            if current_sub is not None and current_sub["ops"]:
                current_sub["closed"] = closed
                subpaths.append(current_sub)
            current_sub = None
            current_point = None
            sub_start = None

        index = 0
        total = len(tokens)
        while index < total:
            op = tokens[index].upper()
            if op in ("M", "S"):
                count = 2
            elif op == "L":
                count = 2
            elif op == "Q":
                count = 4
            elif op == "B":
                count = 6
            elif op == "C":
                count = 0
            elif op == "A":
                count = 7
            else:
                index += 1
                continue
            if index + 1 + count > total:
                break
            try:
                values = [float(token) for token in tokens[index + 1:index + 1 + count]]
            except (TypeError, ValueError):
                index += 1
                continue
            index += 1 + count
            if op in ("M", "S"):
                finish_sub(False)
                point = map_point(values[0], values[1])
                if point is None:
                    continue
                current_sub = {"start": point, "ops": [], "closed": False}
                current_point = point
                sub_start = point
            elif op == "L":
                if current_sub is None or current_point is None:
                    point = map_point(values[0], values[1])
                    if point is None:
                        continue
                    current_sub = {"start": point, "ops": [], "closed": False}
                    current_point = point
                    sub_start = point
                    continue
                target = map_point(values[0], values[1])
                if target is None or target == current_point:
                    continue
                current_sub["ops"].append(("L", current_point, target))
                current_point = target
            elif op == "Q":
                if current_sub is None or current_point is None:
                    continue
                control = map_point(values[0], values[1])
                target = map_point(values[2], values[3])
                if control is None or target is None:
                    continue
                p0 = current_point
                c1 = (p0[0] + 2.0 / 3.0 * (control[0] - p0[0]),
                      p0[1] + 2.0 / 3.0 * (control[1] - p0[1]))
                c2 = (target[0] + 2.0 / 3.0 * (control[0] - target[0]),
                      target[1] + 2.0 / 3.0 * (control[1] - target[1]))
                current_sub["ops"].append(("C", p0, c1, c2, target))
                current_point = target
            elif op == "B":
                if current_sub is None or current_point is None:
                    continue
                c1 = map_point(values[0], values[1])
                c2 = map_point(values[2], values[3])
                target = map_point(values[4], values[5])
                if c1 is None or c2 is None or target is None:
                    continue
                current_sub["ops"].append(("C", current_point, c1, c2, target))
                current_point = target
            elif op == "C":
                if current_sub is not None and current_point is not None and sub_start is not None:
                    if current_point != sub_start:
                        current_sub["ops"].append(("L", current_point, sub_start))
                    finish_sub(True)
            elif op == "A":
                # 样本中未出现圆弧；遇到时安全跳过，避免死循环。
                continue
        finish_sub(False)
        if not subpaths:
            return
        for sub in subpaths:
            if self._path_count >= MAX_PATHS_PER_PAGE:
                break
            try:
                shape = self.page.new_shape()
                for operation in sub["ops"]:
                    if operation[0] == "L":
                        shape.draw_line(operation[1], operation[2])
                    elif operation[0] == "C":
                        shape.draw_bezier(operation[1], operation[2], operation[3], operation[4])
                shape.finish(
                    color=stroke_color if stroke_flag else None,
                    fill=fill_color if fill_flag else None,
                    width=width_pt if stroke_flag else 0,
                    closePath=bool(sub.get("closed") or fill_flag),
                    lineJoin=join,
                    lineCap=cap,
                )
                shape.commit()
                self._path_count += 1
            except Exception:
                continue


# ---- 公共 API --------------------------------------------------------------
def _blank_layout(document: _OfdDocument, width: Optional[float] = None,
                   height: Optional[float] = None) -> Dict[str, Any]:
    if width is None or height is None:
        if document.page_area:
            width, height = document.page_area
        else:
            width, height = (210.0, 297.0)
    return {"width": float(width), "height": float(height), "groups": []}


def ofd_text_pages(path: str) -> List[str]:
    """按页提取 OFD 文本（模板 + 页面），返回长度与渲染页数一致的字符串列表。"""
    document = _OfdDocument(path)
    try:
        result: List[str] = []
        for index in range(document.page_count):
            try:
                layout = document.page_layout(index)
            except _FatalOfdError:
                raise
            except OfdError:
                layout = _blank_layout(document)
            except Exception:
                layout = _blank_layout(document)
            try:
                result.append(document._layout_text(layout))
            except Exception:
                result.append("")
        return result
    finally:
        document.close()


def ofd_to_pdf_bytes(path: str) -> bytes:
    """把 OFD 转为可打印 PDF 字节；每页对应原 OFD 一页。"""
    document = _OfdDocument(path)
    pdf = fitz.open()
    try:
        for index in range(document.page_count):
            try:
                layout = document.page_layout(index)
            except _FatalOfdError:
                raise
            except OfdError:
                layout = _blank_layout(document)
            except Exception:
                layout = _blank_layout(document)
            width = max(1.0, float(layout.get("width") or 210.0))
            height = max(1.0, float(layout.get("height") or 297.0))
            page = pdf.new_page(width=width * MM_TO_PT, height=height * MM_TO_PT)
            try:
                _PageRenderer(pdf, page, document, layout).render()
            except _FatalOfdError:
                raise
            except Exception:
                # 页面级渲染意外失败时保留空白页，保证页数与文本索引一致。
                continue
        if pdf.page_count <= 0:
            raise OfdError("OFD 文件无效或缺少页面")
        try:
            pdf.subset_fonts()
        except Exception:
            pass
        try:
            output = pdf.tobytes(garbage=4, deflate=True, clean=True)
        except Exception:
            output = pdf.tobytes(garbage=3, deflate=True)
        return output
    finally:
        try:
            pdf.close()
        except Exception:
            pass
        document.close()
