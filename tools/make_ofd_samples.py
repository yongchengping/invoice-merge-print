# -*- coding: utf-8 -*-
"""生成纯虚构的 OFD 示例，供界面演示与自动化测试使用。

所有文字、号码、单位名称和印章图案均为本程序合成，不代表任何真实票据。
本模块只依赖标准库和 Pillow；OFD 输出为可被 invoice_ofd 读取的 ZIP 容器。

直接运行会在 ``示例发票（虚构）/`` 写入一张单页 OFD 示例发票：

    python tools/make_ofd_samples.py

测试可导入 ``build_ofd``、``invoice_page`` 等函数在临时目录生成不同版式。
"""
import io
import os
import re
import sys
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

from PIL import Image, ImageDraw, ImageFont


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "示例发票（虚构）")
EXAMPLE_NAME = "07_OFD示例_云启科技_636.00.ofd"

NS = "http://www.ofdspec.org/2016"
PAGE_WIDTH = 210.0
PAGE_HEIGHT = 140.0

INK = "#1F2937"
MUTED = "#64748B"
RED = "#B42318"
RULE = "#CBD5E1"
SOFT = "#F1F5F9"
WATERMARK = "#E5EBF2"


def _num(value: float) -> str:
    text = "%.4f" % float(value)
    return text.rstrip("0").rstrip(".") or "0"


def _box(values: Sequence[float]) -> str:
    return " ".join(_num(v) for v in values)


# ---------------------------------------------------------------------------
# OFD 内容对象
# ---------------------------------------------------------------------------

def text_object(text: str, x: float, y: float, size: float = 3.2,
                color: str = INK, *, hscale: Optional[float] = None,
                delta: Optional[str] = None,
                ctm: Optional[Sequence[float]] = None) -> str:
    """生成一个文本对象；x/y 为页面毫米坐标中的基线起点。"""
    ctm_text = ""
    if ctm is not None:
        ctm_text = " CTM=%s" % quoteattr(_box(ctm))
    hscale_text = ""
    if hscale is not None:
        hscale_text = " HScale=%s" % quoteattr(_num(hscale))
    code_attr = ""
    if delta:
        code_attr = " DeltaX=%s" % quoteattr(delta)
    return (
        '<TextObject Boundary=%(boundary)s Size=%(size)s Font="1" '
        'Fill="true"%(ctm)s%(hscale)s><FillColor Value=%(color)s/>'
        '<TextCode X="0" Y="0"%(delta)s>%(text)s</TextCode></TextObject>'
    ) % {
        "boundary": quoteattr(_box((x, y, 0, 0))),
        "size": quoteattr(_num(size)),
        "ctm": ctm_text,
        "hscale": hscale_text,
        "color": quoteattr(color),
        "delta": code_attr,
        "text": escape(text),
    }


def path_object(commands: str, *, fill: Optional[str] = None,
                stroke: Optional[str] = None,
                line_width: Optional[float] = None,
                ctm: Optional[Sequence[float]] = None) -> str:
    """用 AbbreviatedData 生成路径；闭合子路径使用 OFD 的 C 指令。"""
    attrs = ['Boundary="0 0 0 0"', 'Fill="%s"' % ("true" if fill else "false"),
             'Stroke="%s"' % ("true" if stroke else "false")]
    if ctm is not None:
        attrs.append("CTM=%s" % quoteattr(_box(ctm)))
    if line_width is not None:
        attrs.append("LineWidth=%s" % quoteattr(_num(line_width)))
    colors = ""
    if fill:
        colors += "<FillColor Value=%s/>" % quoteattr(fill)
    if stroke:
        colors += "<StrokeColor Value=%s/>" % quoteattr(stroke)
    return "<PathObject %s>%s<AbbreviatedData>%s</AbbreviatedData></PathObject>" % (
        " ".join(attrs), colors, escape(commands),
    )


def rect_object(x: float, y: float, width: float, height: float, *,
                fill: Optional[str] = None, stroke: Optional[str] = None,
                line_width: float = 0.3) -> str:
    commands = "M %s %s L %s %s L %s %s L %s %s C" % (
        _num(x), _num(y), _num(x + width), _num(y),
        _num(x + width), _num(y + height), _num(x), _num(y + height),
    )
    return path_object(commands, fill=fill, stroke=stroke, line_width=line_width)


def line_object(x1: float, y1: float, x2: float, y2: float, *,
                color: str = RULE, width: float = 0.25) -> str:
    return path_object(
        "M %s %s L %s %s" % (_num(x1), _num(y1), _num(x2), _num(y2)),
        stroke=color, line_width=width,
    )


def image_object(resource_id: str, x: float, y: float, width: float,
                 height: float, *, use_ctm: bool = True) -> str:
    """生成图片对象；默认用 CTM 缩放，这是真实 OFD 中常见的写法。"""
    if use_ctm:
        return (
            "<ImageObject Boundary=\"0 0 0 0\" ResourceID=%(rid)s "
            "CTM=%(ctm)s/>"
        ) % {
            "rid": quoteattr(resource_id),
            "ctm": quoteattr(_box((width, 0, 0, height, x, y))),
        }
    return (
        "<ImageObject Boundary=%(boundary)s ResourceID=%(rid)s/>"
    ) % {
        "boundary": quoteattr(_box((x, y, width, height))),
        "rid": quoteattr(resource_id),
    }


def _assign_ids(objects: Iterable[str], prefix: str) -> List[str]:
    result = []
    for index, item in enumerate(objects, 1):
        result.append(re.sub(
            r"^<(TextObject|ImageObject|PathObject)",
            lambda m: '<%s ID="%s%d"' % (m.group(1), prefix, index),
            item, count=1,
        ))
    return result


# ---------------------------------------------------------------------------
# OFD 容器
# ---------------------------------------------------------------------------

def _xml_bytes(root_xml: str) -> bytes:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + root_xml + "\n").encode("utf-8")


def _content_xml(root: str, attrs: str, objects: Sequence[str]) -> bytes:
    body = "\n".join(objects)
    return _xml_bytes(
        '<%s xmlns="%s" %s><Content><Layer ID="Layer_%s">\n%s\n</Layer></Content></%s>'
        % (root, NS, attrs, attrs.split('"')[1], body, root)
    )


def _page_xml(width: float, height: float, objects: Sequence[str],
              template_ids: Sequence[str]) -> bytes:
    refs = "".join(
        '<Template TemplateID=%s ZOrder="Background"/>' % quoteattr(tpl)
        for tpl in template_ids
    )
    return _xml_bytes(
        '<Page xmlns="%s"><Area><PhysicalBox>%s</PhysicalBox></Area>'
        '<Content><Layer ID="Layer_Page">\n%s\n</Layer>%s</Content></Page>'
        % (NS, _box((0, 0, width, height)), "\n".join(objects), refs)
    )


def _template_xml(template_id: str, width: float, height: float,
                  objects: Sequence[str]) -> bytes:
    return _xml_bytes(
        '<Template xmlns="%s" ID=%s><Area><PhysicalBox>%s</PhysicalBox></Area>'
        '<Content><Layer ID="Layer_Template">\n%s\n</Layer></Content></Template>'
        % (NS, quoteattr(template_id), _box((0, 0, width, height)), "\n".join(objects))
    )


def build_ofd(path: str, pages: Sequence[Dict[str, Any]],
              templates: Optional[Dict[str, Dict[str, Any]]] = None,
              images: Optional[Dict[str, bytes]] = None,
              *, page_width: float = PAGE_WIDTH, page_height: float = PAGE_HEIGHT,
              doc_doctype: str = "", upper_names: bool = False,
              extra_files: Optional[Dict[str, bytes]] = None) -> str:
    """写出一个最小但结构完整的 OFD，返回路径。

    pages 每项为 {"objects": [...], "width": ..., "height": ...,
    "templates": ["Tpl_0"]}，也接受直接的对象字符串列表。
    templates 的键是模板 ID，值为 {"objects": [...], "width": ..., "height": ...}。
    images 的键同时作为 ResourceID 与媒体文件名，值为图片字节。
    """
    templates = templates or {}
    images = images or {}
    entries: Dict[str, bytes] = {}
    template_ids = list(templates.keys())
    page_ids = []
    for p_index, page in enumerate(pages):
        if isinstance(page, dict):
            objects = list(page.get("objects", []))
            width = float(page.get("width", page_width))
            height = float(page.get("height", page_height))
            # 未显式列出模板时，默认应用全部模板（通常只有一个背景模板）。
            used_templates = list(page.get("templates", template_ids))
        else:
            objects = list(page)
            width = float(page_width)
            height = float(page_height)
            used_templates = []
        page_id = "Page_%d" % p_index
        page_ids.append(page_id)
        entries["Doc_0/Pages/%s/Content.xml" % page_id] = _page_xml(
            width, height, _assign_ids(objects, "P%d_" % p_index), used_templates,
        )
    for t_index, (tpl_id, tpl) in enumerate(templates.items()):
        objects = list(tpl.get("objects", []))
        width = float(tpl.get("width", page_width))
        height = float(tpl.get("height", page_height))
        entries["Doc_0/Tpls/Tpl_%d/Content.xml" % t_index] = _template_xml(
            str(tpl_id), width, height, _assign_ids(objects, "T%d_" % t_index),
        )
    for name, data in images.items():
        entries["Doc_0/Res/%s" % name] = bytes(data)
    entries.update(extra_files or {})

    resource_refs = ""
    if images:
        media = "".join(
            '<MultiMedia ID=%s Type="Image" Format="PNG"><MediaFile>%s</MediaFile></MultiMedia>'
            % (quoteattr(str(name)), escape(str(name))) for name in images
        )
        entries["Doc_0/DocumentRes.xml"] = _xml_bytes(
            '<Res xmlns="%s" BaseLoc="Res">%s</Res>' % (NS, media)
        )
        resource_refs = '<DocumentRes>DocumentRes.xml</DocumentRes>'
    tpl_refs = "".join(
        '<TemplatePage ID=%s BaseLoc=%s/>'
        % (quoteattr(str(tpl_id)), quoteattr("Tpls/Tpl_%d/Content.xml" % idx))
        for idx, tpl_id in enumerate(template_ids)
    )
    page_refs = "".join(
        '<Page ID="%d" BaseLoc=%s/>'
        % (idx + 1, quoteattr("Pages/%s/Content.xml" % page_id))
        for idx, page_id in enumerate(page_ids)
    )
    document_xml = (
        '<Document xmlns="%s"><CommonData><MaxUnitID>99</MaxUnitID>'
        '<PageArea><PhysicalBox>%s</PhysicalBox></PageArea>%s%s</CommonData>'
        '<Pages>%s</Pages></Document>'
        % (NS, _box((0, 0, page_width, page_height)), resource_refs, tpl_refs, page_refs)
    )
    if doc_doctype:
        document_xml = doc_doctype + "\n" + document_xml
    entries["Doc_0/Document.xml"] = _xml_bytes(document_xml)
    entries["OFD.xml"] = _xml_bytes(
        '<OFD xmlns="%s" Version="1.0" DocType="OFD"><DocBody>'
        '<DocRoot>Doc_0/Document.xml</DocRoot><DocInfo><DocID>demo-ofd</DocID>'
        '<Title>示例 · 非真实发票</Title></DocInfo></DocBody></OFD>' % NS
    )
    # 固定时间戳，保证重复生成的文件字节一致。
    order = ["OFD.xml", "Doc_0/Document.xml", "Doc_0/DocumentRes.xml"]
    names = [name for name in order if name in entries] + sorted(
        name for name in entries if name not in order
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in names:
            # upper_names=True 用于验证 OFD 包内路径大小写不敏感读取。
            write_name = name.upper() if upper_names else name
            info = zipfile.ZipInfo(write_name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            zf.writestr(info, entries[name])
    return path


# ---------------------------------------------------------------------------
# 虚构图片与示例发票
# ---------------------------------------------------------------------------

def _seal_font(size: int) -> Optional[Any]:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    candidates = [
        os.path.join(windir, "Fonts", "msyhbd.ttc"),
        os.path.join(windir, "Fonts", "msyh.ttc"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                continue
    return None


def seal_png(size: int = 240) -> bytes:
    """生成透明的红色示例印章（圆环、五角星和“示例”字样）。"""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    red = (183, 36, 48, 205)
    pad = max(5, size // 24)
    draw.ellipse((pad, pad, size - pad, size - pad), outline=red,
                 width=max(5, size // 24))
    cx, cy = size * 0.5, size * 0.44
    import math
    points = []
    for i in range(10):
        radius = size * (0.17 if i % 2 == 0 else 0.07)
        angle = -math.pi / 2 + i * math.pi / 5
        points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    draw.polygon(points, fill=red)
    font = _seal_font(max(20, int(size * 0.18)))
    if font is not None:
        text = "示例"
        box = draw.textbbox((0, 0), text, font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        draw.text((cx - tw / 2.0 - box[0], size * 0.67 - th / 2.0 - box[1]),
                  text, fill=red, font=font)
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def invoice_page(*, invoice_no: str = "24312000000123456801",
                 date: str = "2026年02月03日",
                 total: str = "636.00",
                 seller: str = "杭州云启科技有限公司",
                 buyer: str = "宁波恒达贸易有限公司",
                 item: str = "信息技术服务费（示例）",
                 pre_tax: str = "600.00", tax: str = "36.00",
                 tax_rate: str = "6%", upper: str = "陆佰叁拾陆元整",
                 with_stamp: bool = True) -> Dict[str, Any]:
    """组织一页虚构电子发票的文本与路径对象（210mm × 140mm）。"""
    objects = [
        text_object("电子发票（普通发票）", 72, 17.5, 5.4, RED),
        text_object("发票号码：" + invoice_no, 148, 11.7, 2.7, INK),
        text_object("开票日期：" + date, 157, 18.0, 2.7, INK),
        line_object(8, 22.0, 202, 22.0, color=RED, width=0.5),
        text_object("购买方名称：" + buyer, 12, 30.0, 3.2, INK),
        text_object("统一社会信用代码：91330200MA2C示例01", 12, 35.5, 2.5, MUTED),
        text_object("销售方名称：" + seller, 12, 43.2, 3.2, INK),
        text_object("统一社会信用代码：91330100MA2D示例02", 12, 48.7, 2.5, MUTED),
        line_object(8, 55.5, 202, 55.5, color=RULE, width=0.25),
        rect_object(10, 60.0, 192, 9.0, fill=SOFT),
        text_object("项目名称", 13, 66.0, 2.8, MUTED),
        text_object("数量", 99, 66.0, 2.8, MUTED),
        text_object("单价", 118, 66.0, 2.8, MUTED),
        text_object("金额", 147, 66.0, 2.8, MUTED),
        text_object("税率", 170, 66.0, 2.8, MUTED),
        text_object("税额", 184, 66.0, 2.8, MUTED),
        text_object(item, 13, 79.5, 3.0, INK),
        text_object("1", 99, 79.5, 3.0, INK),
        text_object(pre_tax, 118, 79.5, 3.0, INK),
        text_object(pre_tax, 147, 79.5, 3.0, INK),
        text_object(tax_rate, 170, 79.5, 3.0, INK),
        text_object(tax, 184, 79.5, 3.0, INK),
        line_object(10, 85.2, 202, 85.2, color=RULE, width=0.25),
        text_object("合计", 133, 93.0, 2.8, MUTED),
        text_object("¥" + pre_tax, 147, 93.0, 2.8, INK),
        text_object("¥" + tax, 183, 93.0, 2.8, INK),
        line_object(10, 97.2, 202, 97.2, color=RULE, width=0.25),
        text_object("价税合计（大写）", 12, 106.0, 2.9, MUTED),
        text_object(upper, 48, 106.0, 3.2, INK),
        text_object("（小写）", 142, 106.0, 2.9, MUTED),
        text_object("¥" + total, 154.5, 106.0, 4.4, RED),
        text_object("开票人：示例", 12, 121.0, 2.8, MUTED),
        text_object("本文件为软件演示用虚构发票，不是真实票据，不能用于报销或入账。",
                    64, 129.3, 2.1, MUTED),
    ]
    if with_stamp:
        objects.append(image_object("seal.png", 173, 100.0, 25, 25))
    return {"objects": objects, "width": PAGE_WIDTH, "height": PAGE_HEIGHT}


def invoice_template() -> Dict[str, Any]:
    return {
        "objects": [
            rect_object(8, 8, 194, 124, stroke=RULE, line_width=0.35),
            text_object("示例 · 非真实发票", 57, 87.0, 10.0, WATERMARK),
        ],
        "width": PAGE_WIDTH, "height": PAGE_HEIGHT,
    }


def build_example_invoice(path: str) -> str:
    return build_ofd(
        path, [invoice_page()], templates={"Tpl_0": invoice_template()},
        images={"seal.png": seal_png()},
    )


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    target = os.path.join(OUT_DIR, EXAMPLE_NAME)
    build_example_invoice(target)
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
