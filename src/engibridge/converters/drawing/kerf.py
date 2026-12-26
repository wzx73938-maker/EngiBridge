"""Offset closed image contours in millimetres without merging cuts or losing holes."""

from __future__ import annotations

import importlib
import math
from typing import Any

from engibridge.converters.base import ConversionContext
from engibridge.converters.drawing.trace_geometry import Vertex
from engibridge.core.errors import EngiBridgeError, ErrorCode

_TOL = 0.00025  # millimetres of chord error when checking curved paths
_MAX_NODES = 1_000_000
_COMPLEX = "切缝补偿计算量过大，请缩小轮廓尺寸或简化图形。"
_TOO_WIDE = "切缝补偿会吞掉孔洞、窄槽或圆角，请减小切缝宽度或放大图形。"
_OVERLAP = "切缝补偿前后存在相交、接触或重叠的轮廓，请检查间距和切缝宽度。"


def _segments(radius: float, angle: float) -> int:
    # r * (1 - cos(angle / 2)) <= r * angle**2 / 8
    count = abs(angle) * math.sqrt(radius / (8 * _TOL))
    if not math.isfinite(count) or count > min(_MAX_NODES, 131072):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _COMPLEX)
    return max(4, math.ceil(count))


def _circle(geo: Any, entity: Any, radius: float) -> Any:
    if radius <= 0:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _TOO_WIDE)
    count = _segments(radius, math.tau)
    return geo.Point(*entity.dxf.center.vec2).buffer(radius, quad_segs=max(4, math.ceil(count / 4)))


def _polygon(geo: Any, vertices: list[Vertex]) -> Any:
    """Sample bulges from their exact circular geometry, not cubic Bezier proxies."""
    points = []
    for i, (x, y, bulge) in enumerate(vertices):
        points.append((x, y))
        if not bulge:
            continue
        u, v, _ = vertices[(i + 1) % len(vertices)]
        dx, dy = u - x, v - y
        scale = (1 - bulge**2) / (4 * bulge)
        cx, cy = x + dx / 2 - dy * scale, y + dy / 2 + dx * scale
        radius = math.hypot(x - cx, y - cy)
        start = math.atan2(y - cy, x - cx)
        angle = 4 * math.atan(bulge)
        count = _segments(radius, angle)
        if len(points) + count > _MAX_NODES:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _COMPLEX)
        for j in range(1, count):
            t = start + angle * j / count
            points.append((cx + radius * math.cos(t), cy + radius * math.sin(t)))
    return geo.Polygon(points)


def _nesting(geo: Any, loops: list[Any], ctx: ConversionContext) -> list[tuple[int, int]]:
    """Reject touching boundaries and record both depth and immediate parent."""
    tree = geo.STRtree(loops)
    result = []
    for i, shape in enumerate(loops):
        ctx.check_cancelled()
        if shape.is_empty or not shape.is_valid or not shape.area:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _OVERLAP)
        parents = []
        for j in tree.query(shape, predicate="dwithin", distance=2 * _TOL):
            if i == j or loops[j].area < shape.area:
                continue
            other = loops[j]
            if shape.exterior.dwithin(other.exterior, 2 * _TOL):
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _OVERLAP)
            if other.contains(shape):
                parents.append(int(j))
        result.append((len(parents), min(parents, key=lambda k: loops[k].area, default=-1)))
    return result


def _tangent_offset(vertices: list[Vertex], shift: float) -> list[Vertex] | None:
    """Keep exact DXF bulges on tangent line/arc chains such as rounded boxes."""
    result = []
    for i, (x, y, b) in enumerate(vertices):
        x0, y0, b0 = vertices[i - 1]
        x1, y1, _ = vertices[(i + 1) % len(vertices)]
        prev = math.atan2(y - y0, x - x0) + 2 * math.atan(b0)
        tangent = math.atan2(y1 - y, x1 - x) - 2 * math.atan(b)
        if abs(math.remainder(prev - tangent, math.tau)) > 1e-9:
            return None
        if b:
            radius = math.hypot(x1 - x, y1 - y) * (1 + b**2) / (4 * abs(b))
            if radius + (shift if b > 0 else -shift) <= 0:
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _TOO_WIDE)
        result.append((x + shift * math.sin(tangent), y - shift * math.cos(tangent), b))
    return result


def _semicircle(vertices: list[Vertex], delta: float) -> list[Vertex]:
    """Intersect the offset diameter with its concentric offset arc."""
    (x, y, sign), (u, v, _) = sorted(vertices, key=lambda p: -abs(p[2]))
    radius = math.hypot(u - x, v - y) / 2
    height = radius + 2 * delta
    if height <= 0:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _TOO_WIDE)
    half = math.sqrt(radius * height)
    dx, dy = (u - x) / (2 * radius), (v - y) / (2 * radius)
    mx = (x + u) / 2 - sign * dy * delta
    my = (y + v) / 2 + sign * dx * delta
    return [
        (mx - dx * half, my - dy * half, sign * height / half),
        (mx + dx * half, my + dy * half, 0),
    ]


def _offset(geo: Any, entity: Any, shape: Any, delta: float) -> tuple[Any, list[Vertex] | float]:
    if entity.dxftype() == "CIRCLE":
        radius = float(entity.dxf.radius) + delta
        return _circle(geo, entity, radius), radius
    if entity.has_arc:
        vertices = entity.get_points("xyb")
        arc: list[Vertex] | None
        if len(vertices) == 2 and sorted(abs(v[2]) for v in vertices) == [0, 1]:
            arc = _semicircle(vertices, delta)
        else:
            arc = _tangent_offset(vertices, delta if shape.exterior.is_ccw else -delta)
        if arc is not None:
            return _polygon(geo, arc), arc

    shifted = shape.buffer(delta, join_style="mitre")
    if shifted.is_empty or shifted.geom_type != "Polygon" or shifted.interiors:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _TOO_WIDE)
    # A slot can disappear without changing loop count. Reverse the offset and
    # reject irreversible changes above floating point noise.
    restored = shifted.buffer(-delta, join_style="mitre")
    if shape.symmetric_difference(restored).area > max(1e-10, shape.length * 1e-9):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _TOO_WIDE)
    coords = list(shifted.exterior.coords)[:-1]
    if shifted.exterior.is_ccw != shape.exterior.is_ccw:
        coords.reverse()
    return shifted, [(x, y, 0.0) for x, y in coords]


def compensate_kerf(msp: Any, kerf_mm: float, ctx: ConversionContext) -> None:
    """Apply half the measured kerf on the waste side. Validate all paths before writing."""
    try:
        geo = importlib.import_module("shapely")
    except ImportError as exc:
        raise EngiBridgeError(
            ErrorCode.ENGINE_MISSING, "切缝补偿需要 Shapely，请安装绘图依赖或关闭补偿。"
        ) from exc
    entities = [e for e in msp if e.dxf.layer == "CUT"]
    loops = []
    offsets = []
    outputs = []
    count = 0
    try:
        for entity in entities:
            ctx.check_cancelled()
            if entity.dxftype() == "CIRCLE":
                shape = _circle(geo, entity, float(entity.dxf.radius))
            elif entity.dxftype() == "LWPOLYLINE" and entity.closed:
                shape = _polygon(geo, entity.get_points("xyb"))
            else:
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "切缝补偿只支持闭合轮廓。")
            count += len(shape.exterior.coords)
            if count > _MAX_NODES:
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _COMPLEX)
            loops.append(shape)
        nesting = _nesting(geo, loops, ctx)
        count = 0
        for entity, shape, (depth, _) in zip(entities, loops, nesting, strict=True):
            ctx.check_cancelled()
            shift = kerf_mm / 2 if depth % 2 == 0 else -kerf_mm / 2
            shifted, output = _offset(geo, entity, shape, shift)
            count += len(shifted.exterior.coords)
            if count > _MAX_NODES:
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _COMPLEX)
            offsets.append(shifted)
            outputs.append(output)
        if _nesting(geo, offsets, ctx) != nesting:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _OVERLAP)
    except (geo.errors.GEOSException, ValueError, OverflowError) as exc:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, _OVERLAP, details=str(exc)) from exc

    for entity, output in zip(entities, outputs, strict=True):
        if isinstance(output, float):
            entity.dxf.radius = output
        else:
            entity.set_points(output, format="xyb")
