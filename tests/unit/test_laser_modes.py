"""End-to-end checks on open paths, SVG dimensions and laser option validation."""

from pathlib import Path
from xml.etree import ElementTree as ET

import ezdxf
import pytest
from ezdxf import bbox
from PIL import Image, ImageDraw
from test_laser import convert, plate

from engibridge.core.errors import EngiBridgeError


@pytest.mark.parametrize("vertical", [False, True])
def test_single_axis_centerline_roundtrip(tmp_path: Path, vertical: bool) -> None:
    image = Image.new("L", (140, 140), 255)
    end = (10, 110) if vertical else (110, 10)
    ImageDraw.Draw(image).line([(10, 10), end], 0)
    src = tmp_path / "一条线.png"
    image.save(src, dpi=(254, 254))
    svg = convert(src, "svg", trace_mode="centerline")
    root = ET.parse(svg).getroot()
    assert len(root) == 1 and root[0].tag.endswith("polyline")
    assert min(map(float, root.attrib["viewBox"].split()[2:])) > 0
    for p in (convert(src, "dxf", trace_mode="centerline"), convert(svg, "dxf")):
        doc = ezdxf.readfile(p)
        msp = doc.modelspace()
        assert doc.units == 4 and len(msp) == 1 and not msp[0].closed
        assert len(msp[0]) == 2
        assert tuple(bbox.extents(msp).size.vec2) == pytest.approx((0, 10) if vertical else (10, 0))


def test_open_arc_not_closed_or_faceted(tmp_path: Path) -> None:
    doc = ezdxf.new("R2010", units=4)
    doc.modelspace().add_lwpolyline([(0, 0, -1), (10, 0, 0)], format="xyb")
    p = tmp_path / "弧线.dxf"
    doc.saveas(p)
    msp = ezdxf.readfile(convert(convert(p, "svg"), "dxf")).modelspace()
    assert len(msp) == 1 and not msp[0].closed and len(msp[0]) == 2
    assert msp[0].get_points("b")[0][0] == pytest.approx(-1)


@pytest.mark.parametrize("kerf", [-0.2, "NaN", "inf", "bad", True, 1_000_001])
def test_bad_kerf(tmp_path: Path, kerf: object) -> None:
    with pytest.raises(EngiBridgeError, match="切缝宽度应为"):
        convert(plate(tmp_path), "svg", trace_kerf_mm=kerf)


def test_centerline_rejects_kerf(tmp_path: Path) -> None:
    with pytest.raises(EngiBridgeError, match="切缝"):
        convert(plate(tmp_path), "dxf", trace_mode="centerline", trace_kerf_mm=0.2)


@pytest.mark.parametrize("mode", ["smooth", "pixel"])
def test_kerf_both_routes(tmp_path: Path, mode: str) -> None:
    src = plate(tmp_path)
    for target in ("dxf", "svg"):
        path = convert(src, target, trace_mode=mode, trace_width_mm="100", trace_kerf_mm="0.2")
        doc = ezdxf.readfile(path if target == "dxf" else convert(path, "dxf"))
        assert not doc.audit().has_errors
        boxes = sorted((bbox.extents([e]) for e in doc.modelspace()), key=lambda b: b.size.x)
        assert len(boxes) == 2
        assert tuple(boxes[1].size.vec2) == pytest.approx((100.2, 60.2))
        assert tuple(boxes[0].size.vec2) == pytest.approx((19.8, 19.8))
        assert tuple(boxes[0].center.vec2 - boxes[1].center.vec2) == pytest.approx((-30, 10))
