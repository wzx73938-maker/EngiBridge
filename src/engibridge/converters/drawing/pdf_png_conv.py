"""PDF and PNG 2D engineering drawing renderers and PDF vector extractor."""

from __future__ import annotations

import importlib
import re
import zlib
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.drawing.dxf_svg_conv import (
    cjk_drawing_font_context,
    create_white_paper_render_context,
    override_white_paper_contrast,
    white_paper_drawing_config,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _render_drawing_matplotlib(
    doc: Any,
    out_path_str: str,
    *,
    fmt: str,
    dpi: int = 300,
) -> None:
    matplotlib: Any = importlib.import_module("matplotlib")
    matplotlib.use("Agg")
    plt: Any = importlib.import_module("matplotlib.pyplot")
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["pdf.fonttype"] = 42
    drawing_mod: Any = importlib.import_module("ezdxf.addons.drawing")
    mpl_mod: Any = importlib.import_module("ezdxf.addons.drawing.matplotlib")
    Frontend = drawing_mod.Frontend
    MatplotlibBackend = mpl_mod.MatplotlibBackend

    fig = plt.figure(facecolor="#ffffff")
    try:
        ax = fig.add_axes((0.0, 0.0, 1.0, 1.0))
        ax.set_facecolor("#ffffff")
        with cjk_drawing_font_context(doc):
            render_ctx = create_white_paper_render_context(doc)
            backend = MatplotlibBackend(ax, adjust_figure=False)
            frontend = Frontend(render_ctx, backend, config=white_paper_drawing_config())
            frontend.push_property_override_function(override_white_paper_contrast)
            frontend.draw_layout(doc.modelspace(), finalize=True)

        ax.autoscale(True)
        ax.relim()
        ax.autoscale_view()
        minx, maxx = ax.get_xlim()
        miny, maxy = ax.get_ylim()
        x_lo, x_hi = (minx, maxx) if minx <= maxx else (maxx, minx)
        y_lo, y_hi = (miny, maxy) if miny <= maxy else (maxy, miny)
        data_w = x_hi - x_lo
        data_h = y_hi - y_lo

        if data_w > 1e-9 or data_h > 1e-9:
            span = max(data_w, data_h)
            pad = span * 0.06
            x0, x1 = x_lo - pad, x_hi + pad
            y0, y1 = y_lo - pad, y_hi + pad
            padded_w = x1 - x0
            padded_h = y1 - y0

            # Keep aspect ratio strictly 1:1 while bounding extreme skinny figures safely
            max_inches = 10.0
            min_ratio = 1.0 / 12.0
            if padded_w >= padded_h:
                ratio = padded_h / padded_w
                if ratio < min_ratio:
                    target_h = padded_w * min_ratio
                    extra = (target_h - padded_h) / 2.0
                    y0 -= extra
                    y1 += extra
                    padded_h = target_h
                fig_w = max_inches
                fig_h = max_inches * (padded_h / padded_w)
            else:
                ratio = padded_w / padded_h
                if ratio < min_ratio:
                    target_w = padded_h * min_ratio
                    extra = (target_w - padded_w) / 2.0
                    x0 -= extra
                    x1 += extra
                    padded_w = target_w
                fig_h = max_inches
                fig_w = max_inches * (padded_w / padded_h)

            ax.set_xlim(x0, x1)
            ax.set_ylim(y0, y1)
            fig.set_size_inches(fig_w, fig_h, forward=True)

        ax.set_aspect("equal", adjustable="box")
        ax.axis("off")
        fig.savefig(out_path_str, format=fmt, dpi=dpi, facecolor="#ffffff")
    finally:
        plt.close(fig)


_MM_PER_POINT = 25.4 / 72


def _sample_cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 8,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = (u**3) * p0[0] + 3.0 * (u**2) * t * p1[0] + 3.0 * u * (t**2) * p2[0] + (t**3) * p3[0]
        y = (u**3) * p0[1] + 3.0 * (u**2) * t * p1[1] + 3.0 * u * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


@register
class PdfWriteConverter(BaseConverter):
    id: ClassVar[str] = "drawing.pdf_write"
    source: ClassVar[str] = "@drawing"
    target: ClassVar[str] = "pdf"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf", "py:matplotlib")
    loss_note: ClassVar[str] = "图层编辑属性在 PDF 中展平为矢量路径"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间二维图纸对象。")
        ctx.check_cancelled()
        out_path = ctx.output_path(".pdf")
        ctx.report(0.2, "正在将图纸渲染为矢量 PDF")
        try:
            _render_drawing_matplotlib(src.payload, str(out_path), fmt="pdf", dpi=300)
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "导出 PDF 工程图纸失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "PDF 出图完成")
        return Artifact.file(self.target, out_path)


@register
class PngWriteConverter(BaseConverter):
    id: ClassVar[str] = "drawing.png_write"
    source: ClassVar[str] = "@drawing"
    target: ClassVar[str] = "png"
    fidelity: ClassVar[Fidelity] = Fidelity.RASTERIZE
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf", "py:matplotlib")
    loss_note: ClassVar[str] = "按画布缩放为位图预览，不能据此反推实物尺寸"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间二维图纸对象。")
        ctx.check_cancelled()
        dpi = ctx.options.get("dpi", 300)
        if not isinstance(dpi, int) or not 1 <= dpi <= 600:
            raise EngiBridgeError(
                ErrorCode.INVALID_REQUEST, "图纸预览分辨率须为 1～600 DPI 的整数。"
            )
        out_path = ctx.output_path(".png")
        ctx.report(0.2, "正在将图纸栅格化为 PNG 预览图")
        try:
            _render_drawing_matplotlib(src.payload, str(out_path), fmt="png", dpi=dpi)
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "导出 PNG 预览图失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "PNG 渲染完成")
        return Artifact.file(self.target, out_path)


@register
class PdfReadConverter(BaseConverter):
    id: ClassVar[str] = "drawing.pdf_read"
    source: ClassVar[str] = "pdf"
    target: ClassVar[str] = "@drawing"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    requires: ClassVar[tuple[str, ...]] = ("py:fitz", "py:ezdxf")
    loss_note: ClassVar[str] = "按纸面毫米提取矢量路径，不含文字和位图，需按出图比例校核实际尺寸。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ezdxf: Any = importlib.import_module("ezdxf")
        fitz: Any = importlib.import_module("pymupdf")

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 PDF 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.15, "读取 PDF 矢量图形中")

        doc = ezdxf.new("R2010")
        doc.units = 4  # Paper millimetres, not model-space scale.
        msp = doc.modelspace()
        entity_count = 0

        try:
            pdf_doc = fitz.open(str(src.path))
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法打开 PDF 文件，文件可能已损坏或受密码保护。",
                hint="请确认 PDF 文件未加密且可正常打开。",
                details=str(exc),
            ) from exc

        try:
            baseline: float | None = None
            for page in pdf_doc:
                ctx.check_cancelled()
                # MuPDF reports unrotated coordinates. Transform before flipping the Y axis.
                drawings = page.get_drawings()
                if not drawings:
                    continue
                transform = page.rotation_matrix * fitz.Matrix(_MM_PER_POINT, -_MM_PER_POINT)
                if baseline is None:
                    baseline = page.rect.height * _MM_PER_POINT
                else:
                    baseline -= (page.rect.height + 20.0) * _MM_PER_POINT
                for drawing in drawings:
                    for item in drawing.get("items", ()):
                        kind = item[0]
                        if kind == "re":
                            r = item[1]
                            raw = (r.tl, r.tr, r.br, r.bl)
                        elif kind == "qu":
                            q = item[1]
                            raw = (q.ul, q.ur, q.lr, q.ll)
                        elif kind in ("l", "c"):
                            raw = item[1:]
                        else:
                            continue
                        pts = [(p.x, p.y + baseline) for p in (pt * transform for pt in raw)]
                        if kind == "l":
                            msp.add_line(*pts)
                        elif kind == "c":
                            # One clamped cubic span has exactly the PDF Bezier control polygon.
                            msp.add_open_spline([(x, y, 0.0) for x, y in pts], degree=3)
                        else:
                            msp.add_lwpolyline(pts, close=True)
                        entity_count += 1
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "从 PDF 提取矢量路径失败。",
                details=str(exc),
            ) from exc
        finally:
            pdf_doc.close()

        if entity_count == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "未检测到可提取的矢量图形。",
                hint="扫描版或纯位图 PDF 不包含矢量路径，无法直接转换为 DXF。",
            )

        ctx.report(1.0, "PDF 矢量提取完成")
        return Artifact.memory(
            self.target,
            doc,
            source_format=self.source,
            entity_count=entity_count,
        )


_PDF_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\n?endstream", re.DOTALL)
_PDF_TOKEN_RE = re.compile(rb"%[^\r\n]*|/[A-Za-z0-9_.+-]+|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z*'\"]+")
_PAINT_OPS: frozenset[str] = frozenset({"S", "s", "f", "F", "f*", "B", "B*", "b", "b*"})


def _mat_mul(
    m1: tuple[float, float, float, float, float, float],
    m2: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _apply_ctm(
    ctm: tuple[float, float, float, float, float, float],
    x: float,
    y: float,
) -> tuple[float, float]:
    a, b, c, d, e, f = ctm
    return (a * x + c * y + e, b * x + d * y + f)


def _extract_pdf_streams(raw: bytes) -> list[bytes]:
    streams: list[bytes] = []
    for match in _PDF_STREAM_RE.finditer(raw):
        body = match.group(1)
        header_window = raw[max(0, match.start() - 256) : match.start()]
        if b"/FlateDecode" in header_window:
            try:
                body = zlib.decompress(body)
            except zlib.error:
                try:
                    body = zlib.decompress(body.strip())
                except zlib.error:
                    continue
        elif b"/DCTDecode" in header_window or b"/JPXDecode" in header_window:
            continue
        # Only keep plausible PDF graphics content streams
        if any(op in body for op in (b" m", b"\nm", b" l", b"\nl", b" re", b"\nre", b" c", b"\nc")):
            streams.append(body)
    return streams


def _emit_subpaths_to_msp(
    msp: Any,
    subpaths: list[tuple[list[tuple[float, float]], bool]],
    *,
    force_close: bool,
) -> int:
    added = 0
    for pts, closed in subpaths:
        if len(pts) < 2:
            continue
        is_closed = closed or force_close
        if len(pts) == 2 and not is_closed:
            if abs(pts[0][0] - pts[1][0]) > 1e-9 or abs(pts[0][1] - pts[1][1]) > 1e-9:
                msp.add_line(pts[0], pts[1])
                added += 1
        else:
            msp.add_lwpolyline(pts, close=is_closed)
            added += 1
    return added


@register
class PdfBuiltinReadConverter(BaseConverter):
    """Zero-dependency offline PDF vector extractor using Python stdlib zlib + ezdxf."""

    id: ClassVar[str] = "drawing.pdf_builtin_read"
    source: ClassVar[str] = "pdf"
    target: ClassVar[str] = "@drawing"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    cost_bias: ClassVar[float] = 1.5
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf",)
    loss_note: ClassVar[str] = (
        "使用内置纯离线 PDF 矢量解析器提取线段/矩形/曲线重建 DXF（免装 AutoCAD 与 PyMuPDF）"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ezdxf: Any = importlib.import_module("ezdxf")
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 PDF 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.15, "正在离线解析 PDF 矢量内容流")

        try:
            raw = src.path.read_bytes()
        except OSError as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "读取 PDF 文件失败。",
                details=str(exc),
            ) from exc

        if not raw.startswith(b"%PDF-"):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "源文件不是有效的 PDF 文档。",
                hint="请确认文件未损坏且为标准 PDF 格式。",
            )
        if b"/Encrypt" in raw[:8192] or b"/Encrypt" in raw[-8192:]:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "该 PDF 文件受密码或权限加密，无法直接离线提取矢量图形。",
                hint="请先解除 PDF 加密保护，或直接导出为 .DXF/.SVG 后拖入转换。",
            )

        streams = _extract_pdf_streams(raw)
        doc = ezdxf.new("R2010")
        doc.units = 4  # Paper millimetres, not model-space scale.
        msp = doc.modelspace()
        entity_count = 0

        for stream in streams:
            ctx.check_cancelled()
            ctm: tuple[float, float, float, float, float, float] = (
                _MM_PER_POINT,
                0.0,
                0.0,
                _MM_PER_POINT,
                0.0,
                0.0,
            )
            ctm_stack: list[tuple[float, float, float, float, float, float]] = []
            nums: list[float] = []
            subpaths: list[tuple[list[tuple[float, float]], bool]] = []
            cur_pts: list[tuple[float, float]] = []
            cur_pos: tuple[float, float] | None = None

            for tok_bytes in _PDF_TOKEN_RE.findall(stream):
                if tok_bytes.startswith((b"%", b"/")):
                    continue
                tok = tok_bytes.decode("latin-1", errors="ignore")
                try:
                    nums.append(float(tok))
                    continue
                except ValueError:
                    pass

                if tok == "q":
                    ctm_stack.append(ctm)
                elif tok == "Q":
                    if ctm_stack:
                        ctm = ctm_stack.pop()
                elif tok == "cm" and len(nums) >= 6:
                    a, b, c, d, e, f = nums[-6:]
                    ctm = _mat_mul((a, b, c, d, e, f), ctm)
                elif tok == "m" and len(nums) >= 2:
                    if cur_pts:
                        subpaths.append((cur_pts, False))
                    pt = _apply_ctm(ctm, nums[-2], nums[-1])
                    cur_pts = [pt]
                    cur_pos = pt
                elif tok == "l" and len(nums) >= 2:
                    pt = _apply_ctm(ctm, nums[-2], nums[-1])
                    if not cur_pts and cur_pos is not None:
                        cur_pts = [cur_pos]
                    cur_pts.append(pt)
                    cur_pos = pt
                elif tok == "c" and len(nums) >= 6 and cur_pos is not None:
                    p1 = _apply_ctm(ctm, nums[-6], nums[-5])
                    p2 = _apply_ctm(ctm, nums[-4], nums[-3])
                    p3 = _apply_ctm(ctm, nums[-2], nums[-1])
                    sampled = _sample_cubic_bezier(cur_pos, p1, p2, p3, steps=10)
                    if not cur_pts:
                        cur_pts = [cur_pos]
                    cur_pts.extend(sampled[1:])
                    cur_pos = p3
                elif tok == "v" and len(nums) >= 4 and cur_pos is not None:
                    p2 = _apply_ctm(ctm, nums[-4], nums[-3])
                    p3 = _apply_ctm(ctm, nums[-2], nums[-1])
                    sampled = _sample_cubic_bezier(cur_pos, cur_pos, p2, p3, steps=10)
                    if not cur_pts:
                        cur_pts = [cur_pos]
                    cur_pts.extend(sampled[1:])
                    cur_pos = p3
                elif tok == "y" and len(nums) >= 4 and cur_pos is not None:
                    p1 = _apply_ctm(ctm, nums[-4], nums[-3])
                    p3 = _apply_ctm(ctm, nums[-2], nums[-1])
                    sampled = _sample_cubic_bezier(cur_pos, p1, p3, p3, steps=10)
                    if not cur_pts:
                        cur_pts = [cur_pos]
                    cur_pts.extend(sampled[1:])
                    cur_pos = p3
                elif tok == "re" and len(nums) >= 4:
                    if cur_pts:
                        subpaths.append((cur_pts, False))
                        cur_pts = []
                    rx, ry, rw, rh = nums[-4:]
                    rect_pts = [
                        _apply_ctm(ctm, rx, ry),
                        _apply_ctm(ctm, rx + rw, ry),
                        _apply_ctm(ctm, rx + rw, ry + rh),
                        _apply_ctm(ctm, rx, ry + rh),
                    ]
                    subpaths.append((rect_pts, True))
                    cur_pos = rect_pts[0]
                elif tok == "h":
                    if cur_pts:
                        subpaths.append((cur_pts, True))
                        cur_pts = []
                elif tok in _PAINT_OPS:
                    if cur_pts:
                        subpaths.append((cur_pts, False))
                        cur_pts = []
                    entity_count += _emit_subpaths_to_msp(
                        msp,
                        subpaths,
                        force_close=tok in ("s", "b", "b*"),
                    )
                    subpaths.clear()
                    cur_pos = None
                elif tok == "n":
                    # Clipping-only path (no paint): discard so page clip rects aren't emitted
                    cur_pts = []
                    subpaths.clear()
                    cur_pos = None
                nums.clear()

        if entity_count == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "未检测到可离线提取的 PDF 矢量图形。",
                hint=(
                    "扫描版或纯位图 PDF 不包含矢量路径，无法直接转换为 DXF；"
                    "请使用矢量 PDF 或原始 DXF 图纸。"
                ),
            )

        ctx.report(1.0, f"离线 PDF 矢量提取完成（共 {entity_count} 个图元）")
        return Artifact.memory(
            self.target,
            doc,
            source_format=self.source,
            entity_count=entity_count,
        )
