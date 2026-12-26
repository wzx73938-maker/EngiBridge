"""Thin binary strokes and trace each undirected link once, retaining open ends."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np

from engibridge.converters.base import ConversionContext
from engibridge.core.errors import EngiBridgeError, ErrorCode

_Pixel = tuple[int, int]
_Point = tuple[float, float]
_NEIGHBORS = ((0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1))


def _straight(mask: Any) -> list[_Point] | None:
    """Fit a single oblique stroke before thinning can fork its flat caps."""
    count = np.count_nonzero(mask)
    if not 24 <= count <= 250_000:
        return None
    ys, xs = np.nonzero(mask)
    if min(np.ptp(xs), np.ptp(ys)) < 4:
        return None
    xy = np.column_stack((xs, ys)) + 0.5
    center = xy.mean(axis=0)
    normal, axis = np.linalg.eigh(np.cov(xy.T))[1].T
    if min(abs(axis)) < 0.1:
        return None
    along = (xy - center) @ axis
    length = float(np.ptp(along))
    width = count / length
    if width < 1.1 or length < 6 * width or max(abs((xy - center) @ normal)) > width / 2 + 0.15:
        return None
    # Require a contiguous cross-section in every column. Reject holes and gaps.
    major, minor = (xs, ys) if abs(axis[0]) >= abs(axis[1]) else (ys, xs)
    idx = major - major.min()
    counts = np.bincount(idx)
    low = np.full(len(counts), mask.size)
    high = np.zeros(len(counts), dtype=int)
    np.minimum.at(low, idx, minor)
    np.maximum.at(high, idx, minor)
    if (
        (counts == 0).any()
        or (counts != high - low + 1).any()
        or (low[1:] > high[:-1] + 1).any()
        or (high[1:] < low[:-1] - 1).any()
    ):
        return None
    return [
        (float(x), float(y)) for x, y in (center + axis * along.min(), center + axis * along.max())
    ]


def _thin(mask: Any, ctx: ConversionContext) -> Any:
    """Guo-Hall thinning, using two lookup tables for the 8-neighbour patterns."""
    bits = [(np.arange(256) & (1 << i)) != 0 for i in range(8)]
    n, ne, e, se, s, sw, w, nw = bits
    transitions = sum((~bits[i]) & (bits[i + 1] | bits[(i + 2) % 8]) for i in range(0, 8, 2))
    degree = np.minimum(
        sum(bits[i - 1] | bits[i] for i in range(0, 8, 2)),
        sum(bits[i] | bits[i + 1] for i in range(0, 8, 2)),
    )
    eligible = (transitions == 1) & (degree >= 2) & (degree <= 3)
    tables = (eligible & ~(w & (s | sw | ~nw)), eligible & ~(e & (n | ne | ~se)))
    grid = np.pad(mask.astype(np.uint8), 1)
    h, width = mask.shape
    core = grid[1:-1, 1:-1]
    code = np.empty_like(core)
    budget = 500_000_000
    while True:
        changed = False
        for table in tables:
            ctx.check_cancelled()
            budget -= mask.size
            if budget < 0:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, "笔画太粗或图片过大，请裁剪图片后再提取中心线。"
                )
            code.fill(0)
            for dx, dy in reversed(_NEIGHBORS):
                code <<= 1
                code |= grid[1 + dy : h + 1 + dy, 1 + dx : width + 1 + dx]
            remove = table[code] & (core != 0)
            if remove.any():
                core[remove] = 0
                changed = True
        if not changed:
            return core


def _paths(thin: Any, ctx: ConversionContext) -> list[tuple[list[_Pixel], bool, bool]]:
    """Ignore diagonal shortcuts across corners and split at every branch."""
    if np.count_nonzero(thin) > 250_000:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "中心线节点过多，请裁剪或降噪。")
    ys, xs = np.nonzero(thin)
    graph: dict[_Pixel, list[_Pixel]] = {
        (x, y): [] for x, y in zip(xs.tolist(), ys.tolist(), strict=True)
    }
    for i, (x, y) in enumerate(graph):
        if i % 2048 == 0:
            ctx.check_cancelled()
        for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
            other = (x + dx, y + dy)
            if other not in graph:
                continue
            if dx and dy and ((x + dx, y) in graph or (x, y + dy) in graph):
                continue
            graph[x, y].append(other)
            graph[other].append((x, y))
    ends = {p for p, n in graph.items() if len(n) == 1}
    splits = {p for p, n in graph.items() if len(n) != 2}
    paths = []
    for p in sorted(graph, key=lambda k: k not in splits):
        while graph[p]:
            line = [p]
            q = p
            while graph[q]:
                r = graph[q].pop()
                graph[r].remove(q)
                line.append(r)
                q = r
                if q in splits:
                    break
            paths.append((line, p in ends, q in ends))
            if len(paths) > 20_000:
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "中心线路径过多，请裁剪或降噪。")
    return paths


def _advance(mask: Any, p: _Point, direction: _Point) -> _Point:
    x, y = p
    dx, dy = direction
    h, w = mask.shape
    step = max(abs(dx), abs(dy))
    if step:
        dx, dy = dx / step, dy / step
        while 0 <= x + dx < w and 0 <= y + dy < h and mask[int(y + dy), int(x + dx)]:
            x += dx
            y += dy
    return x, y


def _align(lines: list[tuple[list[_Pixel], bool, bool]], mask: Any) -> dict[_Pixel, _Point]:
    """Recenter straight strokes and their T-junctions using the ink width."""
    strokes: list[tuple[list[_Pixel], int, float]] = []
    joints: dict[_Pixel, list[tuple[int, float] | None]] = {}
    for line, start, end in lines:
        axis = None
        if len(line) >= 3 and line[0] != line[-1]:
            x, y = line[len(line) // 2]
            for k in (0, 1):
                mid = (x, y)[k]
                if not all(p[k] == mid for p in line[len(line) // 4 : len(line) * 3 // 4 + 1]):
                    continue
                direction = (1, 0) if k == 0 else (0, 1)
                low = _advance(mask, (x + 0.5, y + 0.5), (-direction[0], -direction[1]))[k]
                high = _advance(mask, (x + 0.5, y + 0.5), direction)[k]
                if high - low >= len(line) or any(not low <= p[k] + 0.5 <= high for p in line):
                    continue
                center = (low + high) / 2
                axis = (k, center)
                strokes.append((line, k, center))
                break
        for p, tip in ((line[0], start), (line[-1], end)):
            if not tip:
                joints.setdefault(p, []).append(axis)
    moved: dict[_Pixel, _Point] = {}
    for p, arms in joints.items():
        if None in arms:
            continue
        values = dict(a for a in arms if a is not None)
        if len(values) == 2 and len(set(arms)) == 2:
            moved[p] = (values[0], values[1])
    for line, k, value in strokes:
        if all(p not in joints or p in moved for p in (line[0], line[-1])):
            for p in line:
                moved.setdefault(p, (value, p[1] + 0.5) if k == 0 else (p[0] + 0.5, value))
    return moved


def _extend(points: list[_Point], mask: Any, start: bool, end: bool) -> None:
    """Recover stroke caps lost to thinning, never moving branch joints."""
    x, y = points[0]
    u, v = points[-1]
    dist = min(8, len(points) - 1)
    a, b = points[dist]
    c, d = points[-1 - dist]
    if start:
        points[0] = _advance(mask, (x, y), (x - a, y - b))
    if end:
        points[-1] = _advance(mask, (u, v), (u - c, v - d))


def _simplify(points: list[_Point]) -> list[_Point]:
    """Bound line deviation in source pixels, leaving original points on budget exhaustion."""
    last = len(points) - 1
    anchors = {0, last}
    pending = [(0, last)]
    budget = 32 * len(points)
    while pending:
        i, j = pending.pop()
        if j - i <= 1:
            continue
        budget -= j - i
        if budget < 0:
            return points
        x, y = points[i]
        dx, dy = points[j][0] - x, points[j][1] - y
        length = math.hypot(dx, dy)
        if not length:
            split = (i + j) // 2
        else:
            errors = [abs(dx * (v - y) - dy * (u - x)) for u, v in points[i + 1 : j]]
            peak = max(errors)
            if peak <= 0.72 * length:
                continue
            split = i + 1 + errors.index(peak)
        anchors.add(split)
        pending.extend(((i, split), (split, j)))
    return [points[i] for i in sorted(anchors)]


def _circle(points: list[_Point], closed: bool) -> tuple[_Point, float, float, float] | None:
    if len(points) < 32:
        return None
    data = np.asarray(points)
    center = data.mean(axis=0)
    local = data - center
    xy = np.column_stack((2 * local, np.ones(len(points))))
    a, b, _ = np.linalg.lstsq(xy, np.sum(local**2, axis=1), rcond=None)[0]
    cx, cy = center + (a, b)
    radii = np.hypot(data[:, 0] - cx, data[:, 1] - cy)
    radius = float(np.mean(radii))
    if radius < 6 or np.max(abs(radii - radius)) > 0.9:
        return None
    angles = np.unwrap(np.arctan2(data[:, 1] - cy, data[:, 0] - cx))
    sweep = float(angles[-1] - angles[0])
    if (
        abs(sweep) < (6 if closed else math.pi / 3)
        or abs(sweep) > math.tau
        or np.any(np.diff(angles) * sweep < 0)
    ):
        return None
    return (cx, cy), radius, float(angles[0]), sweep


def write_centerlines(
    msp: Any, mask: Any, xmin: int, ymax: int, sx: float, sy: float, ctx: ConversionContext
) -> None:
    """Write open strokes and closed loops with coordinates at pixel centres."""
    ctx.check_cancelled()
    attrs = {"layer": "CUT"}
    if straight := _straight(mask):
        msp.add_lwpolyline(
            [((x - xmin) * sx, (ymax - y) * sy) for x, y in straight], dxfattribs=attrs
        )
        return
    lines = _paths(_thin(mask, ctx), ctx)
    moved = _align(lines, mask)
    links = Counter(frozenset((line[0], line[-1])) for line, _, _ in lines)
    count = 0
    for line, start, end in lines:
        ctx.check_cancelled()
        points = [moved.get((x, y), (x + 0.5, y + 0.5)) for x, y in line]
        closed = line[0] == line[-1]
        if not closed:
            _extend(points, mask, start, end)
        if (
            (closed or (start and end))
            and math.isclose(sx, sy, rel_tol=1e-10)
            and (circle := _circle(points[:-1] if closed else points, closed))
        ):
            (cx, cy), radius, angle, sweep = circle
            if closed:
                msp.add_circle(((cx - xmin) * sx, (ymax - cy) * sy), radius * sx, dxfattribs=attrs)
            else:
                msp.add_lwpolyline(
                    [
                        (
                            (cx - xmin + radius * math.cos(t)) * sx,
                            (ymax - cy - radius * math.sin(t)) * sy,
                            bulge,
                        )
                        for t, bulge in ((angle, -math.tan(sweep / 4)), (angle + sweep, 0.0))
                    ],
                    format="xyb",
                    dxfattribs=attrs,
                )
        else:
            simplified = _simplify(points)
            # Two branches around a tiny hole must not collapse onto the same chord.
            if len(simplified) == 2 and links[frozenset((line[0], line[-1]))] > 1:
                simplified = points
            if closed:
                simplified = simplified[:-1] if len(simplified) >= 4 else points[:-1]
            msp.add_lwpolyline(
                [((x - xmin) * sx, (ymax - y) * sy) for x, y in simplified],
                close=closed,
                dxfattribs=attrs,
            )
        count += 1
    if not count:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "未找到可连接的中心线，请检查图片或调整黑白阈值。"
        )
