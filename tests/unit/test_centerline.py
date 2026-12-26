"""Centerline path geometry and topology checks in pixel-centre coordinates."""

from pathlib import Path

import ezdxf
import numpy as np
import pytest
from PIL import Image, ImageDraw
from test_laser import convert
from test_offline_zero_software import _TestCtx

from engibridge.core.errors import EngiBridgeError


def trace(tmp_path: Path, mask: np.ndarray):
    from engibridge.converters.drawing.centerline import write_centerlines

    doc = ezdxf.new("R2010", units=4)
    doc.layers.add("CUT")
    msp = doc.modelspace()
    write_centerlines(msp, mask, 0, mask.shape[0], 1, 1, _TestCtx(tmp_path, "单线"))
    assert not doc.audit().has_errors
    assert all(e.dxf.layer == "CUT" for e in msp)
    return msp


@pytest.mark.parametrize("width", [1, 2, 3, 8, 15])
def test_single_open_stroke(tmp_path: Path, width: int) -> None:
    mask = np.zeros((30, 110), dtype=bool)
    mask[8 : 8 + width, 5:105] = True
    msp = trace(tmp_path, mask)
    assert len(msp) == 1 and not msp[0].closed
    np.testing.assert_allclose(
        sorted(msp[0].get_points("xy")), [(5.5, 22 - width / 2), (104.5, 22 - width / 2)]
    )


def test_diagonal_and_parallel_lines(tmp_path: Path) -> None:
    mask = np.eye(90, dtype=bool)
    mask |= np.eye(90, k=4, dtype=bool)
    msp = trace(tmp_path, mask)
    assert len(msp) == 2 and all(len(e) == 2 and not e.closed for e in msp)
    assert sorted(tuple(xy) for e in msp for xy in e.get_points("xy")) == [
        (0.5, 89.5),
        (4.5, 89.5),
        (89.5, 0.5),
        (89.5, 4.5),
    ]


@pytest.mark.parametrize("radius", [0, 2])
@pytest.mark.parametrize("cross", [False, True])
def test_junction_edges_once(tmp_path: Path, radius: int, cross: bool) -> None:
    mask = np.zeros((101, 101), dtype=bool)
    mask[50 - radius : 51 + radius, 10:91] = True
    mask[10 : 91 if cross else 51, 50 - radius : 51 + radius] = True
    msp = trace(tmp_path, mask)
    assert len(msp) == (4 if cross else 3)
    center = (50.5, 50.5)
    tips = []
    for e in msp:
        assert len(e) == 2 and not e.closed
        pts = list(map(tuple, e.get_points("xy")))
        pts.remove(center)
        tips.extend(pts)
    assert sorted(tips) == sorted(
        [(10.5, 50.5), (90.5, 50.5), (50.5, 90.5)] + ([(50.5, 10.5)] if cross else [])
    )


def test_circle_and_disjoint_stroke(tmp_path: Path) -> None:
    y, x = np.mgrid[:160, :190] + 0.5
    mask = abs(np.hypot(x - 80, y - 80) - 60) <= 2.5
    mask[10:150, 162:165] = True
    msp = trace(tmp_path, mask)
    assert len(msp) == 2
    circ = msp.query("CIRCLE")[0]
    assert circ.dxf.radius == pytest.approx(60, abs=0.25)
    np.testing.assert_allclose(circ.dxf.center.vec2, (80, 80), atol=0.25)
    assert not msp.query("LWPOLYLINE")[0].closed


def test_isolated_points_are_not_cuts(tmp_path: Path) -> None:
    mask = np.zeros((11, 11), dtype=bool)
    mask[::3, ::3] = True
    with pytest.raises(EngiBridgeError, match="中心线"):
        trace(tmp_path, mask)


def test_raster_to_centerline_dxf(tmp_path: Path) -> None:
    mask = np.zeros((50, 120), dtype=bool)
    mask[20:23, 10:110] = True
    p = tmp_path / "直线.png"
    Image.fromarray(np.where(mask, 0, 255).astype("uint8")).save(p, dpi=(254, 254))
    msp = ezdxf.readfile(convert(p, "dxf", trace_mode="centerline")).modelspace()
    assert len(msp) == 1 and not msp[0].closed
    np.testing.assert_allclose(sorted(msp[0].get_points("xy")), [(0.05, 0.15), (9.95, 0.15)])


@pytest.mark.parametrize("width", [3, 7, 10])
def test_oblique_flat_caps(tmp_path: Path, width: int) -> None:
    img = Image.new("1", (190, 190), 0)
    ImageDraw.Draw(img).line((10, 10, 170, 90), 1, width)
    msp = trace(tmp_path, np.asarray(img))
    assert len(msp) == 1 and len(msp[0]) == 2 and not msp[0].closed
    np.testing.assert_allclose(
        sorted(msp[0].get_points("xy")), [(10.5, 179.5), (170.5, 99.5)], atol=1
    )


def test_single_arc(tmp_path: Path) -> None:
    img = Image.new("1", (190, 190), 0)
    ImageDraw.Draw(img).arc((10, 10, 170, 170), 0, 180, 1, 3)
    msp = trace(tmp_path, np.asarray(img))
    assert len(msp) == 1 and not msp[0].closed and msp[0].has_arc
    (part,) = msp[0].virtual_entities()
    assert part.dxf.radius == pytest.approx(79, abs=0.4)
    assert (part.dxf.end_angle - part.dxf.start_angle) % 360 == pytest.approx(180, abs=1)


def test_parallel_branches_keep_tiny_opening(tmp_path: Path) -> None:
    mask = np.zeros((10, 12), dtype=bool)
    for x, y in [
        (2, 5),
        (2, 6),
        (3, 7),
        (3, 8),
        (4, 9),
        (5, 9),
        (4, 7),
        (5, 8),
        (7, 7),
        (7, 8),
        (6, 9),
    ]:
        mask[y, x] = True
    model = trace(tmp_path, mask)
    assert len(model) == 4
    edges = set()
    for line in model:
        points = list(map(tuple, line.get_points("xy")))
        for a, b in zip(points, points[1:], strict=False):
            key = tuple(sorted((a, b)))
            assert a != b and key not in edges
            edges.add(key)
    assert sum(len(line) > 2 for line in model) >= 2
