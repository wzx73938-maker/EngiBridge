"""Check millimetres and native circular geometry after real drawing conversions."""

import math
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from test_laser import convert

ezdxf = pytest.importorskip("ezdxf")


@pytest.mark.parametrize("start,end,span", [(300, 60, 120), (30, 300, 270), (90, 270, 180)])
def test_native_dxf_arc_inch_roundtrip(tmp_path: Path, start: int, end: int, span: int) -> None:
    src = tmp_path / "英寸圆弧.dxf"
    doc = ezdxf.new("R2010", units=1)
    msp = doc.modelspace()
    msp.add_circle((2, 3), 0.25)
    msp.add_arc((2, 3), 1.5, start, end)
    doc.saveas(src)
    svg = convert(src, "svg")
    root = ET.parse(svg).getroot()
    (path,) = root.findall("{*}path")
    assert path.get("d", "").split().count("A") == 1
    circle, line = ezdxf.readfile(convert(svg, "dxf")).modelspace()
    assert circle.dxf.radius == pytest.approx(6.35)
    assert len(line) == 2 and not line.closed
    (arc,) = line.virtual_entities()
    assert arc.dxftype() == "ARC"
    assert arc.dxf.radius == pytest.approx(38.1, abs=1e-9)
    assert arc.dxf.center.distance(circle.dxf.center) < 1e-9
    assert (arc.dxf.end_angle - arc.dxf.start_angle) % 360 == pytest.approx(span)
    assert arc.dxf.start_angle % 360 == pytest.approx(start)


def test_compact_mirrored_slot_and_second_subpath(tmp_path: Path) -> None:
    src = tmp_path / "镜像槽.svg"
    src.write_text(
        '<svg width="100mm" height="50mm" viewBox="0 0 200 100">'
        '<path transform="translate(150 20) scale(-1 1)" '
        'd="m10 0h40a10 10 0 010 20h-40a10 10 0 010-20z M80 0a5 5 0 0 0 10 0"/>'
        "</svg>",
        encoding="utf8",
    )
    for file in (src, convert(convert(src, "dxf"), "svg")):
        slot, opening = ezdxf.readfile(convert(file, "dxf")).modelspace()
        assert slot.closed and len(slot) == 4
        assert [v[4] for v in slot] == pytest.approx([0, 1, 0, 1])
        assert [
            e.dxf.radius for e in slot.virtual_entities() if e.dxftype() == "ARC"
        ] == pytest.approx([5, 5])
        assert not opening.closed and len(opening) == 2
        assert opening[0][4] == pytest.approx(-1)


@pytest.mark.parametrize("width,height,count", [(50, 20, 8), (50, 10, 6), (10, 10, 4)])
def test_round_rect_has_four_exact_quadrants(
    tmp_path: Path, width: int, height: int, count: int
) -> None:
    src = tmp_path / "圆角.svg"
    src.write_text(f'<svg><rect width="{width}" height="{height}" rx="5"/></svg>', encoding="utf8")
    (profile,) = ezdxf.readfile(convert(src, "dxf")).modelspace()
    assert profile.closed and len(profile) == count
    assert len(set(profile.get_points("xy"))) == count
    arcs = [e for e in profile.virtual_entities() if e.dxftype() == "ARC"]
    assert [a.dxf.radius for a in arcs] == pytest.approx([5] * 4)
    assert [v[4] for v in profile if v[4]] == pytest.approx([-math.tan(math.pi / 8)] * 4)


def test_inherited_hidden_cut_and_visible_overrides(tmp_path: Path) -> None:
    src = tmp_path / "隐藏.svg"
    src.write_text(
        '<svg><defs><circle id="hole" r="12"/></defs>'
        '<g fill="none" style="stroke:none"><circle r="10"/><use href="#hole"/>'
        '<circle stroke="black" r="3"/><g fill="red" fill-opacity="0">'
        '<circle r="20"/><circle r="4" fill-opacity="1"/></g></g></svg>',
        encoding="utf8",
    )
    model = ezdxf.readfile(convert(src, "dxf")).modelspace()
    assert [e.dxf.radius for e in model] == [3, 4]


def test_stretched_arcs_stay_elliptical(tmp_path: Path) -> None:
    src = tmp_path / "椭圆.svg"
    src.write_text(
        '<svg><path transform="scale(2 1)" d="M0 0A10 10 0 0 0 20 0"/>'
        '<path d="M0 0A20 10 0 0 0 40 0"/></svg>',
        encoding="utf8",
    )
    for profile in ezdxf.readfile(convert(src, "dxf")).modelspace():
        assert not profile.has_arc and len(profile) > 20
        for x, y in profile.get_points("xy"):
            assert ((x - 20) / 20) ** 2 + (y / 10) ** 2 == pytest.approx(1)


def test_full_turn_dxf_arc_preserves_circle(tmp_path: Path) -> None:
    src = tmp_path / "全圆.dxf"
    doc = ezdxf.new("R2010", units=4)
    doc.modelspace().add_arc((0, 0), 3.2, 0, 360)
    doc.saveas(src)
    (circle,) = ezdxf.readfile(convert(convert(src, "svg"), "dxf")).modelspace()
    assert circle.dxftype() == "CIRCLE"
    assert circle.dxf.radius == pytest.approx(3.2)


def test_duplicate_line_vertices_on_slot(tmp_path: Path) -> None:
    src = tmp_path / "重复.svg"
    src.write_text(
        '<svg><path d="M0 0L0 0H40h0a5 5 0 0 1 0 10v0H0A5 5 0 0 1 0 0Z"/></svg>', encoding="utf8"
    )
    (slot,) = ezdxf.readfile(convert(src, "dxf")).modelspace()
    assert slot.closed and len(slot) == 4
    assert [v[4] for v in slot] == pytest.approx([0, -1, 0, -1])


@pytest.mark.parametrize("angle", [0, 30, 75, 90, 150, 310])
def test_small_semicircles_far_from_origin(tmp_path: Path, angle: int) -> None:
    src = tmp_path / "远端小孔.dxf"
    doc = ezdxf.new("R2010", units=1)
    msp = doc.modelspace()
    msp.add_line((0, 0), (0, 114))
    center = (104, 4)
    r = 0.03125
    msp.add_circle(center, r / 2)
    arc = msp.add_arc(center, r, angle, angle + 180)
    msp.add_lwpolyline([(*arc.start_point.vec2, -1), (*arc.end_point.vec2, 0)], format="xyb")
    doc.saveas(src)
    _, ref, first, second = ezdxf.readfile(convert(convert(src, "svg"), "dxf")).modelspace()
    for path, sign in ((first, 1), (second, -1)):
        assert path[0][4] == sign
        (segment,) = path.virtual_entities()
        assert segment.dxf.center.distance(ref.dxf.center) < 1e-9
        assert abs(segment.dxf.radius - r * 25.4) < 1e-9


def test_dimensioned_inch_line_exact_scale(tmp_path: Path) -> None:
    src = tmp_path / "英寸线.dxf"
    doc = ezdxf.new("R2010", units=1)
    doc.modelspace().add_line((0, 0), (100, 1))
    doc.saveas(src)
    (line,) = ezdxf.readfile(convert(convert(src, "svg"), "dxf")).modelspace()
    assert abs(line.dxf.end.x - line.dxf.start.x - 2540) < 1e-10
