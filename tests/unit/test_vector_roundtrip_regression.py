"""Keep exact geometry when interchanging legacy and reflected DXF profiles."""

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from test_laser import convert

from engibridge.converters.drawing.dxf_svg_conv import _profile_svg

ezdxf = pytest.importorskip("ezdxf")


@pytest.mark.parametrize("normal", [1, -1])
def test_legacy_slot_and_hole_roundtrip(tmp_path: Path, normal: int) -> None:
    src = tmp_path / "R12定位槽.dxf"
    doc = ezdxf.new("R12", units=4)
    model = doc.modelspace()
    model.add_circle((0, 0), 2.5)
    slot = model.add_polyline2d(
        [(10, 0), (30, 0), (30, 10), (10, 10)],
        close=True,
        dxfattribs={"extrusion": (0, 0, normal)},
    )
    slot.vertices[1].dxf.bulge = slot.vertices[3].dxf.bulge = 1
    model.add_polyline2d([(5, -5), (7, -5), (7, -10)])
    doc.saveas(src)

    svg = convert(src, "svg")
    xml = ET.parse(svg).getroot()
    assert len(xml.findall("{*}circle")) == 1
    (path,) = xml.findall("{*}path")
    assert path.attrib["d"].split().count("A") == 2
    circle, profile, stroke = ezdxf.readfile(convert(svg, "dxf")).modelspace()
    assert circle.dxf.radius == pytest.approx(2.5)
    assert profile.closed and len(profile) == 4
    assert [v[4] for v in profile] == pytest.approx([0, normal, 0, normal])
    assert [v[0] - circle.dxf.center.x for v in profile] == pytest.approx(
        [10 * normal, 30 * normal, 30 * normal, 10 * normal]
    )
    arcs = [e for e in profile.virtual_entities() if e.dxftype() == "ARC"]
    assert [a.dxf.radius for a in arcs] == pytest.approx([5, 5])
    assert not stroke.closed and len(stroke) == 3


def test_mirrored_hole_arc_and_bulge_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "镜像加工.dxf"
    doc = ezdxf.new("R2010", units=4)
    model = doc.modelspace()
    attrs = {"extrusion": (0, 0, -1)}
    model.add_line((0, 0), (10, 10))
    model.add_circle((20, 10), 3.25, dxfattribs=attrs)
    model.add_arc((20, 10), 4, 0, 270, dxfattribs=attrs)
    model.add_lwpolyline([(20, 0, 1), (30, 0, 0)], format="xyb", dxfattribs=attrs)
    doc.saveas(src)
    svg = convert(src, "svg")
    line, circle, arc, stroke = ezdxf.readfile(convert(svg, "dxf")).modelspace()
    assert circle.dxftype() == "CIRCLE"
    assert circle.dxf.center.x - line.dxf.start.x == pytest.approx(-20)
    assert circle.dxf.center.y - line.dxf.start.y == pytest.approx(10)
    assert circle.dxf.radius == pytest.approx(3.25)
    assert len(arc) == len(stroke) == 2
    assert arc[0][4] == pytest.approx(-(1 + 2**0.5))
    assert arc[0][0] - circle.dxf.center.x == pytest.approx(-4)
    assert arc[1][1] - circle.dxf.center.y == pytest.approx(-4)
    assert stroke[0][4] == pytest.approx(-1)
    assert stroke[1][0] - circle.dxf.center.x == pytest.approx(-10)


@pytest.mark.parametrize("kind", ["3d", "width", "fit", "tilted"])
def test_complex_legacy_profiles_keep_general_renderer(kind: str) -> None:
    doc = ezdxf.new("R2010", units=4)
    model = doc.modelspace()
    if kind == "3d":
        model.add_polyline3d([(0, 0, 0), (10, 10, 20)])
    else:
        line = model.add_polyline2d([(0, 0), (10, 10)])
        if kind == "width":
            line.dxf.default_start_width = 2
        elif kind == "fit":
            line.dxf.flags |= line.SPLINE_FIT_VERTICES_ADDED
        else:
            line.dxf.extrusion = (0, 1, 0)
    assert _profile_svg(doc) is None


def test_unlisted_layer_does_not_break_legacy_export(tmp_path: Path) -> None:
    src = tmp_path / "无图层表.dxf"
    doc = ezdxf.new("R12")
    doc.modelspace().add_polyline2d([(0, 0), (12, 0), (12, 6)], dxfattribs={"layer": "CUT"})
    doc.saveas(src)
    (profile,) = ezdxf.readfile(convert(convert(src, "svg"), "dxf")).modelspace()
    assert not profile.closed
    assert profile[1][0] - profile[0][0] == pytest.approx(12)
    assert profile[2][1] - profile[1][1] == pytest.approx(6)
