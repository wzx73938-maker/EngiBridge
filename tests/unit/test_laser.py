"""Physical-size and topology checks for raster tracing and vector interchange."""

from pathlib import Path
from xml.etree import ElementTree as ET

import ezdxf
import numpy as np
import pytest
from ezdxf import bbox
from PIL import Image, ImageDraw
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError
from engibridge.core.graph import ConversionGraph
from engibridge.engines.base import EngineRegistry
from engibridge.engines.python_libs import PYTHON_LIB_PROBES


def convert(src: Path, dst: str, **opts: object) -> Path:
    registry = ConverterRegistry.discover()
    graph = ConversionGraph(registry.all(), EngineRegistry(PYTHON_LIB_PROBES).refresh())
    fmt = detect(src).format_id
    route = graph.find_route(fmt, dst)
    assert route and route.available and route.id == graph.find_route(fmt, dst).id
    a = Artifact.file(fmt, src)
    for hop in route.hops:
        ctx = _TestCtx(src.parent / hop.converter_id, "轮廓精度")
        ctx.options.update(opts)
        c = registry.get(hop.converter_id)()
        a = c.convert(a, ctx)
        c.validate_output(a)
    assert a.path and detect(a.path).format_id == dst
    return a.path


def plate(tmp_path: Path, ext: str = "png") -> Path:
    img = Image.new("RGB", (120, 80), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((10, 10, 109, 69), fill="black")
    draw.rectangle((20, 20, 39, 39), fill="white")
    p = tmp_path / ("激光下料." + ext)
    img.save(p, dpi=(254, 254), quality=98)
    return p


def check_plate(path: Path, width: float) -> None:
    doc = ezdxf.readfile(path)
    assert doc.units == 4 and not doc.audit().has_errors
    polylines = list(doc.modelspace())
    assert len(polylines) == 2
    assert all(p.dxftype() == "LWPOLYLINE" and p.closed and len(p) == 4 for p in polylines)
    np.testing.assert_allclose(bbox.extents(polylines).size.vec2, (width, width * 0.6), atol=1e-7)
    areas = []
    for line in polylines:
        xy = np.array(line.get_points("xy"))
        x, y = xy.T
        areas.append((x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2)
    assert areas[0] * areas[1] < 0
    assert abs(sum(areas)) == pytest.approx(width**2 * 0.56, rel=1e-6)


@pytest.mark.parametrize("ext", ["png", "jpg", "tiff"])
def test_cut_paths_and_svg_round_trip(tmp_path: Path, ext: str) -> None:
    src = plate(tmp_path, ext)
    check_plate(convert(src, "dxf"), 10)
    for fmt in ("dxf", "svg"):
        out = convert(src, fmt, trace_width_mm=63.5)
        if fmt == "dxf":
            check_plate(out, 63.5)
            svg = convert(out, "svg")
        else:
            svg = out
        root = ET.parse(svg).getroot()
        assert not root.findall(".//{*}image")
        assert root.attrib["width"].endswith("mm")
        check_plate(convert(svg, "dxf"), 63.5)


def test_transparent_inverted_and_diagonal(tmp_path: Path) -> None:
    p = tmp_path / "透明.png"
    img = Image.new("RGBA", (6, 6), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1, 1), fill=(200, 200, 200, 255))
    d.rectangle((2, 2, 3, 3), fill=(200, 200, 200, 255))
    img.save(p)
    doc = ezdxf.readfile(
        convert(p, "dxf", trace_width_mm=40, trace_invert=True, trace_threshold=180)
    )
    paths = list(doc.modelspace())
    assert len(paths) == 2 and all(p.closed and len(p) == 4 for p in paths)
    assert all(bbox.extents([p]).size.x == pytest.approx(20) for p in paths)
    with pytest.raises(EngiBridgeError):
        convert(p, "svg", trace_invert=True, trace_threshold=220)


@pytest.mark.parametrize("ext", ["png", "jpg", "tiff"])
def test_empty_and_damaged_inputs(tmp_path: Path, ext: str) -> None:
    p = tmp_path / f"empty.{ext}"
    Image.new("RGB", (100, 100), "white").save(p)
    with pytest.raises(EngiBridgeError):
        convert(p, "dxf")
    p.write_bytes(b"invalid")
    with pytest.raises(EngiBridgeError):
        convert(p, "svg")


@pytest.mark.parametrize(
    "options", [{"trace_width_mm": -1}, {"trace_width_mm": "NaN"}, {"trace_threshold": 300}]
)
def test_bad_trace_options(tmp_path: Path, options: dict) -> None:
    with pytest.raises(EngiBridgeError):
        convert(plate(tmp_path), "dxf", **options)


def test_svg_physical_size_hidden_and_duplicate_closures(tmp_path: Path) -> None:
    svg = tmp_path / "激光.svg"
    svg.write_text(
        '<svg width="2in" height="25.4mm" viewBox="10 20 200 100" xmlns="http://www.w3.org/2000/svg">'
        '<g style="display:none"><rect width="9999" height="9999"/></g>'
        '<path d="M10 20H210V120H10V20Z"/><circle cx="110" cy="70" r="10"/></svg>',
        encoding="utf8",
    )
    drawing = ezdxf.readfile(convert(svg, "dxf"))
    assert drawing.units == 4
    line, circle = list(drawing.modelspace())
    assert line.closed and len(line) == 4
    np.testing.assert_allclose(bbox.extents([line]).size.vec2, [50.8, 25.4])
    assert circle.dxf.radius == pytest.approx(2.54)


def test_subcentimetre_dxf_no_enlargement(tmp_path: Path) -> None:
    src = tmp_path / "小件.dxf"
    doc = ezdxf.new("R2010", units=4)
    doc.modelspace().add_circle((0, 0), radius=2.375)
    doc.saveas(src)
    result = ezdxf.readfile(convert(convert(src, "svg"), "dxf"))
    assert result.units == 4
    assert len(result.modelspace()) == 1
    np.testing.assert_allclose(
        bbox.extents(result.modelspace()).size.vec2, [4.75, 4.75], atol=0.001
    )


def test_precision_of_curved_cut_paths(tmp_path: Path) -> None:
    src = tmp_path / "弧形.svg"
    src.write_text(
        '<svg width="200mm" height="200mm" viewBox="0 0 200 200">'
        '<path d="M0 100 A100 100 0 0 1 200 100"/>'
        '<rect x="20" y="20" width="50" height="40" rx="5"/>'
        '<path d="M0 0 C0 100 100 100 100 0"/>'
        "</svg>",
        encoding="utf8",
    )
    arc, rectangle, cubic = ezdxf.readfile(convert(src, "dxf")).modelspace()
    (semicircle,) = arc.virtual_entities()
    assert semicircle.dxftype() == "ARC"
    assert semicircle.dxf.radius == pytest.approx(100, abs=1e-9)
    a = np.array([p.vec2 for p in semicircle.flattening(0.009)])
    mid = (a[1:] + a[:-1]) / 2
    assert np.linalg.norm(mid - [100, -100], axis=1).min() >= 99.99
    segments = list(rectangle.virtual_entities())
    assert rectangle.closed and len(segments) == 8
    corners = [e for e in segments if e.dxftype() == "ARC"]
    assert [e.dxf.radius for e in corners] == pytest.approx([5] * 4)
    assert sum(len(list(e.flattening(0.009))) for e in corners) > 8
    assert min(np.linalg.norm(np.array(rectangle.get_points("xy")) - [20, -20], axis=1)) > 2
    t = np.linspace(0, 1, len(cubic) * 2 - 1)[1::2]
    exact = np.column_stack((300 * t**2 - 200 * t**3, -300 * t * (1 - t)))
    c = np.array(cubic.get_points("xy"))
    assert np.linalg.norm((c[1:] + c[:-1]) / 2 - exact, axis=1).max() <= 0.01


def test_no_silent_multipage_loss(tmp_path: Path) -> None:
    img = Image.open(plate(tmp_path))
    multi = tmp_path / "多页.tiff"
    img.save(multi, save_all=True, append_images=[img.copy()])
    with pytest.raises(EngiBridgeError, match="多页"):
        convert(multi, "dxf")


def test_raster_edges_once_and_signed_area(tmp_path: Path) -> None:
    from engibridge.converters.drawing.trace import _contours

    rng = np.random.default_rng(211)
    for _ in range(100):
        mask = rng.random((14, 19)) < 0.5
        loops = _contours(mask, _TestCtx(tmp_path, "轮廓"))
        edges = set()
        area = 0
        for loop in loops:
            assert len(loop) == len(set(loop)) >= 4
            for (x, y), (u, v) in zip(loop, loop[1:] + loop[:1], strict=True):
                assert (x == u) != (y == v)
                area += x * v - y * u
                for i in range(min(x, u), max(x, u)):
                    assert (
                        mask[y - 1, i] != mask[y, i]
                        if 0 < y < len(mask)
                        else mask[0 if y == 0 else -1, i]
                    )
                    assert (i, y, 0) not in edges
                    edges.add((i, y, 0))
                for j in range(min(y, v), max(y, v)):
                    assert (
                        mask[j, x - 1] != mask[j, x]
                        if 0 < x < mask.shape[1]
                        else mask[j, 0 if x == 0 else -1]
                    )
                    assert (x, j, 1) not in edges
                    edges.add((x, j, 1))
        assert area == 2 * mask.sum()
        padded = np.pad(mask, 1)
        assert len(edges) == sum(np.diff(padded, axis=k).sum() for k in (0, 1))


def test_mixed_svg_lengths(tmp_path: Path) -> None:
    src = tmp_path / "混合.svg"
    src.write_text(
        '<svg width="100mm" height="50mm"><rect width="1in" height="5mm"/></svg>', encoding="utf8"
    )
    drawing = ezdxf.readfile(convert(src, "dxf"))
    np.testing.assert_allclose(bbox.extents(drawing.modelspace()).size.vec2, [25.4, 5])


def test_bound_preview_dpi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from engibridge.converters.drawing import pdf_png_conv

    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("unsafe resolution reached renderer")

    monkeypatch.setattr(pdf_png_conv, "_render_drawing_matplotlib", unexpected)
    with pytest.raises(EngiBridgeError, match="DPI"):
        convert(convert(plate(tmp_path), "dxf"), "png", dpi=9999)


def test_svg_reused_holes_and_invisible_layers(tmp_path: Path) -> None:
    src = tmp_path / "复用.svg"
    src.write_text(
        """<svg width="80mm" height="40mm" viewBox="0 0 160 80"
       xmlns:xlink="http://www.w3.org/1999/xlink">
       <defs><circle id="hole" r="4"/><g id="pair">
       <use href="#hole" x="10"/><use xlink:href="#hole" x="50"/></g></defs>
       <rect width="160" height="80"/>
       <g transform="translate(10 0)"><use href="#pair" y="20"/>
       <use href="#pair" transform="translate(0 60)"/></g>
       <g opacity="0"><rect width="500" height="400"/></g>
       <path style="opacity:0%" d="M0 0h999"/>
       <path fill="none" stroke="none" d="M0 0h777"/>
       </svg>""",
        encoding="utf8",
    )
    msp = ezdxf.readfile(convert(src, "dxf")).modelspace()
    assert len(msp) == 5
    holes = list(msp.query("CIRCLE"))
    assert [(p.dxf.center.x, p.dxf.center.y, p.dxf.radius) for p in holes] == [
        (10, -10, 2),
        (30, -10, 2),
        (10, -30, 2),
        (30, -30, 2),
    ]
    np.testing.assert_allclose(bbox.extents(msp).size.vec2, [80, 40])


@pytest.mark.parametrize(
    "bad",
    [
        '<use href="#missing"/>',
        '<use href="file.svg#hole"/>',
        '<defs><g id="loop"><use href="#loop"/></g></defs><use href="#loop"/>',
        '<path d="M0 0L10 10L20"/>',
        '<path d="M0 0L1 1Q3 4 Z"/>',
        '<path d="M0 0 A10 10 0 2 1 20 0"/>',
        '<path d="M0 0 L1e999 20"/>',
        '<polygon points="0,0 20,0 20,10 0"/>',
        '<g clip-path="url(#cut)"><rect width="90" height="5"/></g>',
        '<path d="M0 0 L50 10" transform="translate(20 20) scale(bad)"/>',
    ],
)
def test_reject_incomplete_svg_instead_of_partial_cut(tmp_path: Path, bad: str) -> None:
    p = tmp_path / "部分.svg"
    p.write_text('<svg><rect width="10" height="10"/>' + bad + "</svg>", encoding="utf8")
    with pytest.raises(EngiBridgeError, match="SVG"):
        convert(p, "dxf")


def test_dxf_mixed_paths_no_extra_sheet_border(tmp_path: Path) -> None:
    p = tmp_path / "线框.dxf"
    doc = ezdxf.new("R2010", units=4)
    msp = doc.modelspace()
    msp.add_line((0, 0), (35, 0))
    msp.add_circle((10, 10), radius=3.5)
    msp.add_lwpolyline([(1, 4), (2, 4), (2, 6)])
    doc.saveas(p)
    back = ezdxf.readfile(convert(convert(p, "svg"), "dxf")).modelspace()
    assert [e.dxftype() for e in back] == ["LINE", "CIRCLE", "LWPOLYLINE"]
    assert not back[-1].closed
    assert back[1].dxf.radius == pytest.approx(3.5)
    np.testing.assert_allclose(bbox.extents(back).size.vec2, [35, 13.5], atol=1e-8)


def test_rendered_colour_drawing_does_not_cut_paper(tmp_path: Path) -> None:
    p = tmp_path / "彩色.dxf"
    doc = ezdxf.new("R2010", units=4)
    doc.modelspace().add_line((0, 0), (35, 10), dxfattribs={"color": 1})
    doc.saveas(p)
    back = ezdxf.readfile(convert(convert(p, "svg"), "dxf")).modelspace()
    assert len(back) == 1
    np.testing.assert_allclose(bbox.extents(back).size.vec2, [35, 10], atol=0.002)


@pytest.mark.parametrize("ext", ["png", "tiff"])
def test_high_depth_grayscale_preserves_holes(tmp_path: Path, ext: str) -> None:
    data = np.full((70, 120), 55555, dtype=np.uint16)
    data[5:65, 10:110] = 16000
    data[15:35, 20:40] = 45000
    src = tmp_path / f"灰度16.{ext}"
    Image.fromarray(data).save(src)
    check_plate(convert(src, "dxf", trace_width_mm=100), 100)


def test_svg_symbol_scaled_to_use_viewport(tmp_path: Path) -> None:
    src = tmp_path / "符号.svg"
    src.write_text(
        """<svg width="60mm" height="30mm" viewBox="0 0 600 300">
      <defs><symbol id="bolt" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></symbol></defs>
      <use href="#bolt" x="100" y="50" width="200" height="100"/>
    </svg>""",
        encoding="utf8",
    )
    hole = ezdxf.readfile(convert(src, "dxf")).modelspace()[0]
    np.testing.assert_allclose(hole.dxf.center.vec2, [20, -10])
    assert hole.dxf.radius == pytest.approx(4)


def test_reject_mixed_image_svg(tmp_path: Path) -> None:
    src = tmp_path / "混合内容.svg"
    src.write_text(
        '<svg><image href="outline.png"/><rect width="50" height="30"/></svg>', encoding="utf8"
    )
    with pytest.raises(EngiBridgeError, match="SVG"):
        convert(src, "dxf")


def test_nested_svg_and_paint_opacity(tmp_path: Path) -> None:
    src = tmp_path / "嵌套.svg"
    src.write_text(
        """<svg width="100mm" height="100mm" viewBox="0 0 100 100">
      <svg x="10" y="10" width="20" height="10" viewBox="0 0 200 100">
        <rect width="200" height="100"/></svg>
      <rect width="900" height="900" fill-opacity="0" stroke="none"/>
      <path d="M0 0H900" stroke="red" stroke-opacity="0" fill="none"/>
      <g transform="scale(0)"><circle r="22"/></g>
      <circle cx="20" cy="15" r="2" fill-opacity="0" stroke="blue"/>
    </svg>""",
        encoding="utf8",
    )
    msp = ezdxf.readfile(convert(src, "dxf")).modelspace()
    assert len(msp) == 2
    np.testing.assert_allclose(bbox.extents(msp).extmin.vec2, [10, -20])
    np.testing.assert_allclose(bbox.extents(msp).size.vec2, [20, 10])


@pytest.mark.parametrize(
    "extra",
    [
        '<rect width="10" height="20" style="transform:translate(40px,0px)"/>',
        '<defs><circle id="h" r="1"/><circle id="h" r="2"/></defs><use href="#h"/>',
    ],
)
def test_ambiguous_svg_placement(tmp_path: Path, extra: str) -> None:
    p = tmp_path / "定位.svg"
    p.write_text("<svg>" + extra + "</svg>", encoding="utf8")
    with pytest.raises(EngiBridgeError, match="SVG"):
        convert(p, "dxf")
