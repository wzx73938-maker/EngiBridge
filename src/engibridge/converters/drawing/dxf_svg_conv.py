"""DXF and SVG 2D drawing converters on the @drawing hub."""

from __future__ import annotations

import importlib
import itertools
import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

_NUM_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_PATH_TOKEN_RE = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TRANSFORM_RE = re.compile(r"([A-Za-z]+)\s*\(([^)]*)\)")
_MTEXT_INLINE_FONT_RE = re.compile(r"(\\[fF])([^|;]+)(\|[^;]*|)(;)")
_CJK_FONT_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("simhei.ttf", "SimHei"),
    ("msyh.ttc", "Microsoft YaHei"),
    ("simsun.ttc", "SimSun"),
    ("simkai.ttf", "KaiTi"),
    ("NotoSansCJK-Regular.ttc", "Noto Sans CJK SC"),
)
_CJK_FONT_TOKENS: tuple[str, ...] = (
    "simhei",
    "msyh",
    "simsun",
    "simkai",
    "fangsong",
    "noto",
    "yahei",
    "cjk",
    "kaiti",
    "heiti",
    "songti",
)
_SVG_NON_RENDER_TAGS: frozenset[str] = frozenset(
    {
        "defs",
        "clippath",
        "mask",
        "symbol",
        "marker",
        "pattern",
        "metadata",
        "title",
        "desc",
        "style",
    }
)
_EZDXF_SYSTEM_FONT_CACHE_READY = False
_RESOLVED_CJK_FONT: str | None = None
_RESOLVED_CJK_FAMILY: str | None = None


def _has_non_ascii(text: str) -> bool:
    return any(ord(ch) > 127 for ch in text)


def _resolve_ezdxf_cjk_font_info() -> tuple[str | None, str | None]:
    """Locate an installed CJK TrueType font (filename, family) registered in ezdxf."""
    global _EZDXF_SYSTEM_FONT_CACHE_READY, _RESOLVED_CJK_FONT, _RESOLVED_CJK_FAMILY
    if _EZDXF_SYSTEM_FONT_CACHE_READY:
        return _RESOLVED_CJK_FONT, _RESOLVED_CJK_FAMILY

    ez_fonts: Any = importlib.import_module("ezdxf.fonts.fonts")
    ez_fonts.build_system_font_cache()
    fm = ez_fonts.font_manager
    for candidate, family in _CJK_FONT_CANDIDATES:
        found = fm.find_font_name(ez_fonts.FontFace(filename=candidate))
        if found and found.lower() == candidate.lower():
            _RESOLVED_CJK_FONT = found
            _RESOLVED_CJK_FAMILY = family
            break
    if _RESOLVED_CJK_FONT is None:
        for family in ("SimHei", "Microsoft YaHei", "SimSun", "NSimSun"):
            found = fm.find_font_name(ez_fonts.FontFace(family=family))
            if found and not found.lower().startswith(("dejavu", "liberation", "txt", "arial")):
                _RESOLVED_CJK_FONT = found
                _RESOLVED_CJK_FAMILY = family
                break
    _EZDXF_SYSTEM_FONT_CACHE_READY = True
    return _RESOLVED_CJK_FONT, _RESOLVED_CJK_FAMILY


def _resolve_ezdxf_cjk_font() -> str | None:
    """Locate an installed CJK TrueType font filename registered in ezdxf's font manager."""
    font_name, _ = _resolve_ezdxf_cjk_font_info()
    return font_name


def _iter_doc_containers(doc: Any) -> Iterator[Any]:
    """Yield all block/layout entity containers (modelspace, user blocks, *D dim blocks)."""
    blocks = getattr(doc, "blocks", None)
    if blocks is not None:
        yield from blocks
        return
    msp = getattr(doc, "modelspace", None)
    if callable(msp):
        yield msp()


def _extract_entity_text(ent: Any) -> str:
    """Extract readable text from a DXF entity (TEXT, MTEXT, ATTRIB, DIMENSION, etc.)."""
    etype = ent.dxftype()
    if etype in ("TEXT", "ATTRIB", "ATTDEF", "DIMENSION"):
        return str(getattr(ent.dxf, "text", "") or "")
    if etype == "MTEXT":
        return str(ent.plain_text() if hasattr(ent, "plain_text") else getattr(ent, "text", ""))
    if etype in ("MULTILEADER", "MLEADER"):
        context = getattr(ent, "context", None)
        mtext = getattr(context, "mtext", None)
        if mtext is not None:
            return str(getattr(mtext, "default_content", "") or "")
    return ""


def _doc_contains_cjk_text(doc: Any) -> bool:
    """Return True if any text entity across modelspace, blocks, or dimensions has non-ASCII."""
    try:
        for container in _iter_doc_containers(doc):
            for ent in container:
                if _has_non_ascii(_extract_entity_text(ent)):
                    return True
                if ent.dxftype() == "INSERT":
                    for attrib in getattr(ent, "attribs", ()):
                        if _has_non_ascii(str(getattr(attrib.dxf, "text", "") or "")):
                            return True
    except Exception:  # noqa: BLE001
        return False
    return False


def _is_cjk_font_name(name: str) -> bool:
    low = name.strip().lower()
    return bool(low) and any(tok in low for tok in _CJK_FONT_TOKENS)


def _rewrite_mtext_inline_fonts(raw: str, cjk_family: str, fm: Any, font_face_cls: Any) -> str:
    """Replace non-CJK or unresolvable inline MTEXT font codes with a CJK-capable family."""

    def _sub(match: re.Match[str]) -> str:
        prefix, fam_raw, tail, semi = match.groups()
        fam = fam_raw.strip()
        if not fam:
            return match.group(0)
        # If the inline font already resolves to a known CJK font, preserve it.
        if _is_cjk_font_name(fam):
            resolved = str(fm.find_font_name(font_face_cls(family=fam)) or "")
            if _is_cjk_font_name(resolved):
                return match.group(0)
        return f"{prefix}{cjk_family}{tail}{semi}"

    return _MTEXT_INLINE_FONT_RE.sub(_sub, raw)


@contextmanager
def cjk_drawing_font_context(doc: Any) -> Iterator[None]:
    """Temporarily map ASCII-only DXF styles & MTEXT inline fonts to a CJK TrueType font."""
    saved_styles: list[tuple[Any, str, str]] = []
    saved_mtexts: list[tuple[Any, str]] = []
    if _doc_contains_cjk_text(doc):
        cjk_font, cjk_family = _resolve_ezdxf_cjk_font_info()
        if cjk_font:
            ez_fonts: Any = importlib.import_module("ezdxf.fonts.fonts")
            fm = ez_fonts.font_manager
            font_face_cls = ez_fonts.FontFace

            for style in getattr(doc, "styles", ()):
                cur_font = str(getattr(style.dxf, "font", "") or "")
                cur_big = str(getattr(style.dxf, "bigfont", "") or "")
                has_valid_big = bool(cur_big) and (
                    str(fm.find_font_name(font_face_cls(filename=cur_big)) or "").lower()
                    == cur_big.lower()
                )
                if not has_valid_big and not _is_cjk_font_name(cur_font):
                    saved_styles.append((style, cur_font, cur_big))
                    style.dxf.font = cjk_font
                    if cur_big:
                        style.dxf.bigfont = ""

            if cjk_family:
                for container in _iter_doc_containers(doc):
                    for ent in container:
                        if ent.dxftype() != "MTEXT":
                            continue
                        raw_text = str(getattr(ent, "text", "") or "")
                        if not _has_non_ascii(raw_text) or not _MTEXT_INLINE_FONT_RE.search(
                            raw_text
                        ):
                            continue
                        patched = _rewrite_mtext_inline_fonts(
                            raw_text, cjk_family, fm, font_face_cls
                        )
                        if patched != raw_text:
                            saved_mtexts.append((ent, raw_text))
                            ent.text = patched
    try:
        yield
    finally:
        for ent, orig_text in saved_mtexts:
            ent.text = orig_text
        for style, orig_font, orig_big in saved_styles:
            style.dxf.font = orig_font
            if orig_big:
                style.dxf.bigfont = orig_big


def remap_color_for_white_paper(color: str) -> str:
    """Ensure CAD entity colors remain high-contrast and legible on white paper backgrounds.

    - Pure/near-white and very light achromatic CAD colors (e.g. ``#ffffff``, ``#f8f8f8``)
      invert to crisp dark ink (``#111111``..``#2a2a2a``).
    - High-luminance chromatic colors (e.g. ACI 2 yellow ``#ffff00``, ACI 4 cyan ``#00ffff``,
      ACI 3 green ``#00ff00``, light gray ``#c0c0c0``, pale pastels) are darkened to legible
      engineering contrast while preserving hue recognizability.
    - Already dark / high-contrast colors are returned unchanged.
    """
    if not isinstance(color, str) or not color.startswith("#") or len(color) not in (7, 9):
        return color
    try:
        r = int(color[1:3], 16)
        g = int(color[3:5], 16)
        b = int(color[5:7], 16)
    except ValueError:
        return color
    alpha = color[7:9] if len(color) == 9 else ""

    luma = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    chroma = (max(r, g, b) - min(r, g, b)) / 255.0

    # 1. Pure/near-white or very light achromatic -> crisp dark ink
    if luma >= 0.85 and chroma < 0.12:
        ink = max(0x11, min(0x2A, round((1.0 - luma) * 180.0 + 17.0)))
        return f"#{ink:02x}{ink:02x}{ink:02x}{alpha}"

    # 2. High-luminance colors (yellow/cyan/bright green/light gray/pastel) -> darken cleanly
    if luma > 0.52:
        target_luma = 0.44 if luma >= 0.75 else 0.48
        scale = target_luma / luma
        nr = max(0, min(255, round(r * scale)))
        ng = max(0, min(255, round(g * scale)))
        nb = max(0, min(255, round(b * scale)))
        # Shift bright yellow slightly warmer (engineering amber/ochre) for clear readability
        if r >= 220 and g >= 220 and b <= 80:
            nr = min(255, round(nr * 1.18))
            ng = max(0, round(ng * 0.84))
        return f"#{nr:02x}{ng:02x}{nb:02x}{alpha}"

    return color


def white_paper_drawing_config() -> Any:
    """Build an ezdxf drawing Configuration configured for crisp white-paper output."""
    cfg_mod: Any = importlib.import_module("ezdxf.addons.drawing.config")
    return cfg_mod.Configuration(
        background_policy=cfg_mod.BackgroundPolicy.WHITE,
        color_policy=cfg_mod.ColorPolicy.COLOR,
    )


def create_white_paper_render_context(doc: Any) -> Any:
    """Create a RenderContext whose resolved ACI colors maintain white-paper contrast."""
    props_mod: Any = importlib.import_module("ezdxf.addons.drawing.properties")
    base_cls = props_mod.RenderContext

    class _WhitePaperRenderContext(base_cls):  # type: ignore[misc, valid-type]
        def resolve_aci_color(self, aci: int, resolved_layer: str) -> str:
            color = str(super().resolve_aci_color(aci, resolved_layer))
            return remap_color_for_white_paper(color)

    return _WhitePaperRenderContext(doc)


def override_white_paper_contrast(_entity: Any, properties: Any) -> None:
    """Frontend property override that guarantees visible ink contrast on white paper."""
    cur = getattr(properties, "color", None)
    if isinstance(cur, str):
        remapped = remap_color_for_white_paper(cur)
        if remapped != cur:
            properties.color = remapped


# 2D affine transform represented as (a, b, c, d, e, f): x' = a*x + c*y + e, y' = b*x + d*y + f
_Matrix2D = tuple[float, float, float, float, float, float]
_IDENTITY: _Matrix2D = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1].lower()
    return tag.lower()


_LENGTH_MM = {
    "mm": 1.0,
    "cm": 10.0,
    "in": 25.4,
    "pt": 25.4 / 72,
    "pc": 25.4 / 6,
    "px": 25.4 / 96,
    "": 25.4 / 96,
}


def _parse_float(raw: str | None, default: float = 0.0) -> float:
    if raw is None:
        return default
    match = _NUM_RE.match(raw.strip())
    if match is None or not math.isfinite(float(match.group())):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 图元包含无效的长度。")
    unit = raw.strip()[match.end() :].strip().lower()
    if unit not in _LENGTH_MM:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "SVG 图元含相对或不支持的单位，请转换为绝对长度。"
        )
    return float(match.group(0)) * (_LENGTH_MM[unit] / _LENGTH_MM["px"])


def _mul_matrix(m1: _Matrix2D, m2: _Matrix2D) -> _Matrix2D:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _parse_transform(attr: str | None) -> _Matrix2D:
    if not attr:
        return _IDENTITY
    mat = _IDENTITY
    if _TRANSFORM_RE.sub("", attr).strip(" ,\n\t\r"):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 变换表达式不完整。")
    for fn_match in _TRANSFORM_RE.finditer(attr):
        fn = fn_match.group(1).lower()
        nums = [float(m.group(0)) for m in _NUM_RE.finditer(fn_match.group(2))]
        valid = {
            "translate": (1, 2),
            "scale": (1, 2),
            "rotate": (1, 3),
            "skewx": (1,),
            "skewy": (1,),
            "matrix": (6,),
        }
        if (
            len(nums) not in valid.get(fn, ())
            or not all(math.isfinite(v) for v in nums)
            or _NUM_RE.sub("", fn_match.group(2)).strip(" ,\t\r\n")
        ):
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 变换参数无效。")
        if fn == "translate":
            tx = nums[0]
            ty = nums[1] if len(nums) >= 2 else 0.0
            mat = _mul_matrix(mat, (1.0, 0.0, 0.0, 1.0, tx, ty))
        elif fn == "scale" and len(nums) >= 1:
            sx = nums[0]
            sy = nums[1] if len(nums) >= 2 else sx
            mat = _mul_matrix(mat, (sx, 0.0, 0.0, sy, 0.0, 0.0))
        elif fn == "rotate" and len(nums) >= 1:
            rad = math.radians(nums[0])
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            rot: _Matrix2D = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                rot = _mul_matrix(
                    _mul_matrix((1.0, 0.0, 0.0, 1.0, cx, cy), rot),
                    (1.0, 0.0, 0.0, 1.0, -cx, -cy),
                )
            mat = _mul_matrix(mat, rot)
        elif fn == "skewx" and len(nums) >= 1:
            mat = _mul_matrix(mat, (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0, 0.0, 0.0))
        elif fn == "skewy" and len(nums) >= 1:
            mat = _mul_matrix(mat, (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0, 0.0, 0.0))
        elif fn == "matrix" and len(nums) >= 6:
            mat = _mul_matrix(mat, (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5]))
    return mat


def _to_cad(x: float, y: float, mat: _Matrix2D) -> tuple[float, float]:
    a, b, c, d, e, f = mat
    sx = a * x + c * y + e
    sy = b * x + d * y + f
    if not (math.isfinite(sx) and math.isfinite(sy)):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 图元坐标超出数值范围。")
    return (sx, -sy)


def _parse_points(raw: str | None, mat: _Matrix2D) -> list[tuple[float, float]]:
    if not raw:
        return []
    nums = [float(m.group(0)) for m in _NUM_RE.finditer(raw)]
    if len(nums) % 2 or _NUM_RE.sub("", raw).strip(" ,\n\t\r"):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 多段线的坐标不完整。")
    pts: list[tuple[float, float]] = []
    for i in range(0, len(nums) - 1, 2):
        pts.append(_to_cad(nums[i], nums[i + 1], mat))
    return pts


def _curve_steps(acceleration: float, minimum: int) -> int:
    # Linear interpolation error <= max|p''(t)| / (8 * n²), measured in mm.
    if not math.isfinite(acceleration) or acceleration > 0.08 * 16384**2:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "曲线尺寸超出精度范围，请检查 SVG 单位和缩放比例。"
        )
    return max(minimum, math.ceil(math.sqrt(acceleration / 0.08)))


def _arc_steps(radius: float, angle: float, mat: _Matrix2D) -> int:
    return _curve_steps(
        radius * angle**2 * math.hypot(*mat[:4]), max(8, math.ceil(abs(angle) / (math.pi / 18)))
    )


def _bezier_steps(mat: _Matrix2D, minimum: int, *points: tuple[float, float]) -> int:
    pts = [_to_cad(*p, mat) for p in points]
    n = len(pts) - 1
    change = max(
        math.hypot(a[0] - 2 * b[0] + c[0], a[1] - 2 * b[1] + c[1])
        for a, b, c in zip(pts, pts[1:], pts[2:], strict=False)
    )
    return _curve_steps(change * n * (n - 1), minimum)


def _sample_cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    mat: _Matrix2D,
    steps: int = 12,
) -> list[tuple[float, float]]:
    steps = _bezier_steps(mat, steps, p0, p1, p2, p3)
    out: list[tuple[float, float]] = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1.0 - t
        x = (u**3) * p0[0] + 3 * (u**2) * t * p1[0] + 3 * u * (t**2) * p2[0] + (t**3) * p3[0]
        y = (u**3) * p0[1] + 3 * (u**2) * t * p1[1] + 3 * u * (t**2) * p2[1] + (t**3) * p3[1]
        out.append(_to_cad(x, y, mat))
    return out


def _sample_quad(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    mat: _Matrix2D,
    steps: int = 10,
) -> list[tuple[float, float]]:
    steps = _bezier_steps(mat, steps, p0, p1, p2)
    out: list[tuple[float, float]] = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1.0 - t
        x = (u**2) * p0[0] + 2 * u * t * p1[0] + (t**2) * p2[0]
        y = (u**2) * p0[1] + 2 * u * t * p1[1] + (t**2) * p2[1]
        out.append(_to_cad(x, y, mat))
    return out


def _sample_svg_arc(
    p1: tuple[float, float],
    p2: tuple[float, float],
    rx: float,
    ry: float,
    x_axis_rotation_deg: float,
    large_arc: bool,
    sweep: bool,
    mat: _Matrix2D,
) -> list[tuple[float, float]]:
    """Sample an SVG elliptical arc (W3C SVG 1.1 Appendix F.6.5-F.6.6) into CAD points."""
    x1, y1 = p1
    x2, y2 = p2
    if math.isclose(x1, x2, abs_tol=1e-12) and math.isclose(y1, y2, abs_tol=1e-12):
        return []
    rx = abs(rx)
    ry = abs(ry)
    if rx < 1e-12 or ry < 1e-12:
        return [_to_cad(x2, y2, mat)]

    phi = math.radians(x_axis_rotation_deg % 360.0)
    cos_phi = math.cos(phi)
    sin_phi = math.sin(phi)

    dx2 = (x1 - x2) / 2.0
    dy2 = (y1 - y2) / 2.0
    x1p = cos_phi * dx2 + sin_phi * dy2
    y1p = -sin_phi * dx2 + cos_phi * dy2

    # Ensure radii are large enough to connect endpoints (F.6.6.3)
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        scale = math.sqrt(lam)
        rx *= scale
        ry *= scale

    rx2, ry2 = rx * rx, ry * ry
    x1p2, y1p2 = x1p * x1p, y1p * y1p
    den = rx2 * y1p2 + ry2 * x1p2
    num = max(0.0, rx2 * ry2 - den)
    coef = math.sqrt(num / den) if den > 1e-18 else 0.0
    if large_arc == sweep:
        coef = -coef

    cxp = coef * (rx * y1p / ry)
    cyp = coef * (-ry * x1p / rx)

    cx = cos_phi * cxp - sin_phi * cyp + (x1 + x2) / 2.0
    cy = sin_phi * cxp + cos_phi * cyp + (y1 + y2) / 2.0

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = math.atan2(uy, ux)
    dtheta = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    if not sweep and dtheta > 0.0:
        dtheta -= 2.0 * math.pi
    elif sweep and dtheta < 0.0:
        dtheta += 2.0 * math.pi

    steps = _arc_steps(max(rx, ry), dtheta, mat)
    out: list[tuple[float, float]] = []
    for i in range(1, steps + 1):
        angle = theta1 + dtheta * (i / steps)
        ca, sa = math.cos(angle), math.sin(angle)
        px = cos_phi * (rx * ca) - sin_phi * (ry * sa) + cx
        py = sin_phi * (rx * ca) + cos_phi * (ry * sa) + cy
        out.append(_to_cad(px, py, mat))
    out[-1] = _to_cad(x2, y2, mat)
    return out


def _parse_svg_path_subpaths(
    d: str,
    mat: _Matrix2D = _IDENTITY,
    *,
    bulges: dict[tuple[int, int], float] | None = None,
) -> list[tuple[list[tuple[float, float]], bool]]:
    """Parse M/L/H/V/C/S/Q/T/A/Z (upper & lower) commands from an SVG path ``d`` string."""
    invalid = EngiBridgeError(
        ErrorCode.CONVERSION_FAILED, "SVG 路径指令无效或缺少参数，无法保证轮廓完整。"
    )
    tokens = _PATH_TOKEN_RE.findall(d)
    if (tokens and tokens[0] not in ("M", "m")) or _PATH_TOKEN_RE.sub("", d).strip(" ,\n\t\r"):
        raise invalid
    if any(not math.isfinite(float(t)) for t in tokens if not t.isalpha()):
        raise invalid
    # DXF stores the arc on the starting vertex. Sampling callers omit this map.
    direction = _circle_direction(mat) if bulges is not None else 0
    subpaths: list[tuple[list[tuple[float, float]], bool]] = []
    current_pts: list[tuple[float, float]] = []
    cur_x = 0.0
    cur_y = 0.0
    start_x = 0.0
    start_y = 0.0
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""
    cmd = ""
    idx = 0

    def _flush(closed: bool) -> None:
        nonlocal current_pts
        if closed and len(current_pts) > 2 and math.dist(current_pts[0], current_pts[-1]) < 1e-10:
            current_pts.pop()
        if len(current_pts) >= 2:
            subpaths.append((current_pts, closed))
        current_pts = []

    def _is_num(pos: int) -> bool:
        return pos < len(tokens) and not tokens[pos].isalpha()

    def _consume_arc_flag() -> int | None:
        nonlocal idx
        if not _is_num(idx):
            return None
        raw_tok = tokens[idx]
        if raw_tok in ("0", "1"):
            idx += 1
            return int(raw_tok)
        if len(raw_tok) > 1 and raw_tok[0] in ("0", "1"):
            flag_val = int(raw_tok[0])
            tokens[idx] = raw_tok[1:]
            return flag_val
        raise invalid

    while idx < len(tokens):
        tok = tokens[idx]
        if tok.isalpha():
            cmd = tok
            idx += 1
            if cmd in ("Z", "z"):
                _flush(True)
                cur_x, cur_y = start_x, start_y
                last_ctrl = None
                last_cmd = cmd
                cmd = ""
                continue
        if not cmd:
            raise invalid

        if cmd in ("M", "m"):
            if not (_is_num(idx) and _is_num(idx + 1)):
                raise invalid
            x, y = float(tokens[idx]), float(tokens[idx + 1])
            idx += 2
            if cmd == "m":
                x += cur_x
                y += cur_y
            _flush(False)
            cur_x, cur_y = x, y
            start_x, start_y = x, y
            current_pts = [_to_cad(cur_x, cur_y, mat)]
            last_ctrl = None
            last_cmd = cmd
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l", "H", "h", "V", "v"):
            if not _is_num(idx) or (cmd in "Ll" and not _is_num(idx + 1)):
                raise invalid
            x, y = cur_x, cur_y
            if cmd not in "Vv":
                x = float(tokens[idx]) + (cur_x if cmd.islower() else 0)
                idx += 1
            if cmd not in "Hh":
                y = float(tokens[idx]) + (cur_y if cmd.islower() else 0)
                idx += 1
            if not current_pts:
                current_pts.append(_to_cad(cur_x, cur_y, mat))
            point = _to_cad(x, y, mat)
            if point != current_pts[-1]:
                current_pts.append(point)
            cur_x, cur_y = x, y
            last_ctrl = None
            last_cmd = cmd
        elif cmd in ("C", "c"):
            if not all(_is_num(idx + k) for k in range(6)):
                raise invalid
            x1, y1, x2, y2, x, y = (float(tokens[idx + k]) for k in range(6))
            idx += 6
            if cmd == "c":
                x1, y1 = cur_x + x1, cur_y + y1
                x2, y2 = cur_x + x2, cur_y + y2
                x, y = cur_x + x, cur_y + y
            if not current_pts:
                current_pts.append(_to_cad(cur_x, cur_y, mat))
            current_pts.extend(_sample_cubic((cur_x, cur_y), (x1, y1), (x2, y2), (x, y), mat))
            last_ctrl = (x2, y2)
            cur_x, cur_y = x, y
            last_cmd = cmd
        elif cmd in ("S", "s"):
            if not all(_is_num(idx + k) for k in range(4)):
                raise invalid
            x2, y2, x, y = (float(tokens[idx + k]) for k in range(4))
            idx += 4
            if cmd == "s":
                x2, y2 = cur_x + x2, cur_y + y2
                x, y = cur_x + x, cur_y + y
            if last_cmd in ("C", "c", "S", "s") and last_ctrl is not None:
                x1, y1 = 2 * cur_x - last_ctrl[0], 2 * cur_y - last_ctrl[1]
            else:
                x1, y1 = cur_x, cur_y
            if not current_pts:
                current_pts.append(_to_cad(cur_x, cur_y, mat))
            current_pts.extend(_sample_cubic((cur_x, cur_y), (x1, y1), (x2, y2), (x, y), mat))
            last_ctrl = (x2, y2)
            cur_x, cur_y = x, y
            last_cmd = cmd
        elif cmd in ("Q", "q"):
            if not all(_is_num(idx + k) for k in range(4)):
                raise invalid
            x1, y1, x, y = (float(tokens[idx + k]) for k in range(4))
            idx += 4
            if cmd == "q":
                x1, y1 = cur_x + x1, cur_y + y1
                x, y = cur_x + x, cur_y + y
            if not current_pts:
                current_pts.append(_to_cad(cur_x, cur_y, mat))
            current_pts.extend(_sample_quad((cur_x, cur_y), (x1, y1), (x, y), mat))
            last_ctrl = (x1, y1)
            cur_x, cur_y = x, y
            last_cmd = cmd
        elif cmd in ("T", "t"):
            if not (_is_num(idx) and _is_num(idx + 1)):
                raise invalid
            x, y = float(tokens[idx]), float(tokens[idx + 1])
            idx += 2
            if cmd == "t":
                x += cur_x
                y += cur_y
            if last_cmd in ("Q", "q", "T", "t") and last_ctrl is not None:
                x1, y1 = 2 * cur_x - last_ctrl[0], 2 * cur_y - last_ctrl[1]
            else:
                x1, y1 = cur_x, cur_y
            if not current_pts:
                current_pts.append(_to_cad(cur_x, cur_y, mat))
            current_pts.extend(_sample_quad((cur_x, cur_y), (x1, y1), (x, y), mat))
            last_ctrl = (x1, y1)
            cur_x, cur_y = x, y
            last_cmd = cmd
        elif cmd in ("A", "a"):
            if not all(_is_num(idx + k) for k in range(3)):
                raise invalid
            rx = float(tokens[idx])
            ry = float(tokens[idx + 1])
            rot = float(tokens[idx + 2])
            idx += 3
            large_flag = _consume_arc_flag()
            sweep_flag = _consume_arc_flag()
            if large_flag is None or sweep_flag is None or not (_is_num(idx) and _is_num(idx + 1)):
                raise invalid
            x = float(tokens[idx])
            y = float(tokens[idx + 1])
            idx += 2
            if cmd == "a":
                x += cur_x
                y += cur_y
            if not current_pts:
                current_pts.append(_to_cad(cur_x, cur_y, mat))
            chord = math.hypot(x - cur_x, y - cur_y)
            if chord and direction and abs(rx) == abs(ry) and rx and bulges is not None:
                # SVG expands undersized radii to fit the chord. Use the reciprocal
                # for major arcs to avoid loss of precision near a full turn.
                ratio = min(1.0, (chord / 2) / abs(rx))
                minor = 1.0 if ratio >= 1 - 1e-14 else ratio / (1 + math.sqrt(1 - ratio**2))
                signed = direction if sweep_flag else -direction
                bulges[len(subpaths), len(current_pts) - 1] = (
                    signed / minor if large_flag else signed * minor
                )
                current_pts.append(_to_cad(x, y, mat))
            elif chord:
                current_pts.extend(
                    _sample_svg_arc(
                        (cur_x, cur_y), (x, y), rx, ry, rot, bool(large_flag), bool(sweep_flag), mat
                    )
                )
            cur_x, cur_y = x, y
            last_ctrl = None
            last_cmd = cmd
        else:
            raise invalid

    _flush(False)
    return subpaths


def _circle_direction(mat: _Matrix2D) -> int:
    """Sign of a clockwise SVG bulge after the CAD y flip, or zero for ellipses."""
    a, b, c, d, _, _ = mat
    sx, sy = math.hypot(a, b), math.hypot(c, d)
    if not math.isclose(sx, sy, rel_tol=1e-12) or abs(a * c + b * d) > 1e-12 * sx * sy:
        return 0
    return 1 if a * d < b * c else -1


def _round_rect(
    x: float, y: float, w: float, h: float, r: float, mat: _Matrix2D, direction: int
) -> list[tuple[float, float, float]]:
    bulge = direction * math.tan(math.pi / 8)
    # Omit zero-length tangents on slots and squares with fully rounded corners.
    corners = [
        (w - r, 0, bulge),
        (w, r, 0 if h > 2 * r else None),
        (w, h - r, bulge),
        (w - r, h, 0 if w > 2 * r else None),
        (r, h, bulge),
        (0, h - r, 0 if h > 2 * r else None),
        (0, r, bulge),
        (r, 0, 0 if w > 2 * r else None),
    ]
    return [(*_to_cad(x + u, y + v, mat), b) for u, v, b in corners if b is not None]


def _walk_svg(
    elem: ET.Element,
    msp: Any,
    parent_mat: _Matrix2D,
    ids: dict[str, ET.Element],
    visits: Iterator[int],
    stack: tuple[str, ...] = (),
    inherited: dict[str, str] | None = None,
) -> int:
    """Recursively traverse SVG elements while accumulating group/element transforms."""
    index = next(visits)
    if index > 250_000:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 复用图元过多，请先拆分图纸。")
    tag = _strip_ns(elem.tag)
    style = dict(
        item.split(":", 1)
        for item in re.sub(r"\s+", "", elem.get("style", "")).lower().split(";")
        if ":" in item
    )

    def prop(name: str) -> str:
        return style.get(name, elem.get(name, "")).strip().lower()

    paint = dict(inherited or {})
    for key in ("fill", "stroke", "fill-opacity", "stroke-opacity"):
        value = prop(key)
        if value and value not in ("inherit", "unset"):
            paint[key] = value

    def unpainted(channel: str) -> bool:
        return paint.get(channel) in {"none", "transparent"} or bool(
            re.fullmatch(r"0+(?:\.0*)?%?|\.0+%?", paint.get(channel + "-opacity", ""))
        )

    if (
        (
            tag in _SVG_NON_RENDER_TAGS
            and not (tag == "symbol" and stack and elem.get("id") == stack[-1])
        )
        or elem.get("data-engibridge-background") == "true"
        or re.fullmatch(r"0*0(?:\.0*)?%?|\.0+%?", prop("opacity"))
        or (unpainted("fill") and unpainted("stroke") and tag not in ("g", "symbol", "svg", "use"))
        or prop("display") == "none"
        or prop("visibility") in {"hidden", "collapse"}
    ):
        return 0
    if style.get("transform", "none") != "none":
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "SVG 含内联 CSS 变换，请先应用变换再导出。"
        )
    if tag == "image":
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "SVG 含位图，直接导入原图提取轮廓，或将位图转为路径后重新导出。",
        )
    if any(prop(k) not in ("", "none") for k in ("clip-path", "mask")):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "SVG 含裁剪或蒙版，请将可见部分转为路径再导出。"
        )
    mat = _mul_matrix(parent_mat, _parse_transform(elem.get("transform")))
    if mat[0] * mat[3] == mat[1] * mat[2]:
        return 0
    if tag == "svg" and index > 1:
        mat = _mul_matrix(
            mat, (1.0, 0.0, 0.0, 1.0, _parse_float(elem.get("x")), _parse_float(elem.get("y")))
        )
        if elem.get("viewBox"):
            w, h = _parse_float(elem.get("width")), _parse_float(elem.get("height"))
            if w <= 0 or h <= 0:
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 子画布缺少明确的宽高。")
            mat = _mul_matrix(mat, _viewbox_matrix(elem, w, h))
    if tag == "use":
        href = elem.get("href") or elem.get("{http://www.w3.org/1999/xlink}href", "")
        ref = href[1:]
        if not href.startswith("#") or ref not in ids or ref in stack or len(stack) >= 32:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "SVG 存在外部、缺失、循环或过深的图元引用，请先展开引用。",
            )
        original = ids[ref]
        if _strip_ns(original.tag) not in {
            "line",
            "rect",
            "circle",
            "ellipse",
            "polyline",
            "polygon",
            "path",
            "text",
            "g",
            "use",
            "symbol",
        }:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "SVG 引用类型暂不支持，请先展开为基本图元。"
            )
        offset = _mul_matrix(
            mat, (1.0, 0.0, 0.0, 1.0, _parse_float(elem.get("x")), _parse_float(elem.get("y")))
        )
        if _strip_ns(original.tag) == "symbol" and original.get("viewBox"):
            width = _parse_float(elem.get("width", original.get("width")))
            height = _parse_float(elem.get("height", original.get("height")))
            if width <= 0 or height <= 0:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, "SVG 符号缺少明确的宽高，请先展开为路径。"
                )
            offset = _mul_matrix(offset, _viewbox_matrix(original, width, height))
        return _walk_svg(original, msp, offset, ids, visits, (*stack, ref), paint)
    count = 0

    if tag == "line":
        x1 = _parse_float(elem.attrib.get("x1"))
        y1 = _parse_float(elem.attrib.get("y1"))
        x2 = _parse_float(elem.attrib.get("x2"))
        y2 = _parse_float(elem.attrib.get("y2"))
        msp.add_line(_to_cad(x1, y1, mat), _to_cad(x2, y2, mat))
        count += 1
    elif tag == "rect":
        x = _parse_float(elem.attrib.get("x"))
        y = _parse_float(elem.attrib.get("y"))
        w = _parse_float(elem.attrib.get("width"))
        h = _parse_float(elem.attrib.get("height"))
        if w > 0.0 and h > 0.0:
            rx = min(w / 2, _parse_float(elem.get("rx", elem.get("ry"))))
            ry = min(h / 2, _parse_float(elem.get("ry", elem.get("rx"))))
            if rx == ry and rx > 0 and (direction := _circle_direction(mat)):
                msp.add_lwpolyline(
                    _round_rect(x, y, w, h, rx, mat, direction), format="xyb", close=True
                )
                return 1
            if rx > 0 and ry > 0:
                steps = _arc_steps(max(rx, ry), math.pi / 2, mat)
                pts: list[tuple[float, float]] = []
                for corner, (cx, cy) in enumerate(
                    (
                        (x + w - rx, y + h - ry),
                        (x + rx, y + h - ry),
                        (x + rx, y + ry),
                        (x + w - rx, y + ry),
                    )
                ):
                    for k in range(steps + 1):
                        angle = (corner + k / steps) * math.pi / 2
                        point = _to_cad(cx + rx * math.cos(angle), cy + ry * math.sin(angle), mat)
                        if not pts or math.dist(pts[-1], point) > 1e-10:
                            pts.append(point)
                if len(pts) > 1 and math.dist(pts[0], pts[-1]) < 1e-10:
                    pts.pop()
            else:
                pts = [
                    _to_cad(x, y, mat),
                    _to_cad(x + w, y, mat),
                    _to_cad(x + w, y + h, mat),
                    _to_cad(x, y + h, mat),
                ]
            msp.add_lwpolyline(pts, close=True)
            count += 1
    elif tag == "circle":
        cx = _parse_float(elem.attrib.get("cx"))
        cy = _parse_float(elem.attrib.get("cy"))
        r = _parse_float(elem.attrib.get("r"))
        if r > 0.0:
            if _circle_direction(mat):
                msp.add_circle(_to_cad(cx, cy, mat), r * math.hypot(mat[0], mat[1]))
            else:
                steps = max(48, _arc_steps(r, math.tau, mat))
                pts = [
                    _to_cad(
                        cx + r * math.cos(2 * math.pi * k / steps),
                        cy + r * math.sin(2 * math.pi * k / steps),
                        mat,
                    )
                    for k in range(steps)
                ]
                msp.add_lwpolyline(pts, close=True)
            count += 1
    elif tag == "ellipse":
        cx = _parse_float(elem.attrib.get("cx"))
        cy = _parse_float(elem.attrib.get("cy"))
        rx = _parse_float(elem.attrib.get("rx"))
        ry = _parse_float(elem.attrib.get("ry"))
        if rx > 0.0 and ry > 0.0:
            steps = max(48, _arc_steps(max(rx, ry), math.tau, mat))
            pts = [
                _to_cad(
                    cx + rx * math.cos(2 * math.pi * k / steps),
                    cy + ry * math.sin(2 * math.pi * k / steps),
                    mat,
                )
                for k in range(steps)
            ]
            msp.add_lwpolyline(pts, close=True)
            count += 1
    elif tag == "polyline":
        pts = _parse_points(elem.attrib.get("points"), mat)
        if len(pts) >= 2:
            msp.add_lwpolyline(pts, close=False)
            count += 1
    elif tag == "polygon":
        pts = _parse_points(elem.attrib.get("points"), mat)
        if len(pts) > 2 and pts[0] == pts[-1]:
            pts.pop()
        if len(pts) >= 2:
            msp.add_lwpolyline(pts, close=True)
            count += 1
    elif tag == "path":
        d = elem.attrib.get("d", "")
        bulges: dict[tuple[int, int], float] = {}
        for i, (sub_pts, closed) in enumerate(_parse_svg_path_subpaths(d, mat, bulges=bulges)):
            if bulges:
                vertices = [(*point, bulges.get((i, k), 0.0)) for k, point in enumerate(sub_pts)]
                msp.add_lwpolyline(vertices, format="xyb", close=closed)
            else:
                msp.add_lwpolyline(sub_pts, close=closed)
            count += 1
    elif tag == "text":
        text_content = "".join(elem.itertext()).strip()
        if text_content:
            x = _parse_float(elem.attrib.get("x"))
            y = _parse_float(elem.attrib.get("y"))
            font_size = _parse_float(elem.attrib.get("font-size"), default=3.5)
            height = max(0.5, font_size * math.hypot(mat[2], mat[3]))
            msp.add_text(
                text_content,
                dxfattribs={"height": height, "insert": _to_cad(x, y, mat)},
            )
            count += 1

    for child in elem:
        count += _walk_svg(child, msp, mat, ids, visits, stack, paint)
    return count


def _svg_length_mm(raw: str | None) -> float | None:
    if not raw or raw.endswith("%"):
        return None
    match = _NUM_RE.match(raw.strip())
    unit = raw.strip()[match.end() :].strip().lower() if match else ""
    if match and unit in _LENGTH_MM:
        value = float(match.group()) * _LENGTH_MM[unit]
        if math.isfinite(value) and value > 0:
            return value
    raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG 画布尺寸或单位无效。")


def _viewport(root: ET.Element) -> _Matrix2D:
    width, height = _svg_length_mm(root.get("width")), _svg_length_mm(root.get("height"))
    if width is None and height is None:
        # Legacy CAD exports without physical dimensions use one user unit per mm.
        return _IDENTITY
    box = root.get("viewBox")
    if not box:
        return (25.4 / 96, 0.0, 0.0, 25.4 / 96, 0.0, 0.0)
    return _viewbox_matrix(root, width, height)


def _viewbox_matrix(root: ET.Element, width: float | None, height: float | None) -> _Matrix2D:
    box = root.attrib["viewBox"]
    values = [float(v) for v in _NUM_RE.findall(box)]
    if len(values) != 4 or not all(math.isfinite(v) for v in values) or min(values[2:]) <= 0:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SVG viewBox 尺寸无效。")
    x, y, w, h = values
    sx = width / w if width else (height or 0.0) / h
    sy = height / h if height else sx
    align = root.get("preserveAspectRatio", "xMidYMid meet")
    tx = ty = 0.0
    if align.strip() != "none":
        scale = max(sx, sy) if "slice" in align else min(sx, sy)
        tx = (sx - scale) * w * (0 if "xMin" in align else 1 if "xMax" in align else 0.5)
        ty = (sy - scale) * h * (0 if "YMin" in align else 1 if "YMax" in align else 0.5)
        sx = sy = scale
    return (sx, 0.0, 0.0, sy, tx - x * sx, ty - y * sy)


def _populate_msp_from_svg_root(root: ET.Element, msp: Any) -> int:
    """Populate an ezdxf modelspace from parsed SVG XML elements. Returns entity count."""
    ids: dict[str, ET.Element] = {}
    for elem in root.iter():
        if key := elem.get("id"):
            if key in ids:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, "SVG 图元 ID 重复，无法确定引用位置。"
                )
            ids[key] = elem
    return _walk_svg(root, msp, _viewport(root), ids, itertools.count(1))


@register
class DxfReadConverter(BaseConverter):
    id: ClassVar[str] = "drawing.dxf_read"
    source: ClassVar[str] = "dxf"
    target: ClassVar[str] = "@drawing"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ezdxf: Any = importlib.import_module("ezdxf")

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 DXF 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.15, "读取 DXF 工程图纸中")
        try:
            try:
                doc = ezdxf.readfile(str(src.path))
            except UnicodeDecodeError:
                doc = ezdxf.readfile(str(src.path), encoding="gb18030")
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 DXF 文件，文件可能已损坏或格式异常。",
                hint="请确认文件为有效的 ASCII 或二进制 DXF 图纸。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "DXF 读取完成")
        return Artifact.memory(self.target, doc, source_format=self.source)


@register
class DxfWriteConverter(BaseConverter):
    id: ClassVar[str] = "drawing.dxf_write"
    source: ClassVar[str] = "@drawing"
    target: ClassVar[str] = "dxf"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        importlib.import_module("ezdxf")

        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间二维图纸对象。")
        ctx.check_cancelled()
        out_path = ctx.output_path(".dxf")
        ctx.report(0.2, "正在写出 DXF 工程图纸")
        try:
            src.payload.saveas(str(out_path))
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写出 DXF 文件失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "DXF 写出完成")
        return Artifact.file(self.target, out_path)


def _append_svg_arc(
    path: list[str], end: tuple[str, str], radius: float, large: bool, sweep: bool, semicircle: bool
) -> None:
    if semicircle:
        # A tiny mismatch between diameter and serialized chord shifts the
        # reconstructed centre by the square root of the rounding error.
        radius = math.hypot(float(end[0]) - float(path[-2]), float(end[1]) - float(path[-1])) / 2
    r = repr(float(radius))
    path.extend(["A", r, r, "0", str(int(large)), str(int(sweep)), *end])


def _profile_vertices(entity: Any, sign: int) -> list[tuple[float, float, float]]:
    """Map 2D POLYLINE and LWPOLYLINE vertices from the entity plane to XY."""
    if entity.dxftype() == "POLYLINE":
        return [
            (sign * v.dxf.location.x, v.dxf.location.y, sign * v.dxf.bulge) for v in entity.vertices
        ]
    return [(sign * x, y, sign * bulge) for x, y, bulge in entity.get_points("xyb")]


def _profile_svg(doc: Any) -> str | None:
    """Keep simple line and circle geometry exact, without the renderer's page or background."""
    msp = doc.modelspace()
    if not len(msp):
        return None
    for e in msp:
        kind = e.dxftype()
        if kind not in {"LINE", "CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE"}:
            return None
        if e.dxf.extrusion not in ((0, 0, 1), (0, 0, -1)):
            return None
        if kind == "POLYLINE" and (
            not e.is_2d_polyline
            or e.dxf.flags & (e.CURVE_FIT_VERTICES_ADDED | e.SPLINE_FIT_VERTICES_ADDED)
        ):
            return None
        if kind in ("LWPOLYLINE", "POLYLINE") and (e.has_width or len(e) < 2):
            return None
        if (
            e.dxf.invisible
            or e.dxf.hasattr("true_color")
            or e.dxf.color not in (7, 256)
            or e.dxf.linetype not in ("BYLAYER", "CONTINUOUS")
        ):
            return None
        # Minimal DXF exports may reference a layer without a table entry.
        if e.dxf.layer not in doc.layers:
            continue
        layer = doc.layers.get(e.dxf.layer)
        if (
            layer.is_off()
            or layer.is_frozen()
            or layer.color != 7
            or layer.dxf.hasattr("true_color")
            or layer.dxf.linetype.upper() != "CONTINUOUS"
        ):
            return None
    box = importlib.import_module("ezdxf.bbox").extents(msp)
    if not box.has_data or max(box.size.x, box.size.y) <= 0:
        return None
    scale = _mm_scale(doc)
    w, h = box.size.x * scale, box.size.y * scale
    margin = 0.0 if all(e.dxf.layer == "CUT" for e in msp) else 0.05 * max(w, h)
    if min(w, h) == 0:
        if margin:
            return None  # Keep the standard page renderer for non-cut drawings.
        # Horizontal or vertical strokes need a non-empty viewport, not a closing edge.
        margin = max(margin, 0.05)
    w, h = w + 2 * margin, h + 2 * margin
    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=f"{w:.15g}mm",
        height=f"{h:.15g}mm",
        viewBox=f"{-margin:.15g} {-margin:.15g} {w:.15g} {h:.15g}",
        stroke="#000000",
        fill="none",
        attrib={"stroke-width": "0.05"},
    )

    def project(x: float, y: float) -> tuple[str, str]:
        return repr(float((x - box.extmin.x) * scale)), repr(float((box.extmax.y - y) * scale))

    for e in msp:
        # A -Z extrusion reverses the local X axis and sweep. LINE coordinates
        # and the ARC start/end properties are already in world coordinates.
        sign = -1 if e.dxf.extrusion.z < 0 else 1
        if e.dxftype() == "LINE":
            x1, y1 = project(e.dxf.start.x, e.dxf.start.y)
            x2, y2 = project(e.dxf.end.x, e.dxf.end.y)
            ET.SubElement(root, "line", x1=x1, y1=y1, x2=x2, y2=y2)
        elif e.dxftype() == "ARC":
            span = importlib.import_module("ezdxf.math").arc_angle_span_deg(
                e.dxf.start_angle, e.dxf.end_angle
            )
            if not span:
                continue
            radius = e.dxf.radius * scale
            if span == 360:
                cx, cy = project(sign * e.dxf.center.x, e.dxf.center.y)
                ET.SubElement(root, "circle", cx=cx, cy=cy, r=str(radius))
            else:
                start, end = e.start_point, e.end_point
                path = ["M", *project(start.x, start.y)]
                _append_svg_arc(
                    path, project(end.x, end.y), radius, span > 180, sign < 0, span == 180
                )
                ET.SubElement(root, "path", d=" ".join(path))
        elif e.dxftype() == "CIRCLE":
            cx, cy = project(sign * e.dxf.center.x, e.dxf.center.y)
            ET.SubElement(root, "circle", cx=cx, cy=cy, r=f"{e.dxf.radius * scale:.15g}")
        elif e.has_arc:
            vertices = _profile_vertices(e, sign)
            path = ["M", *project(*vertices[0][:2])]
            for i, (x, y, bulge) in enumerate(vertices):
                closing = i == len(vertices) - 1
                if closing and (not e.is_closed or not bulge):
                    break
                u, v, _ = vertices[(i + 1) % len(vertices)]
                if not bulge:
                    path.extend(["L", *project(u, v)])
                else:
                    radius = math.hypot(x - u, y - v) * (1 + bulge**2) / (4 * abs(bulge)) * scale
                    _append_svg_arc(
                        path, project(u, v), radius, abs(bulge) > 1, bulge < 0, abs(bulge) == 1
                    )
            if e.is_closed:
                path.append("Z")
            ET.SubElement(root, "path", d=" ".join(path))
        else:
            ET.SubElement(
                root,
                "polygon" if e.is_closed else "polyline",
                points=" ".join(",".join(project(x, y)) for x, y, _ in _profile_vertices(e, sign)),
            )
    return ET.tostring(root, encoding="unicode")


def _mm_scale(doc: Any) -> float:
    if doc.units == 1:  # DXF inches. Avoid the rounded inverse in the unit table.
        return 25.4
    return (
        float(importlib.import_module("ezdxf.units").conversion_factor(doc.units, 4))
        if doc.units
        else 1.0
    )


@register
class SvgWriteConverter(BaseConverter):
    id: ClassVar[str] = "drawing.svg_write"
    source: ClassVar[str] = "@drawing"
    target: ClassVar[str] = "svg"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        drawing_mod: Any = importlib.import_module("ezdxf.addons.drawing")
        svg_mod: Any = importlib.import_module("ezdxf.addons.drawing.svg")
        Frontend = drawing_mod.Frontend
        layout = drawing_mod.layout
        SVGBackend = svg_mod.SVGBackend

        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间二维图纸对象。")
        ctx.check_cancelled()
        out_path = ctx.output_path(".svg")
        ctx.report(0.2, "正在将图纸渲染为 SVG 矢量图")
        try:
            doc = src.payload
            msp = doc.modelspace()
            profile = _profile_svg(doc)
            if profile:
                out_path.write_text(profile, encoding="utf-8")
                ctx.report(1.0, "SVG 矢量轮廓导出完成")
                return Artifact.file(self.target, out_path)
            with cjk_drawing_font_context(doc):
                render_ctx = create_white_paper_render_context(doc)
                backend = SVGBackend()
                frontend = Frontend(render_ctx, backend, config=white_paper_drawing_config())
                frontend.push_property_override_function(override_white_paper_contrast)
                frontend.draw_layout(msp)
                bbox = backend.player().bbox()
                if bbox.has_data:
                    span = max(float(bbox.size.x), float(bbox.size.y))
                    scale = _mm_scale(doc)
                    margin_mm = round(max(span * scale * 0.05, 2.0), 2)
                    page = layout.Page(
                        0,
                        0,
                        layout.Units.mm,
                        margins=layout.Margins.all(margin_mm),
                    )
                    settings = layout.Settings(scale=scale)
                    xml = backend.get_xml_root_element(page, settings=settings)
                    background = xml.find("rect")
                    if background is not None:
                        background.set("data-engibridge-background", "true")
                    svg_text = ET.tostring(xml, encoding="unicode", xml_declaration=True)
                else:
                    svg_text = (
                        "<?xml version='1.0' encoding='utf-8'?>\n"
                        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" '
                        'viewBox="0 0 100 100">'
                        '<rect data-engibridge-background="true" fill="#ffffff" '
                        'x="0" y="0" width="100" height="100"/>'
                        "</svg>"
                    )
            out_path.write_text(svg_text, encoding="utf-8")
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "导出 SVG 矢量图失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "SVG 导出完成")
        return Artifact.file(self.target, out_path)


@register
class SvgReadConverter(BaseConverter):
    id: ClassVar[str] = "drawing.svg_read"
    source: ClassVar[str] = "svg"
    target: ClassVar[str] = "@drawing"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    requires: ClassVar[tuple[str, ...]] = ("py:ezdxf",)
    loss_note: ClassVar[str] = (
        "按画布尺寸转换基本图元，曲线可能离散化。无画布尺寸时每单位按 1 mm，请核对比例和图层。"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ezdxf: Any = importlib.import_module("ezdxf")

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 SVG 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.15, "解析 SVG 矢量图元中")
        try:
            raw_bytes = src.path.read_bytes()
            xml_text: str | None = None
            for enc in ("utf-8-sig", "utf-8", "gb18030"):
                try:
                    xml_text = raw_bytes.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if xml_text is None:
                raise ValueError("无法使用 UTF-8 或 GB18030 解码 SVG 文本。")
            root = ET.fromstring(xml_text)
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 SVG 文件，XML 结构可能已损坏。",
                hint="请确认文件为有效的 SVG 矢量文档。",
                details=str(exc),
            ) from exc

        if _strip_ns(root.tag) != "svg":
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "文件根节点不是有效的 <svg> 元素。",
            )

        ctx.check_cancelled()
        doc = ezdxf.new("R2010", units=4)
        msp = doc.modelspace()
        entity_count = _populate_msp_from_svg_root(root, msp)
        if entity_count == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "SVG 文件中未检测到可转换的矢量图元。",
                hint="当前支持 line、rect、circle、ellipse、polyline、polygon 及 path 曲线路径。",
            )

        ctx.report(1.0, "SVG 解析完成")
        return Artifact.memory(
            self.target,
            doc,
            source_format=self.source,
            entity_count=entity_count,
        )
