"""Round-trip content checks independent of desktop software."""

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pymupdf as pdf
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError
from engibridge.core.graph import ConversionGraph
from engibridge.engines.base import EngineKind, EngineRegistry, EngineStatus
from engibridge.engines.python_libs import PYTHON_LIB_PROBES

TEXT = "技术参数：编号 A-00123 温度 25.5 ℃ ±0.02 μm & <5"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "中英文资料.pdf"
    with pdf.open() as doc:
        page = doc.new_page(width=432, height=216)
        page.insert_text((20, 50), "技术参数：编号", fontname="china-s")
        page.insert_text((115, 50), "A-00123 & <5")
        scan = page.get_pixmap()
        doc.new_page(width=432, height=216).insert_image(pdf.Rect(0, 0, 432, 216), pixmap=scan)
        doc.save(path)
    return path


def convert(path: Path, target: str, **options: object) -> Path:
    reg = ConverterRegistry.discover()
    fmt = detect(path).format_id
    assert fmt
    route = ConversionGraph(reg.all(), EngineRegistry(PYTHON_LIB_PROBES).refresh()).find_route(
        fmt, target
    )
    assert route and route.available
    art = Artifact.file(fmt, path)
    for hop in route.hops:
        ctx = _TestCtx(path.parent / hop.converter_id)
        ctx.options.update(options)
        conv = reg.get(hop.converter_id)()
        art = conv.convert(art, ctx)
        conv.validate_output(art)
    assert art.path and detect(art.path).format_id == target
    return art.path


@pytest.mark.parametrize("target", ["png", "jpg", "tiff"])
def test_complete_pages(source: Path, target: str) -> None:
    from PIL import Image

    first = convert(source, target, dpi=150)
    files = sorted(first.parent.glob(f"*.{target}"))
    assert len(files) == 2
    with pdf.open(source) as doc:
        for page, path in zip(doc, files, strict=True):
            with Image.open(path) as im:
                assert im.size == (900, 450)
                assert im.getextrema()[0][0] < 80
                if target != "jpg":
                    assert im.convert("RGB").tobytes() == page.get_pixmap(dpi=150).samples
    with pdf.open(convert(first, "pdf")) as back:
        assert len(back) == 1
        assert back[0].rect.width == pytest.approx(432, abs=0.1)
        assert back[0].get_images()[0][2:4] == (900, 450)


@pytest.mark.parametrize(("mode", "images"), [("smart", 1), ("layout", 2)])
def test_hybrid_word(source: Path, mode: str, images: int) -> None:
    path = convert(source, "docx", docx_mode=mode)
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        assert len(root.findall(".//{*}sectPr")) == 2
        assert len([n for n in z.namelist() if n.endswith(".png")]) == images
        content = "".join(t.text or "" for t in root.findall(".//{*}t"))
        if mode == "smart":
            assert "技术参数：编号" in content and "A-00123 & <5" in content
        else:
            assert not content
    with pdf.open(convert(path, "pdf")) as back:
        assert len(back) == 2
        assert back[1].get_images()
        assert back[1].rect.width == pytest.approx(432)
        if mode == "smart":
            assert "技术参数" in back[0].get_text()
    with pytest.raises(EngiBridgeError):
        convert(source, "txt")


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "gb18030"])
def test_text_roundtrip(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "说明.txt"
    path.write_text(TEXT, encoding=encoding)
    assert detect(path).format_id == "txt"
    word = convert(path, "docx")
    assert convert(word, "txt").read_text("utf-8-sig").strip() == TEXT
    assert convert(convert(word, "pdf"), "txt").read_text("utf-8-sig").strip() == TEXT
    path.write_text("x y\n1 2\n4 5\n", encoding="utf8")
    assert detect(path).format_id == "txt_table"


def test_no_unsafe_bridges() -> None:
    reg = ConverterRegistry.discover()
    engines = EngineRegistry(PYTHON_LIB_PROBES).refresh()
    graph = ConversionGraph(reg.all(), engines)
    # Dedicated tracing now supports PNG. Raster-to-PDF is still never a vector bridge.
    traced = graph.find_route("png", "dxf")
    assert traced and traced.available
    assert [h.converter_id for h in traced.hops] == ["drawing.png_trace", "drawing.dxf_write"]
    assert not any(h.source == "pdf" or h.target == "pdf" for h in traced.hops)
    assert graph.find_route("docx", "dxf") is None
    assert graph.find_route("png", "txt") is None
    assert graph.find_route("docx", "png").display_path == ("docx", "pdf", "png")
    assert graph.find_route("pdf", "png").hops[0].target == "png"
    assert graph.find_route("pdf", "dxf").available
    engines["app:word"] = EngineStatus("app:word", "Word", EngineKind.DESKTOP_APP, True)
    assert (
        "app:word" in ConversionGraph(reg.all(), engines).find_route("docx", "pdf").hops[0].requires
    )
    del engines["py:fitz"]
    assert not ConversionGraph(reg.all(), engines).find_route("pdf", "png").available


def test_reject_bad_inputs(source: Path) -> None:
    with pytest.raises(EngiBridgeError):
        convert(source, "png", dpi=9999)
    with pytest.raises(EngiBridgeError):
        convert(source, "docx", docx_mode="missing")
    protected = source.with_name("locked.pdf")
    with pdf.open(source) as doc:
        doc.save(protected, encryption=pdf.PDF_ENCRYPT_AES_256, user_pw="test", owner_pw="test")
    with pytest.raises(EngiBridgeError, match="加密"):
        convert(protected, "docx")
    bad = source.with_suffix(".txt")
    bad.write_bytes(b"A\x00\xff")
    with pytest.raises(EngiBridgeError):
        convert(bad, "docx")


def test_full_page_images_are_anchored_to_page_not_line_baseline(source: Path) -> None:
    with zipfile.ZipFile(convert(source, "docx", docx_mode="layout")) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        for axis in ("positionV", "positionH"):
            positions = root.findall(".//{*}anchor/{*}" + axis)
            assert len(positions) == 2
            assert all(p.get("relativeFrom") == "page" and p[0].text == "0" for p in positions)


def test_offline_word_with_tables_and_page_breaks(tmp_path: Path) -> None:
    from engibridge.converters.drawing.word import W

    path = tmp_path / "混排.docx"
    xml = f"""<w:document xmlns:w="{W}"><w:body>
        <w:p><w:r><w:t>第一部分</w:t><w:br w:type="page"/><w:t>第二部分</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>图纸编号</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>0012</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        </w:body></w:document>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    assert convert(path, "txt").read_text("utf-8-sig") == "第一部分\f第二部分\n图纸编号\t0012"
    with pdf.open(convert(path, "pdf")) as doc:
        assert len(doc) == 2
        assert "第一部分" in doc[0].get_text()
        assert all(s in doc[1].get_text() for s in ("第二部分", "图纸编号", "0012"))


def test_unsupported_characters_are_not_silently_replaced(tmp_path: Path) -> None:
    src = tmp_path / "疑难字.txt"
    src.write_text("工程图纸 𠀀", encoding="utf8")
    try:
        out = convert(src, "pdf")
    except EngiBridgeError as exc:
        assert "字符" in exc.message
    else:
        with pdf.open(out) as doc:
            assert "𠀀" in doc[0].get_text()


def test_image_roundtrip_and_multiframe(tmp_path: Path) -> None:
    from PIL import Image

    first = Image.new("RGBA", (64, 32), (23, 98, 151, 0))
    first.putpixel((5, 10), (1, 2, 3, 255))
    src = tmp_path / "图片.png"
    first.save(src)
    with Image.open(convert(convert(src, "tiff"), "png")) as restored:
        assert restored.convert("RGBA").tobytes() == first.tobytes()
    with Image.open(convert(src, "jpg")) as flat:
        assert flat.getpixel((44, 23)) == (255, 255, 255)
    multi = tmp_path / "扫描.tif"
    first.save(multi, save_all=True, append_images=[Image.new("RGBA", (32, 64), "red")])
    with pdf.open(convert(multi, "pdf")) as doc:
        assert len(doc) == 2
    output = convert(multi, "png")
    assert len(list(output.parent.glob("*.png"))) == 2


def test_no_silent_loss_of_unsupported_word_objects(tmp_path: Path) -> None:
    from engibridge.converters.drawing.word import W

    path = tmp_path / "公式.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{W}" '
            'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
            "<w:body><w:p><w:r><w:t>公式如下</w:t></w:r><m:oMath><m:r><m:t>x</m:t></m:r>"
            "</m:oMath></w:p></w:body></w:document>",
        )
    with pytest.raises(EngiBridgeError, match="公式"):
        convert(path, "pdf")


def test_inline_picture_and_text_both_survive(source: Path) -> None:
    from engibridge.converters.drawing.word import W

    full = convert(source, "docx", docx_mode="layout")
    dest = source.with_name("混合图文.docx")
    with zipfile.ZipFile(full) as z, zipfile.ZipFile(dest, "w") as out:
        for member in z.namelist():
            data = z.read(member)
            if member == "word/document.xml":
                doc = ET.fromstring(data)
                p = doc.find(".//{*}p")
                ET.SubElement(ET.SubElement(p, f"{{{W}}}r"), f"{{{W}}}t").text = "图示"
                ext = p.find(".//{*}extent")
                ext.set("cx", "1270000")
                ext.set("cy", "635000")
                data = ET.tostring(doc)
            out.writestr(member, data)
    with pdf.open(convert(dest, "pdf")) as doc:
        assert len(doc) == 2 and doc[0].get_image_info()
        assert "图示" in doc[0].get_text()


@pytest.mark.parametrize("rotate", [0, 90])
def test_pdf_vector_paper_units_rotation_and_curvature(tmp_path: Path, rotate: int) -> None:
    import ezdxf

    path = tmp_path / "图纸.pdf"
    with pdf.open() as doc:
        page = doc.new_page(width=200, height=300)
        page.draw_line((10, 20), (82, 20))
        page.draw_bezier((10, 80), (40, 10), (90, 120), (140, 100))
        page.set_rotation(rotate)
        doc.save(path)
    drawing = ezdxf.readfile(convert(path, "dxf"))
    assert drawing.units == 4
    model = drawing.modelspace()
    line = model.query("LINE")[0]
    delta = line.dxf.end - line.dxf.start
    assert line.dxf.start.y == pytest.approx((190 if rotate else 280) * 25.4 / 72)
    assert delta.magnitude == pytest.approx(25.4)
    assert abs(delta.y) == pytest.approx(25.4 if rotate else 0)
    curve = model.query("SPLINE")[0]
    assert curve.dxf.degree == 3 and len(curve.control_points) == 4
    if not rotate:
        assert curve.control_points[1][0] == pytest.approx(40 * 25.4 / 72)


def test_word_uses_default_font_and_paragraph_spacing(tmp_path: Path) -> None:
    from engibridge.converters.drawing.word import W

    path = tmp_path / "小字号.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{W}"><w:body>'
            "<w:p><w:r><w:t>Section A</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Section B</w:t></w:r></w:p></w:body></w:document>",
        )
        z.writestr(
            "word/styles.xml",
            f'<w:styles xmlns:w="{W}"><w:docDefaults>'
            '<w:rPrDefault><w:rPr><w:sz w:val="18"/></w:rPr></w:rPrDefault>'
            '<w:pPrDefault><w:pPr><w:spacing w:after="200"/></w:pPr></w:pPrDefault>'
            "</w:docDefaults></w:styles>",
        )
    with pdf.open(convert(path, "pdf")) as doc:
        lines = [line for block in doc[0].get_text("dict")["blocks"] for line in block["lines"]]
        assert lines[0]["spans"][0]["size"] == pytest.approx(9)
        assert lines[1]["bbox"][1] - lines[0]["bbox"][1] >= 19


def test_offline_word_grid_leading(tmp_path: Path) -> None:
    from engibridge.converters.drawing.word import W

    path = tmp_path / "网格.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{W}"><w:body>'
            "<w:p><w:r><w:t>Section A</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Section B</w:t></w:r></w:p>"
            '<w:sectPr><w:docGrid w:type="lines" w:linePitch="400"/></w:sectPr>'
            "</w:body></w:document>",
        )
    with pdf.open(convert(path, "pdf")) as doc:
        lines = [line for block in doc[0].get_text("dict")["blocks"] for line in block["lines"]]
        assert lines[1]["bbox"][1] - lines[0]["bbox"][1] >= 24
