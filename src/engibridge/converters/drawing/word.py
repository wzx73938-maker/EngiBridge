"""WordprocessingML writer and offline reader for the document converters."""

from __future__ import annotations

import importlib
import posixpath
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from html import escape
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from engibridge.converters.base import ConversionContext
from engibridge.core.errors import EngiBridgeError, ErrorCode

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
D = "http://schemas.openxmlformats.org/drawingml/2006"
PKG = "http://schemas.openxmlformats.org/package/2006"
NS = {"w": W, "r": R, "a": f"{D}/main", "wp": f"{D}/wordprocessingDrawing"}
Line = dict[str, Any]


def valid_text(text: str) -> bool:
    return all(
        c in "\n\r\t" or (c != "\ufffd" and unicodedata.category(c) not in {"Cc", "Cs", "Co", "Cn"})
        for c in text
    )


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16")
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                if raw.startswith(b"\xef\xbb\xbf"):
                    raise
                text = raw.decode("gb18030")
    except UnicodeError as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "无法确定文本编码，请另存为 UTF-8。"
        ) from exc
    if not text.strip() or not valid_text(text.replace("\f", "")):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "文本为空或含无法确认的字符，请检查源文件编码。"
        )
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _flags() -> int:
    pdf = importlib.import_module("pymupdf")
    # Preserve unknown glyphs as replacement markers so we never emit raw font IDs.
    return int(
        pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES & ~pdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE
    )


def pdf_text(page: Any) -> str:
    return str(page.get_text("text", flags=_flags(), sort=False))


def editable_lines(page: Any) -> list[Line]:
    if (
        page.rotation
        or page.first_annot
        or page.first_widget
        or page.get_image_info()
        or page.get_cdrawings()
    ):
        return []
    lines: list[Line] = []
    for block in page.get_text("dict", flags=_flags())["blocks"]:
        for line in block.get("lines", []):
            if line["dir"] != (1.0, 0.0) or line["wmode"]:
                return []
            if any(
                not valid_text(s["text"])
                or s.get("alpha", 255) < 255
                or s["flags"] & 1
                or "symbol" in s["font"].lower()
                for s in line["spans"]
            ):
                return []
            lines.append(line)
    lines.sort(key=lambda row: (round(row["spans"][0]["origin"][1]), row["bbox"][0]))
    result: list[Line] = []
    for line in lines:
        if result:
            prev = result[-1]
            dy = line["spans"][0]["origin"][1] - prev["spans"][0]["origin"][1]
            gap = line["bbox"][0] - prev["bbox"][2]
            if abs(dy) < 1 and 0 <= gap < 3 * line["spans"][0]["size"]:
                if gap > 2:
                    prev["spans"][-1]["text"] += " "
                prev["spans"].extend(line["spans"])
                prev["bbox"] = (*prev["bbox"][:2], *line["bbox"][2:])
                continue
            if dy < 0.85 * line["spans"][0]["size"]:
                return []
        result.append(line)
    return result


def _run(text: str, size: float = 12, flags: int = 0, color: int = 0) -> str:
    style = ("<w:b/>" if flags & 16 else "") + ("<w:i/>" if flags & 2 else "")
    literal = escape(text).replace("\t", '</w:t><w:tab/><w:t xml:space="preserve">')
    return (
        f'<w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:eastAsia="微软雅黑"/>'
        f'{style}<w:color w:val="{color:06X}"/><w:sz w:val="{max(2, round(size * 2))}"/>'
        f'</w:rPr><w:t xml:space="preserve">{literal}</w:t></w:r>'
    )


def _section(w: float, h: float, margin: int = 0) -> str:
    return (
        f'<w:sectPr><w:pgSz w:w="{round(w * 20)}" w:h="{round(h * 20)}"/>'
        f'<w:pgMar w:top="{margin}" w:right="{margin}" w:bottom="{margin}" '
        f'w:left="{margin}" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>'
    )


def _picture(i: int, w: float, h: float) -> str:
    cx, cy = round(w * 12700), round(h * 12700)
    return (
        '<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" '
        'simplePos="0" relativeHeight="0" behindDoc="1" locked="0" layoutInCell="1" '
        'allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:wrapNone/><wp:docPr id="{i}" name="Page {i}"/>'
        f'<a:graphic><a:graphicData uri="{D}/picture"><pic:pic><pic:nvPicPr>'
        f'<pic:cNvPr id="{i}" name="Page {i}"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="rId{i}"/><a:stretch><a:fillRect/></a:stretch>'
        f'</pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/>'
        f'<a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
        "</a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:anchor>"
        "</w:drawing></w:r>"
    )


class _Writer:
    def __init__(self, z: ZipFile):
        self.z = z
        self.body = StringIO()
        self.rels: list[str] = []

    def add_text(self, text: str) -> None:
        for i, part in enumerate(text.split("\f")):
            for j, line in enumerate(part.split("\n")):
                br = "<w:pPr><w:pageBreakBefore/></w:pPr>" if i and not j else ""
                self.body.write(f"<w:p>{br}{_run(line)}</w:p>")
        self.body.write(_section(595, 842, 1080))

    def add_page(
        self, w: float, h: float, lines: list[Line], image: bytes | None, last: bool
    ) -> None:
        scale = min(1, 1584 / max(w, h))
        w, h = w * scale, h * scale
        sect = _section(w, h)
        end = "" if last else sect
        if image is not None:
            i = len(self.rels) + 1
            self.z.writestr(f"word/media/page{i}.png", image)
            self.rels.append(
                f'<Relationship Id="rId{i}" Type="{R}/image" Target="media/page{i}.png"/>'
            )
            self.body.write(
                f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" '
                'w:line="40" w:lineRule="exact"/>'
                f'<w:rPr><w:sz w:val="2"/></w:rPr>{end}</w:pPr>'
                f"{_picture(i, w, h)}</w:p>"
            )
        else:
            cursor = 0.0
            for n, line in enumerate(lines, 1):
                x, top, _, bottom = line["bbox"]
                height = max(1, (bottom - top) * scale)
                before = max(0, top * scale - cursor)
                cursor += before + height
                spans = "".join(
                    _run(s["text"], s["size"] * scale, s["flags"], s["color"])
                    for s in line["spans"]
                )
                tail = end if n == len(lines) else ""
                self.body.write(
                    f'<w:p><w:pPr><w:spacing w:before="{round(before * 20)}" '
                    f'w:after="0" w:line="{round(height * 20)}" w:lineRule="exact"/>'
                    f'<w:ind w:left="{round(x * scale * 20)}"/>{tail}</w:pPr>{spans}</w:p>'
                )
        if last:
            self.body.write(sect)

    def finish(self) -> None:
        self.z.writestr(
            "[Content_Types].xml",
            f'<Types xmlns="{PKG}/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
            'package.relationships+xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        rels = f'<Relationships xmlns="{PKG}/relationships">'
        self.z.writestr(
            "_rels/.rels",
            rels + f'<Relationship Id="rId1" Type="{R}/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        )
        self.z.writestr(
            "word/_rels/document.xml.rels", rels + "".join(self.rels) + "</Relationships>"
        )
        ns = " ".join(f'xmlns:{key}="{uri}"' for key, uri in NS.items())
        self.z.writestr(
            "word/document.xml",
            f'<w:document {ns} xmlns:pic="{D}/picture">'
            f"<w:body>{self.body.getvalue()}</w:body></w:document>",
        )


@contextmanager
def writer(path: Path) -> Iterator[_Writer]:
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
        w = _Writer(z)
        yield w
        w.finish()


def _check_package(z: ZipFile) -> None:
    if (
        sum(info.file_size for info in z.infolist()) > 512 * 1024 * 1024
        or z.getinfo("word/document.xml").file_size > 32 * 1024 * 1024
    ):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "Word 文件解压后过大，请拆分文档。")


def native_export(path: Path, out: Path) -> None:
    if path.suffix.lower() != ".docx":
        raise ValueError("Expected a DOCX file")
    with ZipFile(path) as z:
        _check_package(z)
        for name in z.namelist():
            if name.lower().endswith("vbaproject.bin"):
                raise ValueError("Macros detected")
            if name.endswith(".rels") and any(
                rel.get("TargetMode") == "External"
                and not rel.get("Type", "").endswith("/hyperlink")
                for rel in ET.fromstring(z.read(name))
            ):
                raise ValueError("External resources")
    client = importlib.import_module("win32com.client")
    app = client.DispatchEx("Word.Application")
    try:
        app.Visible = False
        app.DisplayAlerts = 0
        app.AutomationSecurity = 3
        doc = app.Documents.Open(
            str(path.resolve()),
            ReadOnly=True,
            AddToRecentFiles=False,
            ConfirmConversions=False,
            Visible=False,
            PasswordDocument="",
            NoEncodingDialog=True,
        )
        try:
            doc.ExportAsFixedFormat(str(out.resolve()), 17)
        finally:
            doc.Close(False)
    finally:
        app.Quit(False)
    with importlib.import_module("pymupdf").open(out) as result:
        if not result.is_pdf or not len(result):
            raise ValueError("Invalid Word export")


def _sections(body: ET.Element) -> Iterator[tuple[list[ET.Element], ET.Element]]:
    nodes: list[ET.Element] = []
    for child in body:
        if child.tag == f"{{{W}}}sectPr":
            if nodes:
                yield nodes, child
            nodes = []
            continue
        nodes.append(child)
        sect = child.find("w:pPr/w:sectPr", NS)
        if sect is not None:
            yield nodes, sect
            nodes = []
    if nodes:
        yield nodes, ET.Element("section")


def _plain(node: ET.Element) -> str:
    parts = []
    for el in node.iter():
        if el.tag == f"{{{W}}}t":
            parts.append(el.text or "")
        elif el.tag == f"{{{W}}}tab":
            parts.append("\t")
        elif el.tag == f"{{{W}}}br":
            parts.append("\f" if el.get(f"{{{W}}}type") == "page" else "\n")
    return "".join(parts)


def _text(nodes: list[ET.Element]) -> str:
    lines = []
    for el in nodes:
        if el.tag == f"{{{W}}}tbl":
            for row in el.findall("w:tr", NS):
                lines.append("\t".join(_plain(c) for c in row.findall("w:tc", NS)))
        else:
            lines.append(_plain(el))
    return "\n".join(lines)


def _image(z: ZipFile, rel: ET.Element) -> bytes:
    rels = ET.fromstring(z.read("word/_rels/document.xml.rels"))
    for item in rels:
        if item.get("Id") == rel.get(f"{{{R}}}embed") and item.get("TargetMode") != "External":
            name = posixpath.normpath(posixpath.join("word", item.attrib["Target"])).lstrip("/")
            if name.startswith("word/media/"):
                return z.read(name)
    raise EngiBridgeError(
        ErrorCode.CONVERSION_FAILED, "文档包含缺失或外部图片，请先将图片嵌入文档。"
    )


def _value(el: ET.Element, key: str, default: int) -> float:
    return float(el.get(f"{{{W}}}" + key, str(default)))


def _html(
    node: ET.Element, z: ZipFile, archive: Any, images: list[str], width: float, height: float
) -> str:
    if node.tag == f"{{{W}}}tbl":
        rows = []
        for row in node.findall("w:tr", NS):
            cells = []
            for cell in row.findall("w:tc", NS):
                data = "".join(
                    _html(p, z, archive, images, width, height) for p in cell.findall("w:p", NS)
                )
                cells.append(f"<td>{data}</td>")
            rows.append("<tr>" + "".join(cells) + "</tr>")
        return "<table>" + "".join(rows) + "</table>"
    result = []
    for run in node.iter(f"{{{W}}}r"):
        content = []
        for part in run:
            if part.tag == f"{{{W}}}t":
                content.append(escape(part.text or ""))
            elif part.tag == f"{{{W}}}br":
                content.append("\f" if part.get(f"{{{W}}}type") == "page" else "<br/>")
            elif part.tag == f"{{{W}}}tab":
                content.append("&#160;" * 4)
            elif part.tag == f"{{{W}}}drawing":
                for rel in part.findall(".//a:blip", NS):
                    name = f"image{len(images)}.png"
                    archive.add(_image(z, rel), name)
                    images.append(name)
                    size = part.find(".//wp:extent", NS)
                    w, h = (
                        (float(size.attrib[k]) / 12700 for k in ("cx", "cy"))
                        if size is not None
                        else (width, height)
                    )
                    scale = min(1, width / w, height / h)
                    content.append(
                        f'<img src="{name}" style="width:{w * scale}pt;height:{h * scale}pt"/>'
                    )
        value = "".join(content)
        if run.find("w:rPr/w:b", NS) is not None:
            value = f"<b>{value}</b>"
        if run.find("w:rPr/w:i", NS) is not None:
            value = f"<i>{value}</i>"
        sz = run.find("w:rPr/w:sz", NS)
        if sz is not None:
            value = f'<span style="font-size:{_value(sz, "val", 24) / 2}pt">{value}</span>'
        result.append(value.replace("\f", '</p><p style="page-break-before:always">'))
    align = node.find("w:pPr/w:jc", NS)
    direction = align.get(f"{{{W}}}val") if align is not None else "left"
    if direction not in ("center", "right"):
        direction = "left"
    return f'<p style="text-align:{direction}">{"".join(result) or "<br/>"}</p>'


def _defaults(z: ZipFile) -> tuple[float, float, float]:
    size, after, leading = 12.0, 4.0, 1.2
    if "word/styles.xml" in z.namelist():
        styles = ET.fromstring(z.read("word/styles.xml"))
        font = styles.find("w:docDefaults/w:rPrDefault/w:rPr/w:sz", NS)
        spacing = styles.find("w:docDefaults/w:pPrDefault/w:pPr/w:spacing", NS)
        if font is not None:
            size = _value(font, "val", 24) / 2
        if spacing is not None:
            after = _value(spacing, "after", 80) / 20
            if spacing.get(f"{{{W}}}lineRule", "auto") == "auto":
                leading = _value(spacing, "line", 288) / 240
    return size, after, leading


def _section_css(defaults: tuple[float, float, float], sect: ET.Element) -> str:
    size, after, leading = defaults
    grid = sect.find("w:docGrid", NS)
    if grid is not None and grid.get(f"{{{W}}}type") in ("lines", "linesAndChars"):
        pitch = _value(grid, "linePitch", 0) / 20
        if pitch > size > 0:
            leading *= pitch / size
    return (
        f"body{{margin:0;font-size:{size}pt;font-family:serif}}"
        f"p{{margin:0 0 {after}pt;line-height:{leading};white-space:pre-wrap}}"
        "table{border-collapse:collapse;width:100%}td{border:0.5pt solid #555;padding:3pt}"
    )


def _page_group(
    pdf: Any,
    doc: Any,
    z: ZipFile,
    nodes: list[ET.Element],
    sect: ET.Element,
    css: str,
    ctx: ConversionContext,
) -> None:
    pg = sect.find("w:pgSz", NS)
    w, h = (
        (_value(pg, "w", 11900) / 20, _value(pg, "h", 16840) / 20) if pg is not None else (595, 842)
    )
    if not 1 <= min(w, h) <= max(w, h) <= 14400:
        raise ValueError("Invalid page size")
    mar = sect.find("w:pgMar", NS)
    left, top, right, bottom = [
        _value(mar, k, 1080) / 20 if mar is not None else 54
        for k in ("left", "top", "right", "bottom")
    ]
    if left + right >= w or top + bottom >= h:
        raise ValueError("Invalid margins")
    # A page-sized picture already has a precise placement. Avoid HTML reflow/resampling.
    if len(nodes) == 1 and not _plain(nodes[0]).strip():
        pics = nodes[0].findall(".//a:blip", NS)
        size = nodes[0].find(".//wp:extent", NS)
        if (
            len(pics) == 1
            and size is not None
            and abs(float(size.attrib["cx"]) / 12700 - w) < 0.1
            and abs(float(size.attrib["cy"]) / 12700 - h) < 0.1
        ):
            page = doc.new_page(width=w, height=h)
            page.insert_image(page.rect, stream=_image(z, pics[0]), keep_proportion=False)
            return
    archive = pdf.Archive()
    images: list[str] = []
    html = "".join(
        _html(node, z, archive, images, w - left - right, h - top - bottom) for node in nodes
    )
    story = pdf.Story(html=html, user_css=css, archive=archive)
    buf = BytesIO()
    writer = pdf.DocumentWriter(buf)
    more = True
    try:
        while more:
            ctx.check_cancelled()
            device = writer.begin_page(pdf.Rect(0, 0, w, h))
            more, used = story.place(pdf.Rect(left, top, w - right, h - bottom))
            if more and pdf.Rect(used).height <= 0:
                raise ValueError("No content fits on this page")
            story.draw(device)
            writer.end_page()
    finally:
        writer.close()
    with pdf.open(stream=buf.getvalue(), filetype="pdf") as group:
        if len(images) > sum(len(p.get_image_info()) for p in group):
            raise ValueError("Unsupported embedded picture")
        text = "".join(pdf_text(p) for p in group)
        expected = "".join(_text(nodes).split())
        actual = "".join(text.split())
        if not valid_text(text) or unicodedata.normalize("NFC", actual) != unicodedata.normalize(
            "NFC", expected
        ):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "导出后字符与原文不一致，已停止交付。请检查字体、罕见字符或使用本机 Word。",
            )
        doc.insert_pdf(group)


def export(path: Path, out: Path, ctx: ConversionContext) -> None:
    try:
        with ZipFile(path) as z:
            _check_package(z)
            body = ET.fromstring(z.read("word/document.xml")).find("w:body", NS)
            if body is None:
                raise ValueError("Missing document body")
            if any(
                body.find(f".//{{*}}{tag}") is not None
                for tag in ("oMath", "chart", "object", "altChunk", "pict")
            ):
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "包含内置排版无法完整还原的公式、图表或嵌入对象，请使用本机 Word 导出。",
                )
            if out.suffix == ".txt":
                text = "\f".join(_text(nodes) for nodes, _ in _sections(body))
                if not text.strip() or not valid_text(text.replace("\f", "")):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, "文档没有可可靠提取的正文，请使用 PDF。"
                    )
                out.write_text(text, encoding="utf-8-sig")
                return
            pdf = importlib.import_module("pymupdf")
            defaults = _defaults(z)
            with pdf.open() as doc:
                for nodes, sect in _sections(body):
                    ctx.check_cancelled()
                    css = _section_css(defaults, sect)
                    start = 0
                    for i, node in enumerate(nodes):
                        if i and node.find("w:pPr/w:pageBreakBefore", NS) is not None:
                            _page_group(pdf, doc, z, nodes[start:i], sect, css, ctx)
                            start = i
                    _page_group(pdf, doc, z, nodes[start:], sect, css, ctx)
                doc.save(out, garbage=4, deflate=True)
    except EngiBridgeError:
        raise
    except Exception as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "无法完整读取 Word 内容，请检查文件、图片和分页，或使用本机 Word 导出。",
            details=str(exc),
        ) from exc
