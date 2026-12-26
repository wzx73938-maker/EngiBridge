"""Sharp and concave corners in otherwise straight cutting paths."""

from pathlib import Path

import ezdxf
import numpy as np
import pytest
from PIL import Image
from test_laser import convert


@pytest.mark.parametrize(
    "corners",
    [
        [(0, 60), (139, 0), (182, 100), (43, 160)],
        [(0, 0), (220, 0), (260, 90), (220, 180), (0, 180), (0, 160), (180, 90), (0, 20)],
        [(0, 60), (139, 0), (182, 100), (100, 135), (100, 122), (99, 122), (99, 136), (43, 160)],
    ],
)
def test_straight_edge_intersections(tmp_path: Path, corners: list[tuple[int, int]]) -> None:
    # Sample an analytic polygon at pixel centres, without drawing strokes on its edges.
    y, x = np.mgrid[:200, :280] - 9.5
    mask = np.zeros_like(x, dtype=bool)
    for (u, v), (a, b) in zip(corners, corners[1:] + corners[:1], strict=True):
        if v != b:
            mask ^= ((y < v) != (y < b)) & (x < u + (a - u) * (y - v) / (b - v))
    src = tmp_path / "斜边.png"
    Image.fromarray(np.where(mask, 0, 255).astype("uint8")).save(src, dpi=(254, 254))
    expected = np.asarray(corners)
    expected[:, 1] = expected[:, 1].max() - expected[:, 1]
    for path in (convert(src, "dxf"), convert(convert(src, "svg"), "dxf")):
        doc = ezdxf.readfile(path)
        model = doc.modelspace()
        assert len(model) == 1 and model[0].closed and not model[0].has_arc
        actual = np.asarray(model[0].get_points("xy")) * 10
        assert len(actual) == len(expected)
        # Preserve every corner, including both ends of the one-pixel notch.
        actual -= actual.min(axis=0)
        start = np.linalg.norm(actual - expected[0], axis=1).argmin()
        np.testing.assert_allclose(np.roll(actual, -start, axis=0), expected, atol=0.25)


def test_notch_and_semicircle(tmp_path: Path) -> None:
    y, x = np.mgrid[:200, :320] + 0.5
    plate = (x > 10) & (x < 310) & (y > 10) & (y < 190)
    plate &= (x - 120) ** 2 + (y - 10) ** 2 > 60**2
    plate &= ~((x > 240) & (x < 241) & (y < 100))
    src = tmp_path / "半圆和细槽.png"
    Image.fromarray(np.where(plate, 0, 255).astype("uint8")).save(src)
    model = ezdxf.readfile(convert(src, "dxf", trace_width_mm=300)).modelspace()
    assert len(model) == 1 and model[0].closed and model[0].has_arc
    points = set(model[0].get_points("xy"))
    assert {(230, 90), (231, 90)} <= points


@pytest.mark.parametrize("degrees", [15, 26, 37.5])
def test_rotated_subpixel_box(tmp_path: Path, degrees: float) -> None:
    y, x = np.mgrid[:300, :300] - 149.5
    theta = np.radians(degrees)
    c, s = np.cos(theta), np.sin(theta)
    inside = (abs(x * c + y * s) < 84) & (abs(y * c - x * s) < 37)
    image = tmp_path / "旋转.png"
    Image.fromarray(np.where(inside, 0, 255).astype("uint8")).save(image, dpi=(254, 254))
    model = ezdxf.readfile(convert(image, "dxf")).modelspace()
    assert len(model) == 1 and model[0].closed and len(model[0]) == 4
    points = np.asarray(model[0].get_points("xy")) * 10
    measured = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1)
    np.testing.assert_allclose(sorted(measured), [74, 74, 168, 168], atol=1.2)
    np.testing.assert_allclose(
        np.ptp(points, axis=0), [inside.any(axis=0).sum(), inside.any(axis=1).sum()]
    )
