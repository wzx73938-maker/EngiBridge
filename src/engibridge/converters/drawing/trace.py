"""Trace foreground contours or single-stroke centerlines in millimetres."""

from __future__ import annotations

import importlib
import math
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.drawing.trace_geometry import write_profile
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

_Point = tuple[int, int]


def _contours(mask: Any, ctx: ConversionContext) -> list[list[_Point]]:
    """Merge straight runs before linking directed edges. Foreground stays on the right."""
    np = importlib.import_module("numpy")
    edges: dict[_Point, list[_Point]] = {}
    for vertical, grid in ((False, mask), (True, mask.T)):
        padded = np.pad(grid.astype(np.int8), ((1, 1), (0, 0)))
        for y in range(len(padded) - 1):
            if y % 256 == 0:
                ctx.check_cancelled()
            row = padded[y + 1] - padded[y]
            cuts = np.flatnonzero(np.diff(row, prepend=0, append=0)).tolist()
            for a, b in zip(cuts, cuts[1:], strict=False):
                if not row[a]:
                    continue
                p, q = ((y, a), (y, b)) if vertical else ((a, y), (b, y))
                if (row[a] < 0) != vertical:
                    p, q = q, p
                edges.setdefault(p, []).append(q)
                if len(edges) > 250_000:
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, "轮廓节点过多，请先降噪或调整黑白阈值。"
                    )
    loops: list[list[_Point]] = []
    for start in tuple(edges):
        while start in edges:
            path = [start]
            seen = {start: 0}
            while path:
                p = path[-1]
                choices = edges[p]
                if len(choices) == 2 and len(path) > 1:
                    # At diagonal contact prefer the right turn. Split any revisited vertex.
                    dx, dy = p[0] - path[-2][0], p[1] - path[-2][1]
                    u, v = choices
                    if dx * (u[1] - v[1]) > dy * (u[0] - v[0]):
                        choices.reverse()
                q = choices.pop()
                if not choices:
                    del edges[p]
                if q in seen:
                    loop = path[seen[q] :]
                    loops.append(loop)
                    if len(loops) > 20_000:
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED, "独立轮廓过多，请先降噪或调整黑白阈值。"
                        )
                    del path[seen[q] :]
                    for point in loop:
                        del seen[point]
                    if not path:
                        break
                seen[q] = len(path)
                path.append(q)
    return loops


class _Trace(BaseConverter):
    target: ClassVar[str] = "@drawing"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf", "py:numpy")
    loss_note: ClassVar[str] = (
        "线稿可选择中心线，实体边界可补偿切缝。请核对尺寸、孔洞与路径，避免重复补偿。"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        from PIL import Image, ImageOps

        np = importlib.import_module("numpy")
        ezdxf = importlib.import_module("ezdxf")
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "找不到源图片。")
        try:
            raw = ctx.options.get("trace_width_mm")
            width = None if raw in (None, "") else float(raw)
            threshold = float(ctx.options.get("trace_threshold", 128))
            invert = ctx.options.get("trace_invert", False)
            if width is not None and not 0.001 <= width <= 1_000_000:
                raise ValueError
            if (
                not threshold.is_integer()
                or not 1 <= threshold <= 254
                or not isinstance(invert, bool)
            ):
                raise ValueError
        except (TypeError, ValueError, OverflowError) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "轮廓宽度应为 0.001～1000000 mm，黑白阈值应为 1～254 的整数。",
            ) from exc

        mode = ctx.options.get("trace_mode", "smooth")
        if mode not in ("smooth", "pixel", "centerline"):
            raise EngiBridgeError(
                ErrorCode.INVALID_REQUEST, "请选择平滑圆弧、像素原边或中心线模式。"
            )
        try:
            raw_kerf = ctx.options.get("trace_kerf_mm")
            kerf = 0.0 if raw_kerf in (None, "") else float(raw_kerf)
            if isinstance(raw_kerf, bool) or not 0 <= kerf <= 1_000_000:
                raise ValueError
        except (ValueError, TypeError, OverflowError) as exc:
            raise EngiBridgeError(
                ErrorCode.INVALID_REQUEST, "切缝宽度应为 0～1000000 mm。"
            ) from exc
        if mode == "centerline" and kerf:
            raise EngiBridgeError(
                ErrorCode.INVALID_REQUEST, "中心线模式不支持切缝补偿，请将切缝宽度设为 0。"
            )
        ctx.check_cancelled()
        ctx.report(0.1, "读取图片并识别前景")
        try:
            with Image.open(src.path) as image:
                if image.width * image.height > 25_000_000 or max(image.size) > 100_000:
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        "图片过大，请裁剪至 2500 万像素以内，单边不超过 10 万像素。",
                    )
                if getattr(image, "n_frames", 1) != 1:
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, "多页或动画图片请拆成单张后再提取轮廓。"
                    )
                dpi_x, dpi_y = image.info.get("dpi", (96, 96))
                if image.getexif().get(274, 1) in (5, 6, 7, 8):
                    dpi_x, dpi_y = dpi_y, dpi_x
                if not all(math.isfinite(d) and d > 1 for d in (dpi_x, dpi_y)):
                    dpi_x = dpi_y = 96
                upright = ImageOps.exif_transpose(image)
                if upright.mode.startswith("I;16"):
                    # Pillow's direct conversion clips all samples above 255 to white.
                    pixels = np.asarray(upright)
                    threshold *= 256
                else:
                    rgba = upright.convert("RGBA")
                    gray = Image.new("L", rgba.size, 0 if invert else 255)
                    gray.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
                    pixels = np.asarray(gray)
                mask = pixels >= threshold if invert else pixels < threshold
                if upright.mode.startswith("I;16") and "transparency" in image.info:
                    mask &= pixels != image.info["transparency"]
        except (OSError, ValueError, TypeError, Image.DecompressionBombError) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "图片解码失败，请检查文件是否完整。", details=str(exc)
            ) from exc
        if not mask.any() or mask.all():
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "未找到明暗分界，请调整黑白阈值或前景颜色。"
            )
        xs = np.flatnonzero(mask.any(axis=0))
        xmin, xmax = int(xs[0]), int(xs[-1]) + 1
        ymax = int(np.flatnonzero(mask.any(axis=1))[-1]) + 1
        sx = width / (xmax - xmin) if width is not None else 25.4 / dpi_x
        sy = sx if width is not None else 25.4 / dpi_y
        doc = ezdxf.new("R2010", units=4)
        doc.layers.add("CUT", color=7)
        msp = doc.modelspace()
        if mode == "centerline":
            from engibridge.converters.drawing.centerline import write_centerlines

            ctx.report(0.35, "提取笔画中心线")
            write_centerlines(msp, mask, xmin, ymax, sx, sy, ctx)
            ctx.report(1.0, f"已生成 {len(msp)} 条中心线路径")
            return Artifact.memory(
                self.target, doc, source_format=self.source, entity_count=len(msp)
            )

        ctx.report(0.35, "追踪外轮廓和孔洞")
        loops = _contours(mask, ctx)
        ctx.report(0.75, "生成毫米闭合轮廓")
        protected: set[_Point] = set()
        if mode == "smooth":
            seen: set[_Point] = set()
            for contour in loops:
                for x, y in contour:
                    point = (x - xmin, ymax - y)
                    if point in seen:
                        protected.add(point)
                    seen.add(point)
        for i, loop in enumerate(loops):
            if i % 128 == 0:
                ctx.check_cancelled()
            if mode == "smooth":
                write_profile(msp, [(x - xmin, ymax - y) for x, y in loop], sx, sy, protected, np)
                continue
            msp.add_lwpolyline(
                [((x - xmin) * sx, (ymax - y) * sy) for x, y in loop],
                close=True,
                dxfattribs={"layer": "CUT"},
            )
        if kerf:
            from engibridge.converters.drawing.kerf import compensate_kerf

            ctx.report(0.90, "补偿切缝并检查轮廓与孔洞")
            compensate_kerf(msp, kerf, ctx)
        ctx.report(1.0, f"已生成 {len(loops)} 条闭合轮廓")
        return Artifact.memory(self.target, doc, source_format=self.source, entity_count=len(loops))


@register
class PngTrace(_Trace):
    id: ClassVar[str] = "drawing.png_trace"
    source: ClassVar[str] = "png"


@register
class JpgTrace(_Trace):
    id: ClassVar[str] = "drawing.jpg_trace"
    source: ClassVar[str] = "jpg"


@register
class TiffTrace(_Trace):
    id: ClassVar[str] = "drawing.tiff_trace"
    source: ClassVar[str] = "tiff"
