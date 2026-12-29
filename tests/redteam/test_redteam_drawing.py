"""Red-team tests for 2D engineering drawing converters (DXF, SVG, PDF, PNG)."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest
from PIL import Image

from engibridge.converters.base import Artifact
from engibridge.converters.drawing.dxf_svg_conv import (
    DxfReadConverter,
    DxfWriteConverter,
    SvgReadConverter,
    SvgWriteConverter,
    _doc_contains_cjk_text,
    _parse_svg_path_subpaths,
    remap_color_for_white_paper,
)
from engibridge.converters.drawing.pdf_png_conv import PdfWriteConverter, PngWriteConverter


class _Ctx:
    """Minimal ConversionContext implementation for red-team tests."""

    def __init__(self, work_dir: Path, stem: str = "redteam", dpi: int = 200) -> None:
        self.job_id = "redteam-drawing"
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.options: dict[str, Any] = {"dpi": dpi}
        self.source_stem = stem

    def report(self, fraction: float, message: str = "") -> None:
        pass

    def log(self, level: Literal["debug", "info", "warning", "error"], message: str) -> None:
        pass

    def check_cancelled(self) -> None:
        pass

    def output_path(self, suffix: str) -> Path:
        norm = suffix if suffix.startswith(".") else f".{suffix}"
        return self.work_dir / f"{self.source_stem}{norm}"


def _hex_luma(hex_color: str) -> float:
    r = int(hex_color[1:3], 16)
    g = int(hex_color[3:5], 16)
    b = int(hex_color[5:7], 16)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def _build_complex_mechanical_dxf(
    *,
    include_blocks: bool = True,
    include_bulge_poly: bool = True,
    include_spline: bool = True,
    include_hatch: bool = True,
    include_dimensions: bool = True,
    include_mtext: bool = True,
) -> Any:
    """Construct a complex real-world mechanical engineering DXF with CAD torture features."""
    import ezdxf  # type: ignore[import-untyped]

    doc = ezdxf.new("R2010", setup=True)

    # Multiple named engineering layers including CAD dark-background white/yellow colors
    doc.layers.add("轮廓线", color=7)  # ACI 7: white on dark CAD screen -> black on paper
    doc.layers.add("中心线", color=1, linetype="CENTER")
    doc.layers.add("标注层", color=2)  # ACI 2: bright yellow on dark CAD screen -> dark amber
    doc.layers.add("剖面层", color=4)  # ACI 4: cyan

    msp = doc.modelspace()

    # Base reference frame (always present so ablation tests share identical canvas bounds)
    msp.add_lwpolyline(
        [(0.0, 0.0), (220.0, 0.0), (220.0, 150.0), (0.0, 150.0)],
        close=True,
        dxfattribs={"layer": "轮廓线", "color": 7},
    )
    # Near-white true_color 0xF8F8F8 construction border inside frame
    msp.add_line((5.0, 5.0), (215.0, 5.0), dxfattribs={"layer": "轮廓线", "true_color": 0xF8F8F8})
    msp.add_line((110.0, 10.0), (110.0, 140.0), dxfattribs={"layer": "中心线"})
    msp.add_line((15.0, 75.0), (205.0, 75.0), dxfattribs={"layer": "中心线"})

    # 1. BLOCK definitions & INSERT references with rotation, scaling, and block-scoped CJK text
    if include_blocks:
        bolt_blk = doc.blocks.new("FLANGE_BOLT")
        bolt_blk.add_circle((0.0, 0.0), radius=4.5, dxfattribs={"color": 7})
        hex_pts = [
            (7.5 * math.cos(math.radians(60 * k)), 7.5 * math.sin(math.radians(60 * k)))
            for k in range(6)
        ]
        bolt_blk.add_lwpolyline(hex_pts, close=True, dxfattribs={"color": 2})
        bolt_blk.add_line((-9.0, 0.0), (9.0, 0.0), dxfattribs={"true_color": 0xF8F8F8})
        bolt_blk.add_line((0.0, -9.0), (0.0, 9.0), dxfattribs={"true_color": 0xF8F8F8})

        for (bx, by), rot, scale in (
            ((35.0, 115.0), 0.0, 1.0),
            ((185.0, 115.0), 30.0, 1.15),
            ((185.0, 35.0), 45.0, 0.9),
            ((35.0, 35.0), 90.0, 1.05),
        ):
            msp.add_blockref(
                "FLANGE_BOLT",
                (bx, by),
                dxfattribs={
                    "layer": "轮廓线",
                    "rotation": rot,
                    "xscale": scale,
                    "yscale": scale,
                },
            )

        title_blk = doc.blocks.new("TITLE_STAMP")
        title_blk.add_lwpolyline(
            [(0.0, 0.0), (68.0, 0.0), (68.0, 18.0), (0.0, 18.0)],
            close=True,
            dxfattribs={"color": 7},
        )
        title_blk.add_text(
            "零件：凸轮法兰",
            dxfattribs={"height": 4.0, "insert": (4.0, 7.0), "color": 7},
        )
        msp.add_blockref("TITLE_STAMP", (146.0, 8.0), dxfattribs={"layer": "轮廓线"})

    # 2. LWPOLYLINE with bulge arcs (rounded keyway slot + filleted boss)
    if include_bulge_poly:
        # Rounded slot with semicircular endcaps (bulge = 1.0)
        slot_pts = [
            (75.0, 68.0, 0.0, 0.0, 0.0),
            (145.0, 68.0, 0.0, 0.0, 1.0),
            (145.0, 82.0, 0.0, 0.0, 0.0),
            (75.0, 82.0, 0.0, 0.0, 1.0),
        ]
        msp.add_lwpolyline(
            slot_pts,
            format="xyseb",
            close=True,
            dxfattribs={"layer": "轮廓线", "color": 7},
        )

    # 3. SPLINE B-spline cam profile
    if include_spline:
        cam_pts = [
            (60.0, 105.0, 0.0),
            (85.0, 128.0, 0.0),
            (115.0, 132.0, 0.0),
            (145.0, 120.0, 0.0),
            (158.0, 102.0, 0.0),
        ]
        msp.add_spline(cam_pts, dxfattribs={"layer": "轮廓线", "color": 2})

    # 4. HATCH cross-section fill (ANSI31)
    if include_hatch:
        hatch = msp.add_hatch(dxfattribs={"layer": "剖面层", "color": 7})
        hatch.set_pattern_fill("ANSI31", scale=1.5)
        hatch.paths.add_polyline_path(
            [(22.0, 58.0), (56.0, 58.0), (56.0, 92.0), (22.0, 92.0)],
            is_closed=True,
        )

    # 5. DIMENSION annotations (linear & diameter) with .render()
    if include_dimensions:
        bore = msp.add_circle(
            (110.0, 75.0),
            radius=24.0,
            dxfattribs={"layer": "轮廓线", "color": 7},
        )
        assert bore is not None
        lin_dim = msp.add_linear_dim(
            base=(110.0, 144.0),
            p1=(0.0, 150.0),
            p2=(220.0, 150.0),
            text="总宽 <> mm",
            dimstyle="EZDXF",
            override={"dimtxt": 3.5, "dimclrd": 2, "dimclre": 7, "dimclrt": 2},
            dxfattribs={"layer": "标注层"},
        )
        lin_dim.render()

        dia_dim = msp.add_diameter_dim(
            center=(110.0, 75.0),
            radius=24.0,
            angle=35.0,
            dimstyle="EZDXF",
            override={"dimtxt": 3.5, "dimclrd": 2, "dimclrt": 2},
            dxfattribs={"layer": "标注层"},
        )
        dia_dim.render()

    # 6. Multi-line Chinese MTEXT with AutoCAD formatting codes
    if include_mtext:
        msp.add_mtext(
            r"{\fSimHei|b0|i0;技术要求：\P1. 未注倒角 C2\P2. 表面粗糙度 Ra1.6\P3. 材料：45号钢}",
            dxfattribs={
                "layer": "标注层",
                "color": 7,
                "char_height": 3.2,
                "insert": (14.0, 44.0),
                "width": 115.0,
            },
        )
        msp.add_mtext(
            r"{\fArial|b0|i0;\C2;热处理：调质 HB220-250}",
            dxfattribs={
                "layer": "标注层",
                "color": 2,
                "char_height": 3.0,
                "insert": (14.0, 16.0),
                "width": 115.0,
            },
        )

    return doc


def _count_dark_png_pixels(png_path: Path, luma_thresh: float = 180.0) -> int:
    arr = np.asarray(Image.open(png_path).convert("RGB"), dtype=np.float32)
    luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    return int((luma < luma_thresh).sum())


def test_white_yellow_nearwhite_contrast_on_white_paper(tmp_path: Path) -> None:
    """Verify ACI 7 white, ACI 2 yellow, and 0xF8F8F8 near-white render visibly on white paper."""
    ezdxf = pytest.importorskip("ezdxf")

    # Unit check on remap_color_for_white_paper across CAD torture colors
    assert _hex_luma(remap_color_for_white_paper("#ffffff")) < 0.15
    assert _hex_luma(remap_color_for_white_paper("#f8f8f8")) < 0.15
    assert _hex_luma(remap_color_for_white_paper("#ffff00")) < 0.50
    assert _hex_luma(remap_color_for_white_paper("#00ffff")) < 0.52
    assert _hex_luma(remap_color_for_white_paper("#00ff00")) < 0.52
    assert _hex_luma(remap_color_for_white_paper("#ffffaa")) < 0.52
    assert remap_color_for_white_paper("#f8f8f880").endswith("80")
    assert remap_color_for_white_paper("#ff0000") == "#ff0000"
    assert remap_color_for_white_paper("#0000ff") == "#0000ff"

    # End-to-end DXF -> SVG / PDF / PNG with three separated horizontal bars
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0.0, 30.0), (100.0, 30.0), dxfattribs={"color": 7})  # ACI 7 white
    msp.add_line((0.0, 20.0), (100.0, 20.0), dxfattribs={"color": 2})  # ACI 2 yellow
    msp.add_line((0.0, 10.0), (100.0, 10.0), dxfattribs={"true_color": 0xF8F8F8})  # near-white

    ctx = _Ctx(tmp_path, "contrast", dpi=200)
    art = Artifact.memory("@drawing", doc)
    svg_art = SvgWriteConverter().convert(art, ctx)
    png_art = PngWriteConverter().convert(art, ctx)
    pdf_art = PdfWriteConverter().convert(art, ctx)

    assert svg_art.path is not None and png_art.path is not None and pdf_art.path is not None
    assert pdf_art.path.read_bytes().startswith(b"%PDF-")

    # Inspect SVG background & stroke colors
    svg_text = svg_art.path.read_text(encoding="utf-8")
    assert 'fill="#ffffff"' in svg_text.lower()
    assert "#212830" not in svg_text.lower()
    strokes = re.findall(r"stroke:\s*(#[0-9a-fA-F]{6})", svg_text)
    assert len(strokes) == 3, f"Expected 3 stroke styles, got {strokes}"
    for stroke_hex in strokes:
        assert stroke_hex.lower() not in ("#ffffff", "#f8f8f8", "#ffff00")
        assert _hex_luma(stroke_hex) <= 0.52, f"Low-contrast stroke {stroke_hex} on white paper"

    # Inspect actual rendered PNG pixels via Pillow + NumPy across all 3 horizontal bands
    arr = np.asarray(Image.open(png_art.path).convert("RGB"), dtype=np.float32)
    # White paper corners
    assert tuple(int(v) for v in arr[0, 0]) == (255, 255, 255)
    assert tuple(int(v) for v in arr[-1, -1]) == (255, 255, 255)

    h = arr.shape[0]
    bands = [
        ("ACI 7 white", int(h * 0.05), int(h * 0.35)),
        ("ACI 2 yellow", int(h * 0.35), int(h * 0.65)),
        ("true_color 0xF8F8F8", int(h * 0.65), int(h * 0.95)),
    ]
    for label, y0, y1 in bands:
        band = arr[y0:y1, :, :]
        luma = 0.299 * band[:, :, 0] + 0.587 * band[:, :, 1] + 0.114 * band[:, :, 2]
        dark_px = int((luma < 150.0).sum())
        assert dark_px > 500, (
            f"{label} line vanished or washed out on white PNG (dark_px={dark_px})"
        )
        assert float(luma.min()) < 130.0, f"{label} line too faint (min_luma={luma.min():.1f})"


def test_complex_mechanical_dxf_renders_all_entities_across_svg_pdf_png(tmp_path: Path) -> None:
    """Verify full mechanical DXF (blocks, bulge, spline, hatch, dims, CJK MTEXT) renders intact."""
    pytest.importorskip("ezdxf")

    doc = _build_complex_mechanical_dxf()
    dxf_path = tmp_path / "complex_flange.dxf"
    ctx_save = _Ctx(tmp_path, "complex_flange", dpi=150)
    saved_art = DxfWriteConverter().convert(Artifact.memory("@drawing", doc), ctx_save)
    assert saved_art.path is not None and saved_art.path == dxf_path

    # Re-read through DxfReadConverter to verify full pipeline
    read_art = DxfReadConverter().convert(saved_art, ctx_save)
    svg_art = SvgWriteConverter().convert(read_art, ctx_save)
    pdf_art = PdfWriteConverter().convert(read_art, ctx_save)
    png_art = PngWriteConverter().convert(read_art, ctx_save)

    assert svg_art.path is not None and pdf_art.path is not None and png_art.path is not None
    svg_text = svg_art.path.read_text(encoding="utf-8")
    root = ET.fromstring(svg_text)
    assert root.tag.endswith("svg")
    assert 'fill="#ffffff"' in svg_text.lower()
    assert "#212830" not in svg_text.lower()
    assert svg_text.count("<path") >= 40

    # Ensure NO invisible white / near-white / neon-yellow strokes or fills exist in CSS styles
    style_colors = re.findall(r"(?:stroke|fill):\s*(#[0-9a-fA-F]{6})", svg_text)
    assert style_colors
    for color_hex in style_colors:
        assert color_hex.lower() not in ("#ffffff", "#f8f8f8", "#ffff00")
        assert _hex_luma(color_hex) <= 0.55, f"Washed-out SVG ink color: {color_hex}"

    # Verify PDF output
    pdf_bytes = pdf_art.path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 10_000

    # Verify PNG output: white paper margins, no edge clipping, abundant ink pixels
    arr = np.asarray(Image.open(png_art.path).convert("RGB"))
    assert tuple(int(v) for v in arr[0, 0]) == (255, 255, 255)
    # All 4 outer border rows/cols must be pure white (no clipped geometry)
    assert np.all(arr[0, :, :] == 255)
    assert np.all(arr[-1, :, :] == 255)
    assert np.all(arr[:, 0, :] == 255)
    assert np.all(arr[:, -1, :] == 255)

    full_dark_px = _count_dark_png_pixels(png_art.path)
    assert full_dark_px > 20_000

    # Entity-contribution ablation check: removing any major CAD entity class reduces ink pixels
    for feature_flag in (
        "include_blocks",
        "include_bulge_poly",
        "include_spline",
        "include_hatch",
        "include_dimensions",
        "include_mtext",
    ):
        ablated_doc = _build_complex_mechanical_dxf(**{feature_flag: False})
        ab_ctx = _Ctx(tmp_path / feature_flag, feature_flag, dpi=150)
        ab_png = PngWriteConverter().convert(Artifact.memory("@drawing", ablated_doc), ab_ctx)
        assert ab_png.path is not None
        ab_dark = _count_dark_png_pixels(ab_png.path)
        assert ab_dark < full_dark_px, (
            f"Removing {feature_flag} did not reduce rendered PNG ink "
            f"(full={full_dark_px}, ablated={ab_dark})"
        )


def test_cjk_detection_in_blocks_dimensions_mtext_inline_fonts_and_bigfont(tmp_path: Path) -> None:
    """Verify CJK text in blocks, dimensions, attribs, inline MTEXT fonts, and bigfont styles."""
    ezdxf = pytest.importorskip("ezdxf")

    # 1. CJK text ONLY inside a BLOCK definition
    doc_blk = ezdxf.new("R2010")
    doc_blk.blocks.new("CN_STAMP").add_text("轴套零件", dxfattribs={"height": 5.0})
    doc_blk.modelspace().add_blockref("CN_STAMP", (0.0, 0.0))
    assert _doc_contains_cjk_text(doc_blk) is True

    # 2. CJK text ONLY inside a DIMENSION override & rendered *D block
    doc_dim = ezdxf.new("R2010")
    dim = doc_dim.modelspace().add_linear_dim(
        base=(0.0, 15.0), p1=(0.0, 0.0), p2=(100.0, 0.0), text="总长 <> mm"
    )
    dim.render()
    assert _doc_contains_cjk_text(doc_dim) is True

    # 3. CJK text ONLY inside an INSERT's attached ATTRIB
    doc_att = ezdxf.new("R2010")
    blk_att = doc_att.blocks.new("TAG_BLK")
    blk_att.add_attdef("PART", insert=(0.0, 0.0), dxfattribs={"height": 4.0})
    ins = doc_att.modelspace().add_blockref("TAG_BLK", (10.0, 10.0))
    ins.add_attrib("PART", "法兰盘", insert=(10.0, 10.0), dxfattribs={"height": 4.0})
    assert _doc_contains_cjk_text(doc_att) is True

    # 4. Inline non-CJK / Chinese-named MTEXT fonts (\fArial, \f宋体, \fSimHei) must render real
    #    high-complexity CJK glyph vector paths (never tiny tofu boxes) and restore original text.
    cjk_samples = [
        ("simhei", r"{\fSimHei|b0|i0;技术要求：\P1. 未注倒角 C2\P2. 表面粗糙度 Ra1.6}"),
        ("arial_override", r"{\fArial|b0|i0;技术要求：\P1. 未注倒角 C2\P2. 表面粗糙度 Ra1.6}"),
        ("cn_name_override", r"{\f宋体|b0|i0;技术要求：\P1. 未注倒角 C2\P2. 表面粗糙度 Ra1.6}"),
    ]
    svg_lengths: dict[str, int] = {}
    for label, raw_mtext in cjk_samples:
        doc_mt = ezdxf.new("R2010")
        mt = doc_mt.modelspace().add_mtext(
            raw_mtext,
            dxfattribs={"char_height": 3.5, "insert": (0.0, 0.0), "width": 100.0},
        )
        orig_std_font = doc_mt.styles.get("Standard").dxf.font
        svg_art = SvgWriteConverter().convert(
            Artifact.memory("@drawing", doc_mt), _Ctx(tmp_path, f"mt_{label}")
        )
        assert svg_art.path is not None
        svg_lengths[label] = len(svg_art.path.read_text(encoding="utf-8"))
        # Document must NOT be mutated after export
        assert mt.text == raw_mtext
        assert doc_mt.styles.get("Standard").dxf.font == orig_std_font

    # Real CJK glyph outlines produce much richer SVG path data than 4-edge tofu boxes (< 3500 B)
    for label, length in svg_lengths.items():
        assert length > 8_000, f"MTEXT {label} rendered suspiciously sparse SVG ({length} bytes)"

    # 5. Missing AutoCAD bigfont (hztxt.shx) must fall back to system CJK font and restore attrs
    doc_bf = ezdxf.new("R2010")
    hz_style = doc_bf.styles.new("HZ", dxfattribs={"font": "txt.shx", "bigfont": "hztxt.shx"})
    doc_bf.modelspace().add_text(
        "表面粗糙度 Ra1.6", dxfattribs={"style": "HZ", "height": 5.0, "insert": (0.0, 0.0)}
    )
    svg_bf = SvgWriteConverter().convert(Artifact.memory("@drawing", doc_bf), _Ctx(tmp_path, "bf"))
    assert svg_bf.path is not None
    assert len(svg_bf.path.read_text(encoding="utf-8")) > 5_000
    assert hz_style.dxf.font == "txt.shx"
    assert hz_style.dxf.bigfont == "hztxt.shx"


def test_strict_1_to_1_aspect_ratio_and_centered_margins_svg_pdf_png(tmp_path: Path) -> None:
    """Verify 100x50 mm rect + circle preserve strict 1:1 X/Y aspect ratio and centered margins."""
    ezdxf = pytest.importorskip("ezdxf")

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_lwpolyline(
        [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)],
        close=True,
        dxfattribs={"color": 7},
    )
    msp.add_circle((50.0, 25.0), radius=15.0, dxfattribs={"color": 1})

    ctx = _Ctx(tmp_path, "aspect_100x50", dpi=200)
    art = Artifact.memory("@drawing", doc)
    svg_art = SvgWriteConverter().convert(art, ctx)
    pdf_art = PdfWriteConverter().convert(art, ctx)
    png_art = PngWriteConverter().convert(art, ctx)
    assert svg_art.path is not None and pdf_art.path is not None and png_art.path is not None

    # 1. PNG pixel geometry aspect ratio & centered margin check
    arr = np.asarray(Image.open(png_art.path).convert("RGB"))
    h, w = arr.shape[:2]
    ink_mask = (arr < 240).any(axis=2)
    ys, xs = np.where(ink_mask)
    rect_w = int(xs.max() - xs.min() + 1)
    rect_h = int(ys.max() - ys.min() + 1)
    assert rect_w / rect_h == pytest.approx(2.0, abs=0.02)

    # Centered margins with zero edge clipping
    margin_l = int(xs.min())
    margin_r = int(w - 1 - xs.max())
    margin_t = int(ys.min())
    margin_b = int(h - 1 - ys.max())
    assert min(margin_l, margin_r, margin_t, margin_b) >= 40
    assert abs(margin_l - margin_r) <= 4
    assert abs(margin_t - margin_b) <= 4

    # Red circle must be strictly circular (1:1 aspect ratio)
    red_mask = (arr[:, :, 0] > 180) & (arr[:, :, 1] < 100) & (arr[:, :, 2] < 100)
    rys, rxs = np.where(red_mask)
    circ_w = int(rxs.max() - rxs.min() + 1)
    circ_h = int(rys.max() - rys.min() + 1)
    assert circ_w / circ_h == pytest.approx(1.0, abs=0.02)

    # 2. SVG page & viewBox aspect ratio check (100+10 mm x 50+10 mm = 110x60 mm)
    svg_root = ET.fromstring(svg_art.path.read_text(encoding="utf-8"))
    svg_w = float(svg_root.attrib["width"].replace("mm", ""))
    svg_h = float(svg_root.attrib["height"].replace("mm", ""))
    vb_parts = [float(v) for v in svg_root.attrib["viewBox"].split()]
    vb_ratio = vb_parts[2] / vb_parts[3]
    assert svg_w / svg_h == pytest.approx(110.0 / 60.0, rel=1e-3)
    assert vb_ratio == pytest.approx(svg_w / svg_h, rel=1e-3)

    # 3. PDF MediaBox aspect ratio check (100+12 by 50+12 = 112/62)
    pdf_bytes = pdf_art.path.read_bytes()
    mb = re.search(
        rb"/MediaBox\s*\[\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s*\]",
        pdf_bytes,
    )
    assert mb is not None
    x0, y0, x1, y1 = (float(g) for g in mb.groups())
    assert (x1 - x0) / (y1 - y0) == pytest.approx(112.0 / 62.0, abs=0.02)

    # 4. Small meter-scale drawing (1.0 x 0.5 units) must keep exact aspect ratio in SVG
    doc_small = ezdxf.new("R2010")
    doc_small.modelspace().add_lwpolyline(
        [(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (0.0, 0.5)], close=True, dxfattribs={"color": 7}
    )
    svg_small = SvgWriteConverter().convert(
        Artifact.memory("@drawing", doc_small), _Ctx(tmp_path, "small_m")
    )
    assert svg_small.path is not None
    s_root = ET.fromstring(svg_small.path.read_text(encoding="utf-8"))
    sw = float(s_root.attrib["width"].replace("mm", ""))
    sh = float(s_root.attrib["height"].replace("mm", ""))
    assert sw / sh == pytest.approx(110.0 / 60.0, rel=1e-2)


def test_svg_to_dxf_path_arcs_curves_transforms_text_and_skip_defs(tmp_path: Path) -> None:
    """Verify SVG -> DXF handles A/a arcs (compact flags), T/t curves, transforms, text & defs."""
    pytest.importorskip("ezdxf")

    # Direct unit test of semicircular arc A 50 50 0 0 1 100 0 from (0,0) -> (100,0)
    subpaths = _parse_svg_path_subpaths("M 0 0 A 50 50 0 0 1 100 0")
    assert len(subpaths) == 1
    pts, closed = subpaths[0]
    assert closed is False
    assert len(pts) >= 10
    # Every sampled point must lie on circle centered at (50, 0) with radius 50 in CAD coords
    for px, py in pts:
        dist = math.hypot(px - 50.0, py - 0.0)
        assert dist == pytest.approx(50.0, abs=1e-4)
    # Midpoint must reach the top of the arc (50, +50 in CAD because SVG y=-50 flips to +50)
    assert max(abs(py) for _, py in pts) == pytest.approx(50.0, abs=0.5)

    # Compact unspaced arc flags (00 and 11) + smooth quad T/t + transforms + <defs> skip + <text>
    svg_file = tmp_path / "engineering_arc.svg"
    svg_file.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">
          <defs>
            <clipPath id="cp1"><rect x="0" y="0" width="999" height="999"/></clipPath>
          </defs>
          <g transform="translate(20, 10) scale(2)">
            <path d="M 0 20 A 20 20 0 00 40 20 a 10 10 0 11 20 0 Z"/>
            <path d="M 0 0 Q 10 20 20 0 T 40 0"/>
            <text x="5" y="15" font-size="6">法兰孔 R20</text>
          </g>
        </svg>""",
        encoding="utf-8",
    )

    ctx = _Ctx(tmp_path, "arc_out")
    drawing_art = SvgReadConverter().convert(Artifact.file("svg", svg_file), ctx)
    entities = list(drawing_art.payload.modelspace())

    # Hidden <defs><clipPath><rect> MUST NOT appear -> exactly 3 entities (2 paths + 1 text)
    assert len(entities) == 3
    polylines = [e for e in entities if e.dxftype() == "LWPOLYLINE"]
    texts = [e for e in entities if e.dxftype() == "TEXT"]
    assert len(polylines) == 2
    assert len(texts) == 1
    assert texts[0].dxf.text == "法兰孔 R20"
    assert texts[0].dxf.height == pytest.approx(12.0, abs=1e-6)  # 6 * scale(2)

    # Measure the two native arcs after flattening at the drawing tolerance.
    first, second, closing = polylines[0].virtual_entities()
    assert [first.dxftype(), second.dxftype(), closing.dxftype()] == ["ARC", "ARC", "LINE"]
    assert [first.dxf.radius, second.dxf.radius] == pytest.approx([40, 20])
    assert [v[4] for v in polylines[0]] == pytest.approx([1, -1, 0])
    arc_pts = [p for arc in (first, second) for p in arc.flattening(0.01)]
    assert polylines[0].closed is True
    assert len(arc_pts) >= 20
    # Smooth quadratic Q + T path must be sampled (> 15 vertices)
    quad_pts = list(polylines[1].get_points())
    assert len(quad_pts) >= 20


def test_empty_and_1d_degenerate_dxf_safe_export(tmp_path: Path) -> None:
    """Verify empty DXF and 1D horizontal line DXF export safely without crashes."""
    ezdxf = pytest.importorskip("ezdxf")

    empty_doc = ezdxf.new("R2010")
    ctx_e = _Ctx(tmp_path, "empty_doc", dpi=120)
    svg_e = SvgWriteConverter().convert(Artifact.memory("@drawing", empty_doc), ctx_e)
    pdf_e = PdfWriteConverter().convert(Artifact.memory("@drawing", empty_doc), ctx_e)
    png_e = PngWriteConverter().convert(Artifact.memory("@drawing", empty_doc), ctx_e)
    assert svg_e.path is not None and "<svg" in svg_e.path.read_text(encoding="utf-8")
    assert pdf_e.path is not None and pdf_e.path.read_bytes().startswith(b"%PDF-")
    assert png_e.path is not None and Image.open(png_e.path).size[0] > 0

    line_doc = ezdxf.new("R2010")
    line_doc.modelspace().add_line((0.0, 0.0), (100.0, 0.0), dxfattribs={"color": 7})
    ctx_1d = _Ctx(tmp_path, "line_1d", dpi=120)
    svg_1d = SvgWriteConverter().convert(Artifact.memory("@drawing", line_doc), ctx_1d)
    png_1d = PngWriteConverter().convert(Artifact.memory("@drawing", line_doc), ctx_1d)
    assert svg_1d.path is not None and "<path" in svg_1d.path.read_text(encoding="utf-8")
    assert png_1d.path is not None and _count_dark_png_pixels(png_1d.path) > 100
