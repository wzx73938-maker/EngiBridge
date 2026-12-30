"""Canonical engineering format catalog including the 5 hidden memory hubs."""

from __future__ import annotations

import re
import struct
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

UGRID_BINARY_TAGS = {".lb8", ".lb4", ".b8", ".b4", ".lb8l", ".b8l"}
SniffFn = Callable[[bytes, Path], float]
_TECPLOT_VARS_RE = re.compile(rb"\bVARIABLES\s*=", re.IGNORECASE)
_TECPLOT_ZONE_RE = re.compile(
    rb"\bZONE\b[^\n\r]*\b(?:NODES|N|ELEMENTS|E|ZONETYPE|DATAPACKING|F|I|T)\s*=",
    re.IGNORECASE,
)
_TEXT_COMMENT_PREFIXES: tuple[str, ...] = ("#", "%", "//", "!")


class Category(StrEnum):
    CAD = "cad"
    MESH = "mesh"
    CAE = "cae"
    DRAWING = "drawing"
    DATA = "data"


@dataclass(frozen=True, slots=True)
class FormatSpec:
    id: str
    label: str
    extensions: tuple[str, ...]
    category: Category
    ecosystems: tuple[str, ...]
    description: str
    hidden: bool = False
    multi_file: bool = False
    sniff: SniffFn | None = None


# --------------------------------------------------------------------------- magic sniffers


def _sniff_step(head: bytes, _path: Path) -> float:
    return 0.99 if b"ISO-10303-21" in head[:512] else 0.0


def _sniff_iges(head: bytes, _path: Path) -> float:
    lines = head.splitlines()
    if lines and len(lines[0]) >= 73 and lines[0][72:73] == b"S":
        return 0.96
    return 0.0


def _sniff_brep(head: bytes, _path: Path) -> float:
    return (
        0.95 if b"DBRep_DrawableShape" in head[:256] or b"CASCADE Topology" in head[:256] else 0.0
    )


def _sniff_stl(head: bytes, path: Path) -> float:
    stripped = head.lstrip()
    if stripped.startswith(b"solid") and b"facet" in head[:2048].lower():
        return 0.97
    if len(head) >= 84:
        tri_count = struct.unpack("<I", head[80:84])[0]
        try:
            file_size = path.stat().st_size
        except OSError:
            return 0.0
        if file_size == 84 + tri_count * 50 and tri_count > 0:
            return 0.98
    return 0.0


def _sniff_glb(head: bytes, _path: Path) -> float:
    return 0.99 if head.startswith(b"glTF") else 0.0


def _sniff_ply(head: bytes, _path: Path) -> float:
    return 0.98 if head.startswith((b"ply\n", b"ply\r\n")) else 0.0


def _sniff_off(head: bytes, _path: Path) -> float:
    return 0.94 if head.lstrip().startswith((b"OFF\n", b"OFF\r\n", b"OFF ")) else 0.0


def _sniff_msh_gmsh(head: bytes, _path: Path) -> float:
    return 0.99 if b"$MeshFormat" in head[:512] else 0.0


def _sniff_msh_fluent(head: bytes, _path: Path) -> float:
    text = head.lstrip()
    if text.startswith((b'(0 "', b'(1 "', b"(2 ", b"(10 ", b"(12 ", b"(13 ")):
        return 0.95
    return 0.0


def _sniff_vtk(head: bytes, _path: Path) -> float:
    return 0.98 if b"# vtk DataFile" in head[:128] else 0.0


def _sniff_vtu(head: bytes, _path: Path) -> float:
    return 0.98 if b"<VTKFile" in head[:512] and b"UnstructuredGrid" in head[:512] else 0.0


def _sniff_dxf(head: bytes, _path: Path) -> float:
    lines = [line.strip() for line in head[:1024].splitlines() if line.strip()]
    if len(lines) >= 2 and lines[0] == b"0" and lines[1] == b"SECTION":
        return 0.97
    if head.startswith(b"AutoCAD Binary DXF"):
        return 0.99
    return 0.0


def _sniff_dwg(head: bytes, _path: Path) -> float:
    return 0.99 if head.startswith(b"AC10") else 0.0


def _sniff_svg(head: bytes, _path: Path) -> float:
    lower = head[:1024].lower()
    return 0.95 if b"<svg" in lower else 0.0


def _sniff_pdf(head: bytes, _path: Path) -> float:
    return 0.99 if head.startswith(b"%PDF-") else 0.0


def _sniff_png(head: bytes, _path: Path) -> float:
    return 0.99 if head.startswith(b"\x89PNG\r\n\x1a\n") else 0.0


def _sniff_mat_v5(head: bytes, _path: Path) -> float:
    if len(head) >= 520 and head[512:520] == b"\x89HDF\r\n\x1a\n":
        return 0.0  # That is MAT v7.3 (HDF5)
    if b"MATLAB 5.0 MAT-file" in head[:116]:
        return 0.98
    # Heuristic for MAT v4 (20-byte header: type, mrows, ncols, imagf, namlen)
    if len(head) >= 20 and not head[:6].startswith(b"MATLAB"):
        mopt, mrows, ncols, imagf, namlen = struct.unpack("<5i", head[:20])
        if (
            0 <= mopt <= 4052
            and 0 <= mrows <= 10_000_000
            and 0 <= ncols <= 10_000_000
            and imagf in (0, 1)
            and 1 <= namlen <= 64
        ):
            return 0.85
    return 0.0


def _sniff_mat73(head: bytes, _path: Path) -> float:
    if len(head) >= 520 and head[512:520] == b"\x89HDF\r\n\x1a\n":
        return 0.99
    if b"MATLAB 7.3 MAT-file" in head[:116]:
        return 0.98
    return 0.0


def _sniff_hdf5(head: bytes, _path: Path) -> float:
    return 0.96 if head.startswith(b"\x89HDF\r\n\x1a\n") else 0.0


def _sniff_npy(head: bytes, _path: Path) -> float:
    return 0.99 if head.startswith(b"\x93NUMPY") else 0.0


def _sniff_parquet(head: bytes, _path: Path) -> float:
    return 0.99 if head.startswith(b"PAR1") else 0.0


def _sniff_zip_ext(expected_ext: str) -> SniffFn:
    def _fn(head: bytes, path: Path) -> float:
        if head.startswith(b"PK\x03\x04") and path.suffix.lower() == expected_ext:
            return 0.95
        return 0.0

    return _fn


def _sniff_ole2_ext(*exts: str) -> SniffFn:
    def _fn(head: bytes, path: Path) -> float:
        if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and path.suffix.lower() in exts:
            return 0.97
        return 0.0

    return _fn


def _sniff_amf(head: bytes, path: Path) -> float:
    if b"<amf" in head[:1024].lower():
        return 0.97
    if head.startswith(b"PK\x03\x04") and path.suffix.lower() == ".amf":
        return 0.95
    return 0.0


def _sniff_su2(head: bytes, _path: Path) -> float:
    if not head or b"\x00" in head:
        return 0.0
    upper = head[:4096].upper()
    return 0.97 if b"NDIME=" in upper and (b"NPOIN=" in upper or b"NELEM=" in upper) else 0.0


def _sniff_tecplot(head: bytes, _path: Path) -> float:
    if not head or b"\x00" in head:
        return 0.0
    chunk = head[:4096]
    return 0.97 if (_TECPLOT_VARS_RE.search(chunk) or _TECPLOT_ZONE_RE.search(chunk)) else 0.0


def _sniff_avsucd(head: bytes, _path: Path) -> float:
    if not head or b"\x00" in head:
        return 0.0
    text = head[:4096].decode("utf-8", errors="ignore")
    lines = [
        ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ]
    if len(lines) < 2:
        return 0.0
    hdr = lines[0].split()
    node = lines[1].split()
    if len(hdr) != 5 or len(node) != 4:
        return 0.0
    try:
        counts = [int(t) for t in hdr]
        if counts[0] <= 0 or counts[1] <= 0 or any(c < 0 for c in counts[2:]):
            return 0.0
        int(node[0])
        float(node[1])
        float(node[2])
        float(node[3])
    except ValueError:
        return 0.0
    return 0.91


def _decode_head_text(head: bytes) -> str | None:
    if not head or b"\x00" in head:
        return None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return head.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def _sniff_tsv(head: bytes, _path: Path) -> float:
    text = _decode_head_text(head)
    if text is None:
        return 0.0
    lines = [ln for ln in text.splitlines() if ln.strip()][:8]
    if len(lines) < 2:
        return 0.0
    tabs = [ln.count("\t") for ln in lines]
    return 0.92 if tabs[0] >= 1 and all(c == tabs[0] for c in tabs[1:]) else 0.0


def _is_float_token(tok: str) -> bool:
    s = tok.strip()
    if not s:
        return True
    try:
        float(s)
        return True
    except ValueError:
        return False


def _sniff_numeric_text(head: bytes, *, reject_tecplot: bool) -> float:
    if reject_tecplot and _sniff_tecplot(head, Path()) > 0.0:
        return 0.0
    text = _decode_head_text(head)
    if text is None:
        return 0.0
    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith(_TEXT_COMMENT_PREFIXES)
    ]
    if len(lines) < 2:
        return 0.0
    if len(head) >= 4096 and len(lines) > 2:
        lines = lines[:-1]
    sample = lines[1:8] if len(lines) >= 3 else lines[:8]
    delim: str | None = None
    for cand in ("\t", ",", ";"):
        cnts = [ln.count(cand) for ln in sample if ln]
        if cnts and cnts[0] >= 1 and all(c == cnts[0] for c in cnts):
            delim = cand
            break
    numeric_rows: list[list[str]] = []
    for ln in lines[:10]:
        parts = ln.split() if delim is None else [p.strip() for p in ln.split(delim)]
        if parts and all(_is_float_token(p) for p in parts):
            numeric_rows.append(parts)
    if len(numeric_rows) < 2:
        return 0.0
    width = len(numeric_rows[0])
    if width >= 1 and all(len(r) == width for r in numeric_rows):
        return 0.90 if reject_tecplot else 0.88
    return 0.0


def _sniff_txt_table(head: bytes, _path: Path) -> float:
    return _sniff_numeric_text(head, reject_tecplot=False)


def _sniff_dat_table(head: bytes, _path: Path) -> float:
    return _sniff_numeric_text(head, reject_tecplot=True)


# --------------------------------------------------------------------------- catalog


_SPECS: tuple[FormatSpec, ...] = (
    # Hidden memory hubs (5)
    FormatSpec(
        "@table", "数据表格枢纽", (), Category.DATA, (), "内存科学计算数据枢纽", hidden=True
    ),
    FormatSpec("@trimesh", "表面网格枢纽", (), Category.MESH, (), "内存三角网格枢纽", hidden=True),
    FormatSpec("@mesh", "仿真网格枢纽", (), Category.CAE, (), "内存有限元网格枢纽", hidden=True),
    FormatSpec("@shape", "实体几何枢纽", (), Category.CAD, (), "内存 B-Rep 几何枢纽", hidden=True),
    FormatSpec(
        "@drawing", "二维图纸枢纽", (), Category.DRAWING, (), "内存工程图纸枢纽", hidden=True
    ),
    # CAD (10)
    FormatSpec(
        "step",
        "STEP AP242",
        (".step", ".stp"),
        Category.CAD,
        ("通用", "SolidWorks", "CATIA"),
        "国际标准中性三维 B-Rep 实体格式",
        sniff=_sniff_step,
    ),
    FormatSpec(
        "iges",
        "IGES",
        (".iges", ".igs"),
        Category.CAD,
        ("通用",),
        "通用三维曲面与实体交换格式",
        sniff=_sniff_iges,
    ),
    FormatSpec(
        "brep",
        "OpenCASCADE BREP",
        (".brep", ".brp"),
        Category.CAD,
        ("OpenCASCADE", "FreeCAD"),
        "OpenCASCADE 原生精确拓扑几何",
        sniff=_sniff_brep,
    ),
    FormatSpec(
        "x_t",
        "Parasolid",
        (".x_t",),
        Category.CAD,
        ("Parasolid", "SolidWorks"),
        "Parasolid 几何内核交换格式",
    ),
    FormatSpec(
        "sldprt",
        "SOLIDWORKS 零件",
        (".sldprt",),
        Category.CAD,
        ("SolidWorks",),
        "SOLIDWORKS 原生单零件工程模型",
        sniff=_sniff_ole2_ext(".sldprt"),
    ),
    FormatSpec(
        "sldasm",
        "SOLIDWORKS 装配体",
        (".sldasm",),
        Category.CAD,
        ("SolidWorks",),
        "SOLIDWORKS 原生多零件装配模型",
        sniff=_sniff_ole2_ext(".sldasm"),
    ),
    FormatSpec(
        "slddrw",
        "SOLIDWORKS 工程图",
        (".slddrw",),
        Category.DRAWING,
        ("SolidWorks",),
        "SOLIDWORKS 原生二维工程图纸",
        sniff=_sniff_ole2_ext(".slddrw"),
    ),
    FormatSpec(
        "catpart",
        "CATIA V5 零件",
        (".catpart",),
        Category.CAD,
        ("CATIA V5",),
        "CATIA V5 原生单零件模型",
    ),
    FormatSpec(
        "catproduct",
        "CATIA V5 装配体",
        (".catproduct",),
        Category.CAD,
        ("CATIA V5",),
        "CATIA V5 原生产品装配模型",
    ),
    FormatSpec(
        "fcstd",
        "FreeCAD 文档",
        (".fcstd",),
        Category.CAD,
        ("FreeCAD",),
        "FreeCAD 开源三维参数化工程文件",
        sniff=_sniff_zip_ext(".fcstd"),
    ),
    # 3D Mesh (7)
    FormatSpec(
        "stl",
        "STL 网格",
        (".stl",),
        Category.MESH,
        ("3D 打印", "通用"),
        "三维三角面片表面网格格式",
        sniff=_sniff_stl,
    ),
    FormatSpec(
        "obj",
        "Wavefront OBJ",
        (".obj",),
        Category.MESH,
        ("通用",),
        "轻量化多边形网格与法线格式",
    ),
    FormatSpec(
        "ply",
        "PLY 点云/网格",
        (".ply",),
        Category.MESH,
        ("三维扫描", "点云"),
        "扫描点云与三角网格通用存储",
        sniff=_sniff_ply,
    ),
    FormatSpec(
        "off",
        "OFF 几何网格",
        (".off",),
        Category.MESH,
        ("学术", "通用"),
        "几何处理与学术标准多边形网格",
        sniff=_sniff_off,
    ),
    FormatSpec(
        "3mf",
        "3MF 增材制造",
        (".3mf",),
        Category.MESH,
        ("3D 打印",),
        "含单位与拓扑信息的现代 3D 打印格式",
        sniff=_sniff_zip_ext(".3mf"),
    ),
    FormatSpec(
        "glb",
        "glTF Binary (GLB)",
        (".glb",),
        Category.MESH,
        ("Web3D",),
        "单文件轻量化实时三维展示格式",
        sniff=_sniff_glb,
    ),
    FormatSpec(
        "gltf",
        "glTF 2.0",
        (".gltf",),
        Category.MESH,
        ("Web3D",),
        "JSON 描述与独立二进制缓冲区的三维格式",
        multi_file=True,
    ),
    FormatSpec(
        "amf",
        "AMF 增材制造",
        (".amf",),
        Category.MESH,
        ("3D 打印", "通用"),
        "ISO/ASTM 52915 增材制造三维网格与色彩格式",
        sniff=_sniff_amf,
    ),
    # CAE Simulation Mesh
    FormatSpec(
        "msh_gmsh",
        "Gmsh 网格",
        (".msh",),
        Category.CAE,
        ("Gmsh",),
        "Gmsh 有限元仿真体/面网格",
        sniff=_sniff_msh_gmsh,
    ),
    FormatSpec(
        "msh_fluent",
        "ANSYS Fluent 网格",
        (".msh",),
        Category.CAE,
        ("ANSYS Fluent",),
        "ANSYS Fluent 计算流体力学网格",
        sniff=_sniff_msh_fluent,
    ),
    FormatSpec(
        "vtk",
        "VTK Legacy",
        (".vtk",),
        Category.CAE,
        ("ParaView",),
        "经典科学计算可视化仿真网格",
        sniff=_sniff_vtk,
    ),
    FormatSpec(
        "vtu",
        "VTK Unstructured",
        (".vtu",),
        Category.CAE,
        ("ParaView",),
        "ParaView 非结构化有限元 XML 网格",
        sniff=_sniff_vtu,
    ),
    FormatSpec(
        "xdmf",
        "XDMF",
        (".xdmf", ".xmf"),
        Category.CAE,
        ("ParaView", "FEniCS"),
        "单网格 XDMF，导出时将数据内嵌至 XML",
        sniff=lambda head, _: 0.98 if b"<xdmf" in head[:1024].lower() else 0.0,
    ),
    FormatSpec(
        "netgen",
        "Netgen VOL",
        (".vol",),
        Category.CAE,
        ("Netgen", "NGSolve"),
        "Netgen 文本网格，包含单元区域及边界编号",
        sniff=lambda head, _: 0.98 if head.lstrip().startswith(b"mesh3d") else 0.0,
    ),
    FormatSpec(
        "ugrid",
        "AFLR UGRID",
        (".ugrid",),
        Category.CAE,
        ("AFLR", "CFD"),
        "ASCII 非结构化网格，包含三角形与四边形边界编号",
    ),
    FormatSpec(
        "ugrid_binary",
        "AFLR UGRID 二进制 (LB8)",
        (".ugrid",),
        Category.CAE,
        ("AFLR", "CFD"),
        "读取 C 二进制网格，导出小端双精度 .lb8.ugrid",
        sniff=lambda _, p: 0.85 if Path(p.stem).suffix.lower() in UGRID_BINARY_TAGS else 0.0,
    ),
    FormatSpec(
        "medit",
        "Medit Mesh",
        (".mesh", ".meshb"),
        Category.CAE,
        ("MEDIT", "FreeFEM"),
        "Medit 网格与整数区域标记",
        sniff=lambda head, _: 0.98 if b"MeshVersionFormatted" in head[:1024] else 0.0,
    ),
    FormatSpec(
        "inp",
        "Abaqus INP",
        (".inp",),
        Category.CAE,
        ("Abaqus",),
        "Abaqus 有限元求解器输入网格",
    ),
    FormatSpec(
        "cdb",
        "ANSYS MAPDL CDB",
        (".cdb",),
        Category.CAE,
        ("ANSYS MAPDL",),
        "ANSYS 经典求解器数据库网格归档",
    ),
    FormatSpec(
        "cgns",
        "CGNS 通用流场网格",
        (".cgns",),
        Category.CAE,
        ("CFD 通用",),
        "多 Base 结构化与非结构化网格、线性和二次单元、节点场与单元场",
        sniff=_sniff_hdf5,
    ),
    FormatSpec(
        "med",
        "Salome MED",
        (".med",),
        Category.CAE,
        ("Salome", "Code_Aster"),
        "Salome / Code_Aster 有限元交换网格",
        sniff=_sniff_hdf5,
    ),
    FormatSpec(
        "bdf",
        "Nastran BDF",
        (".bdf", ".nas"),
        Category.CAE,
        ("Nastran", "COMSOL 导入"),
        "Nastran 求解器与 COMSOL 兼容输入网格",
    ),
    FormatSpec(
        "su2",
        "SU2 CFD 网格",
        (".su2",),
        Category.CAE,
        ("SU2", "CFD"),
        "开源 SU2 计算流体力学网格格式",
        sniff=_sniff_su2,
    ),
    FormatSpec(
        "avsucd",
        "AVS-UCD 网格",
        (".avs",),
        Category.CAE,
        ("ParaView", "AVS"),
        "通用非结构化单元与节点/单元物理场交换格式",
        sniff=_sniff_avsucd,
    ),
    FormatSpec(
        "tecplot",
        "Tecplot ASCII 网格",
        (".dat",),
        Category.CAE,
        ("Tecplot", "CFD"),
        "Tecplot 有限元网格与流场数据（与数值 DAT 自动区分）",
        sniff=_sniff_tecplot,
    ),
    # 2D Drawing (5)
    FormatSpec(
        "dxf",
        "AutoCAD DXF",
        (".dxf",),
        Category.DRAWING,
        ("AutoCAD", "通用"),
        "开源二维工程图纸矢量交换格式",
        sniff=_sniff_dxf,
    ),
    FormatSpec(
        "dwg",
        "AutoCAD DWG",
        (".dwg",),
        Category.DRAWING,
        ("AutoCAD",),
        "AutoCAD 原生二进制工程图纸",
        sniff=_sniff_dwg,
    ),
    FormatSpec(
        "svg",
        "SVG 矢量图",
        (".svg",),
        Category.DRAWING,
        ("矢量通用",),
        "可缩放二维矢量工程图形",
        sniff=_sniff_svg,
    ),
    FormatSpec(
        "pdf",
        "PDF 文档与图纸",
        (".pdf",),
        Category.DRAWING,
        ("审图出图",),
        "可移植文档、扫描件或矢量工程图纸",
        sniff=_sniff_pdf,
    ),
    FormatSpec(
        "png",
        "PNG 预览图",
        (".png",),
        Category.DRAWING,
        ("图片预览",),
        "高清位图工程图纸预览",
        sniff=_sniff_png,
    ),
    FormatSpec(
        "docx",
        "Word 文档",
        (".docx",),
        Category.DRAWING,
        ("Microsoft Word",),
        "Office Open XML 文档",
        sniff=_sniff_zip_ext(".docx"),
    ),
    FormatSpec(
        "txt", "纯文本", (".txt",), Category.DRAWING, ("记事本",), "Unicode 或 GB18030 文本"
    ),
    FormatSpec(
        "jpg",
        "JPEG 图片",
        (".jpg", ".jpeg"),
        Category.DRAWING,
        ("图片预览",),
        "JPEG 照片",
        sniff=lambda head, _: 0.99 if head.startswith(b"\xff\xd8\xff") else 0.0,
    ),
    FormatSpec(
        "tiff",
        "TIFF 图片",
        (".tiff", ".tif"),
        Category.DRAWING,
        ("扫描件",),
        "单页或多页 TIFF",
        sniff=lambda head, _: 0.99 if head.startswith((b"II*\0", b"MM\0*")) else 0.0,
    ),
    # Scientific & Engineering Data (9)
    FormatSpec(
        "mat",
        "MATLAB MAT (v4~v7.2)",
        (".mat",),
        Category.DATA,
        ("MATLAB",),
        "MATLAB 经典数值矩阵数据文件",
        sniff=_sniff_mat_v5,
    ),
    FormatSpec(
        "mat73",
        "MATLAB MAT v7.3 (HDF5)",
        (".mat",),
        Category.DATA,
        ("MATLAB",),
        "基于 HDF5 存储的 MATLAB v7.3 数据文件",
        sniff=_sniff_mat73,
    ),
    FormatSpec(
        "csv",
        "CSV 表格",
        (".csv",),
        Category.DATA,
        ("Excel", "通用"),
        "逗号分隔纯文本工程数据表",
    ),
    FormatSpec(
        "xlsx",
        "Excel 工作簿",
        (".xlsx",),
        Category.DATA,
        ("Excel",),
        "多工作表结构化电子表格",
        sniff=_sniff_zip_ext(".xlsx"),
    ),
    FormatSpec(
        "json",
        "JSON 数据",
        (".json",),
        Category.DATA,
        ("通用",),
        "结构化轻量文本交换数据",
    ),
    FormatSpec(
        "hdf5",
        "HDF5 科学数据",
        (".h5", ".hdf5"),
        Category.DATA,
        ("HDF5",),
        "分层多维科学数值数组容器",
        sniff=_sniff_hdf5,
    ),
    FormatSpec(
        "npy",
        "NumPy NPY",
        (".npy",),
        Category.DATA,
        ("NumPy",),
        "单数组二进制 NumPy 数值文件",
        sniff=_sniff_npy,
    ),
    FormatSpec(
        "npz",
        "NumPy NPZ",
        (".npz",),
        Category.DATA,
        ("NumPy",),
        "压缩多数组 NumPy 归档文件",
        sniff=_sniff_zip_ext(".npz"),
    ),
    FormatSpec(
        "parquet",
        "Apache Parquet",
        (".parquet",),
        Category.DATA,
        ("Pandas", "大数据"),
        "高压缩列式工程实验数据存储",
        sniff=_sniff_parquet,
    ),
    FormatSpec(
        "tsv",
        "TSV 制表符表格",
        (".tsv",),
        Category.DATA,
        ("Excel", "通用"),
        "制表符分隔纯文本工程数据表",
        sniff=_sniff_tsv,
    ),
    FormatSpec(
        "txt_table",
        "TXT 数值数据表",
        (".txt",),
        Category.DATA,
        ("MATLAB", "Origin", "通用"),
        "空格或分隔符排版的纯文本工程数值矩阵",
        sniff=_sniff_txt_table,
    ),
    FormatSpec(
        "dat_table",
        "DAT 数值数据表",
        (".dat",),
        Category.DATA,
        ("Origin", "COMSOL", "通用"),
        "通用科研实验纯文本数值表格（自动区分 Tecplot 网格）",
        sniff=_sniff_dat_table,
    ),
)


class FormatCatalog:
    """Read-only registry of all supported formats and hidden hubs."""

    def __init__(self, specs: tuple[FormatSpec, ...] = _SPECS) -> None:
        self._by_id: dict[str, FormatSpec] = {}
        self._by_ext: dict[str, list[FormatSpec]] = {}
        for spec in specs:
            if spec.id in self._by_id:
                raise ValueError(f"Duplicate format id: {spec.id}")
            self._by_id[spec.id] = spec
            for ext in spec.extensions:
                self._by_ext.setdefault(ext.lower(), []).append(spec)

    def get(self, format_id: str) -> FormatSpec:
        try:
            return self._by_id[format_id]
        except KeyError as exc:
            raise KeyError(f"Unknown format id: {format_id}") from exc

    def contains(self, format_id: str) -> bool:
        return format_id in self._by_id

    def all(self) -> tuple[FormatSpec, ...]:
        return tuple(self._by_id.values())

    def public_formats(self) -> tuple[FormatSpec, ...]:
        return tuple(spec for spec in self._by_id.values() if not spec.hidden)

    def by_extension(self, ext: str) -> tuple[FormatSpec, ...]:
        key = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        return tuple(self._by_ext.get(key, ()))


CATALOG = FormatCatalog()
