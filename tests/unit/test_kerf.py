"""Boundary offset and topology checks for laser kerf compensation."""

from pathlib import Path

import ezdxf
import pytest
from ezdxf import bbox
from test_laser import convert, plate
from test_offline_zero_software import _TestCtx

from engibridge.core.errors import EngiBridgeError


def drawing():
    doc = ezdxf.new("R2010", units=4)
    doc.layers.add("CUT")
    return doc.modelspace()


def test_nested_kerf_uses_depth_and_preserves_circles(tmp_path: Path) -> None:
    from engibridge.converters.drawing.kerf import compensate_kerf

    msp = drawing()
    circles = [msp.add_circle((20, 20), r, dxfattribs={"layer": "CUT"}) for r in (5, 10, 7, 3)]
    guide = msp.add_circle((20, 20), 30)
    compensate_kerf(msp, 0.2, _TestCtx(tmp_path))
    assert [c.dxf.radius for c in circles] == pytest.approx([5.1, 10.1, 6.9, 2.9])
    assert all(c.dxf.center == (20, 20, 0) for c in circles)
    assert guide.dxf.radius == 30


@pytest.mark.parametrize("target", ["dxf", "svg"])
def test_image_offsets_outer_and_hole(tmp_path: Path, target: str) -> None:
    path = convert(plate(tmp_path), target, trace_kerf_mm=0.2)
    doc = ezdxf.readfile(path if target == "dxf" else convert(path, "dxf"))
    assert doc.units == 4 and not doc.audit().has_errors
    profiles = sorted(doc.modelspace(), key=lambda e: bbox.extents([e]).size.x)
    assert len(profiles) == 2 and all(p.closed for p in profiles)
    hole, outer = [bbox.extents([p]) for p in profiles]
    assert tuple(hole.size.vec2) == pytest.approx([1.8, 1.8])
    assert tuple(outer.size.vec2) == pytest.approx([10.2, 6.2])
    assert tuple((hole.center - outer.center).vec2) == pytest.approx([-3, 1])


def test_rounded_kerf_preserves_arcs(tmp_path: Path) -> None:
    from engibridge.converters.drawing.kerf import compensate_kerf
    from engibridge.converters.drawing.trace_geometry import _rounded_box

    msp = drawing()
    shape = msp.add_lwpolyline(
        _rounded_box(30, 12, 4), format="xyb", close=True, dxfattribs={"layer": "CUT"}
    )
    compensate_kerf(msp, 0.4, _TestCtx(tmp_path))
    radii = [e.dxf.radius for e in shape.virtual_entities() if e.dxftype() == "ARC"]
    assert radii == pytest.approx([4.2] * 4)
    assert tuple(bbox.extents(msp).size.vec2) == pytest.approx([30.4, 12.4])


@pytest.mark.parametrize("problem", ["disappear", "touch", "merge", "cross", "slot", "open"])
def test_unsafe_kerf_is_rejected_atomically(tmp_path: Path, problem: str) -> None:
    from engibridge.converters.drawing.kerf import compensate_kerf

    msp = drawing()
    cut = {"layer": "CUT"}
    outer = msp.add_circle((0, 0), 10, dxfattribs=cut)
    if problem in ("disappear", "touch", "merge", "cross"):
        x, r = {"disappear": (0, 0.1), "touch": (11, 1), "merge": (11.1, 1), "cross": (10, 1)}[
            problem
        ]
        msp.add_circle((x, 0), r, dxfattribs=cut)
    else:
        msp.add_lwpolyline(
            [(20, 0), (26, 0), (26, 7), (24, 7), (24, 1), (23.9, 1), (23.9, 7), (20, 7)],
            close=problem != "open",
            dxfattribs=cut,
        )
    with pytest.raises(EngiBridgeError, match="切缝"):
        compensate_kerf(msp, 0.2, _TestCtx(tmp_path))
    assert len(msp) == 2 and outer.dxf.radius == 10


@pytest.mark.parametrize("sign", [-1, 1])
def test_semicircle_offset_preserves_arc_and_diameter(tmp_path: Path, sign: int) -> None:
    from engibridge.converters.drawing.kerf import compensate_kerf

    msp = drawing()
    cut = {"layer": "CUT"}
    for radius in [10, 5]:
        msp.add_lwpolyline(
            [(-radius, 0, sign), (radius, 0, 0)], format="xyb", dxfattribs=cut, close=True
        )
        if radius == 10:
            continue
        msp[-1].translate(0, -sign * 2, 0)
    compensate_kerf(msp, 0.2, _TestCtx(tmp_path))
    for index, (radius, height) in enumerate([(10.1, 10.2), (4.9, 4.8)]):
        arc, diameter = msp[index].virtual_entities()
        assert arc.dxftype() == "ARC" and arc.dxf.radius == pytest.approx(radius)
        assert diameter.dxftype() == "LINE"
        assert abs(diameter.dxf.start.y - arc.dxf.center.y) == pytest.approx(0.1)
        assert bbox.extents([msp[index]]).size.y == pytest.approx(height, abs=1e-5)


@pytest.mark.parametrize("kerf", [0.08, 0.1])
def test_narrow_concave_slot(tmp_path: Path, kerf: float) -> None:
    from engibridge.converters.drawing.kerf import compensate_kerf

    msp = drawing()
    notch = msp.add_lwpolyline(
        [(0, 0), (5, 0), (5, 5), (4.9, 5), (4.9, 1), (4.8, 1), (4.8, 5), (0, 5)],
        dxfattribs={"layer": "CUT"},
        close=True,
    )
    if kerf >= 0.1:
        with pytest.raises(EngiBridgeError, match="切缝"):
            compensate_kerf(msp, kerf, _TestCtx(tmp_path))
    else:
        compensate_kerf(msp, kerf, _TestCtx(tmp_path))
        assert len(notch) == 8
        bottom = [x for x, y in notch.get_points("xy") if abs(y - 1.04) < 1e-8]
        assert max(bottom) - min(bottom) == pytest.approx(0.02)


def test_limit_arc_resolution_and_total_expansion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engibridge.converters.drawing import kerf

    with pytest.raises(EngiBridgeError, match="切缝"):
        kerf._segments(1e30, 3.14)
    monkeypatch.setattr(kerf, "_MAX_NODES", 500)
    msp = drawing()
    for x in [0, 50]:
        msp.add_circle((x, 0), 1, dxfattribs={"layer": "CUT"})
    with pytest.raises(EngiBridgeError, match="切缝"):
        kerf.compensate_kerf(msp, 10, _TestCtx(tmp_path))
    assert [c.dxf.radius for c in msp] == [1, 1]
