"""Conservative line and arc fitting in pixel coordinates (Y up)."""

from __future__ import annotations

import math
from typing import Any

Point = tuple[int, int]
Vertex = tuple[float, float, float]
_QUARTER = math.tan(math.pi / 8)


def _rounded_box(w: float, h: float, r: float) -> list[Vertex]:
    vertices = [
        (r, 0, 0),
        (w - r, 0, _QUARTER),
        (w, r, 0),
        (w, h - r, _QUARTER),
        (w - r, h, 0),
        (r, h, _QUARTER),
        (0, h - r, 0),
        (0, r, _QUARTER),
    ]
    return [v for i, v in enumerate(vertices) if v[:2] != vertices[(i + 1) % 8][:2]]


def _ellipse(rx: float, ry: float) -> list[Vertex]:
    """Use circular arcs through each interval midpoint for DXF polyline compatibility."""
    count = 4 * max(4, math.ceil((max(rx, ry) * max(rx / ry, ry / rx)) ** (1 / 3)))

    def point(i: float) -> tuple[float, float]:
        t = i * math.tau / count
        return rx * (1 + math.cos(t)), ry * (1 + math.sin(t))

    result = []
    for i in range(count):
        x, y = point(i)
        u, v = point(i + 1)
        a, b = point(i + 0.5)
        cross = (u - a) * (y - b) - (v - b) * (x - a)
        angle = math.atan2(abs(cross), -((u - a) * (x - a) + (v - b) * (y - b)))
        result.append((x, y, math.tan(angle / 2)))
    return result


def _round_profile(points: Any, np: Any) -> tuple[float, list[Vertex]] | None:
    """Recognize complete circles, half discs, slots and rectangles with tangent fillets."""
    w, h = points.max(axis=0)
    if min(w, h) < 10:
        return None
    following = np.roll(points, -1, axis=0)
    runs = np.abs(following - points).sum(axis=1)
    # Reject even a one-pixel notch before trying a convex profile.
    if runs.sum() != 2 * (w + h):
        return None
    middle = (points + following) / 2
    samples = np.vstack((points, middle))
    radius = min(w, h) / 2
    center = np.array([w / 2, h / 2])
    offsets = np.abs(samples - center)
    if w == h and np.max(np.abs(np.hypot(*offsets.T) - radius)) <= 0.90:
        return float(radius), []
    if w != h and max(w, h) <= 4 * min(w, h) and radius >= 8:
        # Radial distance in pixels, not a relative error which grows with size.
        scale = np.hypot(*(offsets / center).T)
        if np.min(scale) > 0 and np.max(np.hypot(*offsets.T) * np.abs(1 - 1 / scale)) <= 0.92:
            return 0.0, _ellipse(w / 2, h / 2)
    longest = int(np.argmax(runs))
    if runs[longest] == max(w, h) == 2 * min(w, h):
        a, b = points[longest], following[longest]
        delta = np.delete(samples, len(points) + longest, axis=0) - middle[longest]
        if np.max(np.abs(np.hypot(*delta.T) - min(w, h))) <= 0.90:
            # The closing straight segment is the diameter.
            orientation = np.sign(np.linalg.det(np.array([b - a, center - a])))
            return 0.0, [(b[0], b[1], orientation), (a[0], a[1], 0.0)]
    x, y = points.T
    area = abs(x @ following[:, 1] - y @ following[:, 0]) / 2
    estimate = math.sqrt(max(0.0, (w * h - area) / (4 - math.pi)))
    if estimate < 4 or estimate > radius + 1:
        return None
    candidates = [min(radius, round(estimate)), min(radius, estimate)]
    if abs(estimate - radius) < 1:
        candidates.insert(0, radius)
    for r in candidates:
        delta = np.maximum(offsets - center + r, 0)
        if np.max(np.abs(np.hypot(*delta.T) - r)) <= 0.90:
            return 0.0, _rounded_box(w, h, r)
    return None


def _arc_bulge(chain: list[tuple[float, float]]) -> float:
    """Constrain the centre to the chord bisector, then verify each run and its midpoint."""
    x, y = chain[0]
    dx, dy = chain[-1][0] - x, chain[-1][1] - y
    chord = math.hypot(dx, dy)
    if chord < 8:
        return 0.0
    # Local coordinates relative to the chord midpoint.
    mx, my = x + dx / 2, y + dy / 2
    half = chord / 2
    rows = [(u - mx, v - my) for u, v in chain]
    heights = [(dx * v - dy * u) / chord for u, v in rows]
    if max(map(abs, heights)) < 1.5 or (min(heights) < -1 and max(heights) > 1):
        return 0.0
    offset = sum(
        h * (u * u + v * v - half * half) for h, (u, v) in zip(heights, rows, strict=True)
    ) / (2 * sum(h * h for h in heights))
    if abs(offset) < 0.12:
        offset = 0.0
    radius = math.hypot(half, offset)
    sign = 1 if sum(heights) < 0 else -1
    if sign * offset < 0:
        return 0.0
    cx, cy = mx - dy * offset / chord, my + dx * offset / chord
    last = chain[0]
    for u, v in chain[1:]:
        for a, b in ((u, v), ((u + last[0]) / 2, (v + last[1]) / 2)):
            if abs(math.hypot(a - cx, b - cy) - radius) > 0.89:
                return 0.0
        # Backtracking or a notch is not part of an arc.
        if (u - last[0]) * dx + (v - last[1]) * dy < 0:
            return 0.0
        last = u, v
    return sign * half / (radius + abs(offset))


def _stair_line(chain: list[Point]) -> tuple[float, float, float]:
    """Fit a line through the middle of each run along the dominant axis."""
    k = int(abs(chain[-1][0] - chain[0][0]) < abs(chain[-1][1] - chain[0][1]))
    mid = [
        ((p[k] + q[k]) / 2, p[1 - k])
        for p, q in zip(chain, chain[1:], strict=False)
        if p[k] != q[k]
    ]
    x = sum(u for u, _ in mid) / len(mid)
    y = sum(v for _, v in mid) / len(mid)
    variance = sum((u - x) ** 2 for u, _ in mid)
    if not variance:
        return 0.0, 0.0, 0.0
    slope = sum((u - x) * (v - y) for u, v in mid) / variance
    a, b = (1.0, -slope) if k else (-slope, 1.0)
    return a, b, y - slope * x


def _rotated_box(loop: list[Point], tips: list[int]) -> list[Vertex] | None:
    """Recover fractional corners when four straight flanks meet on short pixel flats."""
    chain = loop + loop
    sides = [
        chain[i + 1 : j + 1] for i, j in zip(tips, tips[1:] + [tips[0] + len(loop)], strict=True)
    ]
    if min(map(len, sides)) < 12:
        return None
    lines = [_stair_line(side) for side in sides]
    result = []
    for i, (a, b, c) in enumerate(lines):
        d, e, f = lines[i - 1]
        det = a * e - b * d
        if abs(det) < 0.8 or abs(a * d + b * e) > 0.025:
            return None
        if any(abs(a * x + b * y - c) > 0.5 * (abs(a) + abs(b)) + 0.08 for x, y in sides[i]):
            return None
        x, y = (c * e - b * f) / det, (a * f - c * d) / det
        u, v = loop[tips[i]]
        w, z = chain[tips[i] + 1]
        if (
            not min(u, w) - 0.75 <= x <= max(u, w) + 0.75
            or not min(v, z) - 0.75 <= y <= max(v, z) + 0.75
        ):
            return None
        # Keep the measured width and height. Only refine the coordinate along the flat.
        result.append((float(u) if u == w else x, float(v) if v == z else y, 0.0))
    return result


def _straight_polygon(loop: list[Point], breaks: set[int]) -> list[Vertex] | None:
    """Collapse short tip flats only when both flanks are long, straight staircases."""
    if not 4 <= len(breaks) <= 128:
        return None
    ends = sorted(breaks)
    ring = loop + loop[: ends[0] + 1]
    segments = [
        ring[i : j + 1] for i, j in zip(ends, ends[1:] + [ends[0] + len(loop)], strict=True)
    ]
    corners = [s[0] for s in segments]
    removed = set()
    for i, seg in enumerate(segments):
        after = (i + 1) % len(segments)
        left, right = segments[i - 1], segments[after]
        if len(seg) != 2 or min(len(left), len(right)) < 12 or math.dist(seg[0], seg[1]) > 2:
            continue
        a, b, c = _stair_line(left)
        d, e, f = _stair_line(right)
        det = a * e - b * d
        if abs(det) < 0.35:
            continue
        x, y = round((c * e - b * f) / det), round((a * f - c * d) / det)
        if max(math.dist((x, y), point) for point in seg) > 1.5:
            continue
        corners[i] = corners[after] = (x, y)
        removed.add(i)
    if not removed:
        return None
    result: list[Point] = []
    for i, seg in enumerate(segments):
        if i in removed:
            continue
        x, y = corners[i]
        u, v = corners[(i + 1) % len(corners)]
        dx, dy = u - x, v - y
        if 2 < len(seg) < 5:
            return None
        # Every original stair vertex must be within half a pixel cell of the fitted line.
        if any(2 * abs(dx * (q - y) - dy * (p - x)) > abs(dx) + abs(dy) for p, q in seg):
            return None
        result.append((x, y))
    if len(set(result)) != len(result) or len(result) < 3:
        return None
    for axis in (0, 1):
        if any(fn(p[axis] for p in result) != fn(p[axis] for p in loop) for fn in (min, max)):
            return None
    if _crosses(result):
        return None
    return [(x, y, 0.0) for x, y in result]


def _crosses(points: list[Point]) -> bool:
    """Reject any new crossing or contact between non-adjacent edges."""

    def side(a: Point, b: Point, p: Point) -> int:
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    edges = list(zip(points, points[1:] + points[:1], strict=True))
    for i, (a, b) in enumerate(edges):
        for c, d in edges[i + 2 :]:
            if d == a:
                continue
            if side(a, b, c) * side(a, b, d) > 0 or side(c, d, a) * side(c, d, b) > 0:
                continue
            if all(
                max(min(a[k], b[k]), min(c[k], d[k])) <= min(max(a[k], b[k]), max(c[k], d[k]))
                for k in (0, 1)
            ):
                return True
    return False


def _simplify(loop: list[Point], protected: set[Point], allow_arcs: bool = True) -> list[Vertex]:
    """Preserve contacts and long straight runs. Collapse only verified staircases."""
    n = len(loop)
    anchors = {0}
    turns = set()
    straight_ends: set[int] = set()
    tips: list[int] = []
    xs, ys = zip(*loop, strict=True)
    straight = max(8, 2 * math.sqrt(max(max(xs) - min(xs), max(ys) - min(ys))))
    for i, (x, y) in enumerate(loop):
        a, b, c = loop[i - 1], loop[(i + 1) % n], loop[(i + 2) % n]
        if (x, y) in protected:
            anchors.update(((i - 1) % n, i, (i + 1) % n))
        run = abs(x - b[0]) + abs(y - b[1])
        if run >= 8:
            straight_ends.update((i, (i + 1) % n))
        if run >= straight:
            anchors.update((i, (i + 1) % n))
        if (x - a[0]) * (c[0] - b[0]) < 0 or (y - a[1]) * (c[1] - b[1]) < 0:
            tips.append(i)
            incoming = abs(x - a[0]) + abs(y - a[1])
            outgoing = abs(b[0] - c[0]) + abs(b[1] - c[1])
            if incoming >= 8 and outgoing <= 2:
                turns.add(i)
            elif outgoing >= 8 and incoming <= 2:
                turns.add((i + 1) % n)
            else:
                turns.update((i, (i + 1) % n))
    if n >= 26 and protected.isdisjoint(loop):
        polygon = _straight_polygon(loop, turns | straight_ends)
        if polygon:
            return polygon
        if len(tips) == 4 and (box := _rotated_box(loop, tips)):
            return box
    if len(anchors) == 1:
        anchors.update(turns)
    if len(anchors) == 1:
        anchors.add(n // 2)
    ordered = sorted(anchors) + [n]
    path: list[tuple[float, float]] = [(x, y) for x, y in loop + [loop[0]]]
    pending = list(zip(ordered, ordered[1:], strict=False))
    budget = 32 * n
    bulges: dict[int, float] = {}
    while pending:
        start, end = pending.pop()
        if end - start <= 3:
            anchors.update(range(start + 1, end))
            continue
        budget -= end - start
        if budget < 0:
            return [(x, y, 0.0) for x, y in loop]
        if allow_arcs and end - start >= 12:
            bulge = _arc_bulge(path[start : end + 1])
            if bulge:
                bulges[start] = bulge
                continue
        internal = [i for i in range(start + 1, end) if i in turns]
        if internal:
            split = internal[len(internal) // 2]
        else:
            px, py = path[start]
            dx, dy = path[end][0] - px, path[end][1] - py
            deviations = [abs(dx * (v - py) - dy * (u - px)) for u, v in path[start + 1 : end]]
            peak = max(deviations)
            if 2 * peak <= abs(dx) + abs(dy) or (
                end - start >= 8 and peak <= 0.91 * math.hypot(dx, dy)
            ):
                continue
            split = start + 1 + deviations.index(peak)
            if end - start >= 12:
                # Pick a low-noise split on the stair edge rather than its outer corner.
                split = (start + end) // 2
                a, b = loop[split - 1], loop[split]
                path[split] = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        anchors.add(split)
        pending.extend(((start, split), (split, end)))
    return [(*path[i], bulges.get(i, 0.0)) for i in sorted(anchors)]


def write_profile(
    msp: Any, loop: list[Point], sx: float, sy: float, protected: set[Point], np: Any
) -> None:
    attrs = {"layer": "CUT"}
    raw: list[Vertex] = [(x, y, 0.0) for x, y in loop]
    shape = None
    if len(loop) >= 16 and math.isclose(sx, sy, rel_tol=1e-10) and protected.isdisjoint(loop):
        xy = np.asarray(loop, dtype=float)
        x0, y0 = xy.min(axis=0)
        shape = _round_profile(xy - (x0, y0), np)
        if shape is not None:
            radius, vertices = shape
            if radius:
                msp.add_circle(
                    ((x0 + radius) * sx, (y0 + radius) * sy), radius * sx, dxfattribs=attrs
                )
                return
            raw = [(x0 + x, y0 + y, b) for x, y, b in vertices]
    if shape is None and len(loop) >= 12:
        simplified = _simplify(loop, protected, math.isclose(sx, sy, rel_tol=1e-10))
        if len(simplified) >= 3:
            raw = simplified
    msp.add_lwpolyline(
        [(x * sx, y * sy, b) for x, y, b in raw], format="xyb", close=True, dxfattribs=attrs
    )
