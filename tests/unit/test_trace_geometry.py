"""Round-trip analytic cutting shapes and protect narrow details."""

import math
from pathlib import Path
from xml.etree import ElementTree as ET

import ezdxf
import numpy as np
import pytest
from ezdxf import bbox
from PIL import Image, ImageDraw
from test_laser import convert

from engibridge.core.errors import EngiBridgeError


def sample(tmp_path: Path, shape: str, ext: str = "png") -> Path:
    y, x = np.mgrid[:240, :320] + 0.5
    x -= 30
    y -= 20
    distance = np.hypot(x - 100, y - 100)
    masks = {
        "ring": (distance <= 100) & (distance >= 98),
        "semi": (distance <= 100) & (y < 100),
        "rounded": np.hypot(np.maximum(abs(x - 130) - 100, 0), np.maximum(abs(y - 80) - 50, 0))
        <= 30,
        "slot": (x > 0) & (x < 260) & (y > 0) & (y < 160) & ~((x > 100) & (x < 101) & (y < 130)),
        "oblique": (x > 0) & (x < 240) & (y > x * 3 / 8) & (y < x * 3 / 8 + 30),
    }
    src = tmp_path / f"{shape}.{ext}"
    Image.fromarray(np.where(masks[shape], 0, 255).astype("uint8")).save(
        src, quality=98, dpi=(254, 254)
    )
    return src


@pytest.mark.parametrize("ext", ["png", "jpg", "tiff"])
def test_thin_ring_exact_circles(tmp_path: Path, ext: str) -> None:
    src = sample(tmp_path, "ring", ext)
    for path in (convert(src, "dxf"), convert(convert(src, "svg"), "dxf")):
        doc = ezdxf.readfile(path)
        assert not doc.audit().has_errors
        entities = list(doc.modelspace())
        assert len(entities) == 2 and all(e.dxftype() == "CIRCLE" for e in entities)
        assert sorted(e.dxf.radius for e in entities) == pytest.approx([9.8, 10])
        bottom_left = bbox.extents(entities).extmin.vec2
        for e in entities:
            np.testing.assert_allclose(e.dxf.center.vec2 - bottom_left, [10, 10], atol=1e-9)
    m = ezdxf.readfile(convert(src, "dxf", trace_mode="pixel")).modelspace()
    assert len(m) == 2 and all(
        e.dxftype() == "LWPOLYLINE" and e.closed and not e.has_arc for e in m
    )


@pytest.mark.parametrize(
    ("name", "arcs", "radius", "size"), [("rounded", 4, 3, (26, 16)), ("semi", 1, 10, (20, 10))]
)
def test_real_arc_segments(
    tmp_path: Path, name: str, arcs: int, radius: float, size: tuple[int, int]
) -> None:
    src = sample(tmp_path, name)
    dxf = convert(src, "dxf")
    svg = convert(dxf, "svg")
    for vector in [svg, convert(src, "svg")]:
        root = ET.parse(vector).getroot()
        assert len(root) == 1 and root[0].get("d", "").count("A") == arcs
        for path in [dxf, convert(vector, "dxf")]:
            m = ezdxf.readfile(path).modelspace()
            assert len(m) == 1 and m[0].closed and m[0].has_arc
            parts = list(m[0].virtual_entities())
            assert len(parts) == len(m[0])
            assert [p.dxf.radius for p in parts if p.dxftype() == "ARC"] == pytest.approx(
                [radius] * arcs
            )
            np.testing.assert_allclose(bbox.extents(m).size.vec2, size, atol=1e-6)


def test_one_pixel_slot_and_diagonal(tmp_path: Path) -> None:
    slot = sample(tmp_path, "slot")
    lines = ezdxf.readfile(convert(slot, "dxf")).modelspace()
    assert len(lines) == 1 and len(lines[0]) == 8
    assert (10.0, 3.0) in [tuple(p) for p in np.round(lines[0].get_points("xy"), 6)]
    assert (10.1, 3.0) in [tuple(p) for p in np.round(lines[0].get_points("xy"), 6)]
    diagonal = ezdxf.readfile(convert(sample(tmp_path, "oblique"), "dxf")).modelspace()
    assert len(diagonal) == 1 and diagonal[0].closed and len(diagonal[0]) <= 12
    np.testing.assert_allclose(bbox.extents(diagonal).size.vec2, [24, 12], atol=1e-7)


def test_independent_profiles_and_bad_mode(tmp_path: Path) -> None:
    p = tmp_path / "紧邻.png"
    img = Image.new("L", (240, 130), 255)
    draw = ImageDraw.Draw(img)
    for x in [10, 111]:
        draw.ellipse((x, 10, x + 99, 109), fill=0)
    img.save(p)
    m = ezdxf.readfile(convert(p, "dxf", trace_width_mm=201)).modelspace()
    assert len(m) == 2
    centers = sorted(e.dxf.center.x for e in m)
    assert centers == pytest.approx([50, 151])
    with pytest.raises(EngiBridgeError):
        convert(p, "svg", trace_mode="other")


def test_embedded_arc_and_notch(tmp_path: Path) -> None:
    y, x = np.mgrid[:220, :340] + 0.5
    ink = (x > 10) & (x < 330) & (y > 10) & (y < 210) & ((x - 170) ** 2 + (y - 10) ** 2 > 80**2)
    p = tmp_path / "半圆缺口.png"
    Image.fromarray(np.where(ink, 0, 255).astype("uint8")).save(p)
    m = ezdxf.readfile(convert(p, "dxf", trace_width_mm=320)).modelspace()
    assert len(m) == 1 and m[0].closed and m[0].has_arc
    arcs = [a for a in m[0].virtual_entities() if a.dxftype() == "ARC"]
    assert len(arcs) <= 4
    assert sum(
        a.dxf.radius * math.radians((a.dxf.end_angle - a.dxf.start_angle) % 360) for a in arcs
    ) == pytest.approx(math.pi * 80, abs=2)
    assert len(m[0]) <= 12


def test_no_new_crossings_or_flattened_details(tmp_path: Path) -> None:
    from collections import Counter

    from test_offline_zero_software import _TestCtx

    from engibridge.converters.drawing.trace import _contours
    from engibridge.converters.drawing.trace_geometry import _simplify

    rng = np.random.default_rng(213)
    for _ in range(100):
        mask = rng.random((18, 24)) < 0.51
        loops = _contours(mask, _TestCtx(tmp_path, "检查"))
        counts = Counter(p for line in loops for p in line)
        protected = {p for p, n in counts.items() if n > 1}
        edges = set()
        for loop in loops:
            nodes = [(x, y) for x, y, b in _simplify(loop, protected)]
            assert len(nodes) == len(set(nodes)) >= 3
            assert not (protected.intersection(loop) - set(nodes))
            for a, b in zip(nodes, nodes[1:] + nodes[:1], strict=True):
                key = tuple(sorted((a, b)))
                assert a != b and key not in edges
                edges.add(key)


def test_smooth_non_circular_profile(tmp_path: Path) -> None:
    y, x = np.mgrid[:240, :440] + 0.5
    profile = ((x - 220) / 210) ** 2 + ((y - 120) / 100) ** 2 <= 1
    p = tmp_path / "椭圆.png"
    Image.fromarray(np.where(profile, 0, 255).astype("uint8")).save(p)
    msp = ezdxf.readfile(convert(p, "dxf", trace_width_mm=420)).modelspace()
    assert len(msp) == 1 and msp[0].closed and len(msp[0]) < 60
    np.testing.assert_allclose(bbox.extents(msp).size.vec2, [420, 200], atol=0.02)
    from ezdxf.path import make_path

    for point in make_path(msp[0]).flattening(0.02):
        assert abs(math.hypot((point.x - 210) / 210, (point.y - 100) / 100) - 1) < 0.01
