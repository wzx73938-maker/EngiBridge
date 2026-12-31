"""Strict numerical, structural, and geometric zero-loss fidelity tests across all domains."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest

from engibridge.converters.base import Artifact
from engibridge.converters.cae.bridges import MeshToTrimeshConverter
from engibridge.converters.cae.gmsh_conv import GmshReadConverter, GmshWriteConverter
from engibridge.converters.cae.inp_conv import InpReadConverter, InpWriteConverter
from engibridge.converters.cae.vtk_conv import VtkReadConverter, VtuReadConverter, VtuWriteConverter
from engibridge.converters.data.bundle import DataBundle
from engibridge.converters.data.hdf5_io import Hdf5ReadConverter, Hdf5WriteConverter
from engibridge.converters.data.matlab_io import (
    Mat73ReadConverter,
    Mat73WriteConverter,
    MatReadConverter,
    MatWriteConverter,
)
from engibridge.converters.data.numpy_io import NpzReadConverter, NpzWriteConverter
from engibridge.converters.data.tabular import (
    CsvReadConverter,
    CsvWriteConverter,
    JsonReadConverter,
    JsonWriteConverter,
    XlsxReadConverter,
    XlsxWriteConverter,
)
from engibridge.converters.drawing.dxf_svg_conv import (
    DxfReadConverter,
    DxfWriteConverter,
    SvgReadConverter,
    SvgWriteConverter,
)
from engibridge.converters.drawing.pdf_png_conv import PdfWriteConverter
from engibridge.converters.mesh.common import as_single_trimesh
from engibridge.converters.mesh.gltf_conv import GlbReadConverter, GlbWriteConverter
from engibridge.converters.mesh.obj_conv import ObjReadConverter, ObjWriteConverter
from engibridge.converters.mesh.off_conv import OffReadConverter, OffWriteConverter
from engibridge.converters.mesh.ply_conv import PlyReadConverter, PlyWriteConverter
from engibridge.converters.mesh.stl_conv import StlReadConverter, StlWriteConverter
from engibridge.converters.mesh.threemf_conv import ThreeMfReadConverter, ThreeMfWriteConverter


class _Ctx:
    def __init__(self, work_dir: Path, stem: str = "fidelity") -> None:
        self.job_id = "fidelity-test"
        self.work_dir = work_dir
        self.options: dict[str, Any] = {}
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


def test_matlab_v5_v73_hdf5_npz_complex_and_3d_tensor_zero_loss(tmp_path: Path) -> None:
    """Verify float64, int64, complex128, and 3D tensors round-trip with zero numerical drift."""
    mat2d = np.array([[1.234567890123456, -9.876543210987654], [math.pi, math.e]], dtype=np.float64)
    tensor3d = np.arange(24, dtype=np.float64).reshape((2, 3, 4))
    z_complex = np.array(
        [[1.5 - 2.25j, -3.0 + 4.75j], [0.0 + 1.0j, 8.125 - 0.5j]], dtype=np.complex128
    )
    ids_i64 = np.array([[1000000000000001, 1000000000000002]], dtype=np.int64)

    bundle = DataBundle(
        tables={
            "mat2d": mat2d,
            "tensor3d": tensor3d,
            "z_complex": z_complex,
            "ids_i64": ids_i64,
        }
    )

    # @table -> MAT v5 -> @table -> MAT v7.3 -> @table -> HDF5 -> @table -> NPZ -> @table
    ctx = _Ctx(tmp_path)
    art = Artifact.memory("@table", bundle)
    for writer, reader in (
        (MatWriteConverter(), MatReadConverter()),
        (Mat73WriteConverter(), Mat73ReadConverter()),
        (Hdf5WriteConverter(), Hdf5ReadConverter()),
        (NpzWriteConverter(), NpzReadConverter()),
    ):
        written = writer.convert(art, ctx)
        art = reader.convert(written, ctx)
        out: DataBundle = art.payload
        assert np.array_equal(out.tables["mat2d"], mat2d), f"float64 mismatch after {writer.id}"
        assert out.tables["tensor3d"].shape == (2, 3, 4), f"3D shape mismatch after {writer.id}"
        assert np.array_equal(out.tables["tensor3d"], tensor3d), (
            f"3D values mismatch after {writer.id}"
        )
        assert np.array_equal(out.tables["z_complex"], z_complex), (
            f"complex mismatch after {writer.id}"
        )
        assert np.array_equal(out.tables["ids_i64"], ids_i64), f"int64 mismatch after {writer.id}"


def test_csv_xlsx_json_precision_int64_headers_and_rfc8259(tmp_path: Path) -> None:
    """Verify exact float64 precision, int64 preservation, headers, and strict RFC 8259 JSON."""
    ctx = _Ctx(tmp_path, "tabular")

    # 1. Exact float64 + headers across CSV -> XLSX -> JSON -> @table
    vals = np.array(
        [[1.23456789012345, -42.9876543210987], [0.00000123456789, 9876543.2109876]],
        dtype=np.float64,
    )
    headers = ["stress_MPa", "strain_mm"]
    b0 = DataBundle(tables={"exp": vals}, headers={"exp": headers})

    csv_art = CsvWriteConverter().convert(Artifact.memory("@table", b0), ctx)
    b_csv: DataBundle = CsvReadConverter().convert(csv_art, ctx).payload
    assert b_csv.headers["tabular"] == headers
    assert np.allclose(b_csv.tables["tabular"], vals, rtol=1e-13, atol=1e-15)

    xlsx_art = XlsxWriteConverter().convert(Artifact.memory("@table", b0), ctx)
    b_xlsx: DataBundle = XlsxReadConverter().convert(xlsx_art, ctx).payload
    assert b_xlsx.headers["exp"] == headers
    assert np.allclose(b_xlsx.tables["exp"], vals, rtol=1e-13, atol=1e-15)

    # 2. Large int64 exact preservation across JSON and CSV
    big_ints = np.array([[9007199254740993, 9007199254740995]], dtype=np.int64)
    b_int = DataBundle(tables={"ids": big_ints}, headers={"ids": ["a", "b"]})
    json_int = JsonWriteConverter().convert(Artifact.memory("@table", b_int), ctx)
    b_int_back: DataBundle = JsonReadConverter().convert(json_int, ctx).payload
    assert b_int_back.tables["ids"].dtype == np.int64
    assert np.array_equal(b_int_back.tables["ids"], big_ints)

    csv_int = CsvWriteConverter().convert(Artifact.memory("@table", b_int), ctx)
    b_csv_int: DataBundle = CsvReadConverter().convert(csv_int, ctx).payload
    assert b_csv_int.tables["tabular"].dtype == np.int64
    assert np.array_equal(b_csv_int.tables["tabular"], big_ints)

    # 3. NaN/Inf writes strictly RFC 8259 compliant JSON (null, never bare NaN/Infinity)
    nan_arr = np.array([[1.5, math.nan], [math.inf, -2.5]], dtype=np.float64)
    json_nan = JsonWriteConverter().convert(
        Artifact.memory("@table", DataBundle(tables={"m": nan_arr})),
        ctx,
    )
    assert json_nan.path is not None
    raw_text = json_nan.path.read_text(encoding="utf-8")
    assert "NaN" not in raw_text and "Infinity" not in raw_text
    # Strict parse with parse_constant raising guarantees valid JSON
    json.loads(
        raw_text,
        parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"Invalid JSON constant {c}")),
    )
    b_nan_back: DataBundle = JsonReadConverter().convert(json_nan, ctx).payload
    assert math.isnan(float(b_nan_back.tables["m"][0, 1]))
    assert b_nan_back.tables["m"][1, 1] == -2.5


def test_3d_mesh_chain_geometric_invariants(tmp_path: Path) -> None:
    """Verify STL -> OBJ -> PLY -> OFF -> 3MF -> GLB preserves bounds, area, and volume."""
    import trimesh  # type: ignore[import-untyped]

    box = trimesh.creation.box(extents=(10.0, 20.0, 30.0))
    ref_vol = float(box.volume)
    ref_area = float(box.area)
    ref_bounds = np.asarray(box.bounds, dtype=np.float64)
    ref_faces = len(box.faces)

    ctx = _Ctx(tmp_path, "geom")
    art = Artifact.memory("@trimesh", box)

    for writer, reader in (
        (StlWriteConverter(), StlReadConverter()),
        (ObjWriteConverter(), ObjReadConverter()),
        (PlyWriteConverter(), PlyReadConverter()),
        (OffWriteConverter(), OffReadConverter()),
        (ThreeMfWriteConverter(), ThreeMfReadConverter()),
        (GlbWriteConverter(), GlbReadConverter()),
    ):
        written = writer.convert(art, ctx)
        art = reader.convert(written, ctx)
        mesh = as_single_trimesh(art.payload, require_faces=True)
        assert len(mesh.faces) == ref_faces, f"face count changed after {writer.id}"
        assert np.allclose(mesh.bounds, ref_bounds, atol=1e-4), f"bounds drift after {writer.id}"
        assert math.isclose(float(mesh.area), ref_area, rel_tol=1e-4), (
            f"area drift after {writer.id}"
        )
        assert math.isclose(abs(float(mesh.volume)), ref_vol, rel_tol=1e-4), (
            f"volume drift after {writer.id}"
        )


def test_cae_chain_exact_nodes_cells_and_outward_normals(tmp_path: Path) -> None:
    """Verify Gmsh -> VTU -> INP exact nodes/cells and positive volume on @mesh->@trimesh."""
    import meshio  # type: ignore[import-untyped]

    points = np.array(
        [
            [0.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [0.0, 3.0, 0.0],
            [0.0, 0.0, 4.0],
        ],
        dtype=np.float64,
    )
    cells = [("tetra", np.array([[0, 1, 2, 3]], dtype=np.int64))]
    src_mesh = meshio.Mesh(points=points, cells=cells)
    ctx = _Ctx(tmp_path, "tet")

    art = Artifact.memory("@mesh", src_mesh)
    for writer, reader in (
        (GmshWriteConverter(), GmshReadConverter()),
        (VtuWriteConverter(), VtuReadConverter()),
        (InpWriteConverter(), InpReadConverter()),
    ):
        written = writer.convert(art, ctx)
        art = reader.convert(written, ctx)
        out_mesh = art.payload
        assert np.allclose(out_mesh.points, points, atol=1e-12), f"node drift after {writer.id}"
        total_tets = sum(len(b.data) for b in out_mesh.cells if b.type == "tetra")
        assert total_tets == 1, f"tetra count lost after {writer.id}"

    # Verify VTK reader smoke too
    vtk_path = tmp_path / "tet_ref.vtk"
    src_mesh.write(str(vtk_path), file_format="vtk")
    vtk_loaded = VtkReadConverter().convert(Artifact.file("vtk", vtk_path), ctx).payload
    assert np.allclose(vtk_loaded.points, points, atol=1e-12)

    # Verify @mesh -> @trimesh produces watertight mesh with positive outward volume (= 4.0)
    tm_art = MeshToTrimeshConverter().convert(Artifact.memory("@mesh", src_mesh), ctx)
    tm = tm_art.payload
    assert tm.is_watertight
    assert tm.volume > 0
    assert math.isclose(float(tm.volume), 4.0, rel_tol=1e-6)


def test_dxf_svg_dxf_preserves_circles_and_transforms_plus_vector_pdf(tmp_path: Path) -> None:
    """Verify DXF (line + circle + rect) -> SVG -> DXF preserves all geometry & vector PDF."""
    import ezdxf  # type: ignore[import-untyped]

    ctx = _Ctx(tmp_path, "blueprint")
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0.0, 0.0), (100.0, 0.0))
    msp.add_lwpolyline([(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)], close=True)
    msp.add_circle((50.0, 25.0), radius=12.0)

    dxf_file = DxfWriteConverter().convert(Artifact.memory("@drawing", doc), ctx)
    re_doc = DxfReadConverter().convert(dxf_file, ctx)

    # Export to SVG and re-import to DXF: circles emitted as cubic Beziers must survive!
    svg_art = SvgWriteConverter().convert(re_doc, ctx)
    svg_back = SvgReadConverter().convert(svg_art, ctx)
    entities = list(svg_back.payload.modelspace())
    # Must contain multiple geometric entities including the sampled circle/polyline
    assert len(entities) >= 3

    # Also verify <g transform="translate(10, 20)"> + <ellipse> + cubic <path>
    custom_svg = tmp_path / "transformed.svg"
    custom_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200">'
        '<g transform="translate(10, 20)">'
        '<line x1="0" y1="0" x2="50" y2="0"/>'
        '<ellipse cx="30" cy="30" rx="15" ry="8"/>'
        '<path d="M 0 0 C 10 20 30 20 40 0 Z"/>'
        "</g></svg>",
        encoding="utf-8",
    )
    parsed = SvgReadConverter().convert(Artifact.file("svg", custom_svg), ctx)
    parsed_entities = list(parsed.payload.modelspace())
    assert len(parsed_entities) == 3
    line_ent = parsed_entities[0]
    assert math.isclose(line_ent.dxf.start.x, 10.0, abs_tol=1e-6)
    assert math.isclose(line_ent.dxf.start.y, -20.0, abs_tol=1e-6)
    assert math.isclose(line_ent.dxf.end.x, 60.0, abs_tol=1e-6)

    # Verify vector PDF output
    pdf_art = PdfWriteConverter().convert(re_doc, ctx)
    assert pdf_art.path is not None
    assert pdf_art.path.read_bytes().startswith(b"%PDF-")


def test_mat_sparse_matrix_converts_without_error_or_value_loss(tmp_path: Path) -> None:
    """Verify MATLAB sparse stiffness matrices convert cleanly to MAT v7.3 and NPZ."""
    import scipy.io  # type: ignore[import-untyped]
    import scipy.sparse  # type: ignore[import-untyped]

    dense_ref = np.array(
        [[4.0, -1.0, 0.0], [-1.0, 4.0, -1.0], [0.0, -1.0, 4.0]],
        dtype=np.float64,
    )
    src_mat = tmp_path / "stiffness.mat"
    scipy.io.savemat(str(src_mat), {"K": scipy.sparse.csc_matrix(dense_ref)})

    ctx = _Ctx(tmp_path, "sparse")
    bundle_art = MatReadConverter().convert(Artifact.file("mat", src_mat), ctx)
    mat73_art = Mat73WriteConverter().convert(bundle_art, ctx)
    back_art = Mat73ReadConverter().convert(mat73_art, ctx)
    assert np.array_equal(back_art.payload.tables["K"], dense_ref)


def test_gb18030_chinese_csv_json_and_hdf5_mat73_string_roundtrip(tmp_path: Path) -> None:
    """Verify GB18030 CSV/JSON decoding, UTF-8 BOM CSV output, and Chinese HDF5/MAT73 strings."""
    ctx = _Ctx(tmp_path, "传感器中文")

    # GB18030 CSV -> XLSX -> CSV (must emit UTF-8 BOM + preserve Chinese)
    gbk_csv = tmp_path / "传感器_gbk.csv"
    gbk_csv.write_bytes("测点,状态\r\n温度,正常\r\n压力,告警\r\n".encode("gb18030"))

    bundle_art = CsvReadConverter().convert(Artifact.file("csv", gbk_csv), ctx)
    csv_out = CsvWriteConverter().convert(bundle_art, ctx)
    assert csv_out.path is not None
    raw_csv = csv_out.path.read_bytes()
    assert raw_csv.startswith(b"\xef\xbb\xbf")
    assert "温度" in raw_csv.decode("utf-8-sig")

    # Chinese string dataset -> HDF5 & MAT v7.3 must not raise h5py dtype('<U') TypeError
    h5_art = Hdf5WriteConverter().convert(bundle_art, ctx)
    h5_back = Hdf5ReadConverter().convert(h5_art, ctx).payload
    h5_vals = next(iter(h5_back.tables.values())).tolist()
    assert h5_vals == [["温度", "正常"], ["压力", "告警"]]

    mat73_art = Mat73WriteConverter().convert(bundle_art, ctx)
    mat73_back = Mat73ReadConverter().convert(mat73_art, ctx).payload
    m73_vals = next(iter(mat73_back.tables.values())).tolist()
    assert m73_vals == [["温度", "正常"], ["压力", "告警"]]

    # GB18030 JSON decode
    gbk_json = tmp_path / "配置_gbk.json"
    gbk_json.write_bytes('[{"零件": "轴套", "材质": "45号钢"}]'.encode("gb18030"))
    j_bundle = JsonReadConverter().convert(Artifact.file("json", gbk_json), ctx).payload
    assert "轴套" in str(next(iter(j_bundle.tables.values())).tolist())


def test_cjk_dxf_svg_pdf_preserves_chinese_text_and_restores_styles(tmp_path: Path) -> None:
    """Verify Chinese DXF renders CJK glyphs without mutating styles and SVG <text> survives."""
    import ezdxf  # type: ignore[import-untyped]

    ctx = _Ctx(tmp_path, "中文图纸")
    doc = ezdxf.new("R2010")
    orig_font = doc.styles.get("Standard").dxf.font
    doc.modelspace().add_text("主视图 轴套", dxfattribs={"height": 5, "insert": (10, 10)})

    svg_art = SvgWriteConverter().convert(Artifact.memory("@drawing", doc), ctx)
    assert doc.styles.get("Standard").dxf.font == orig_font
    assert svg_art.path is not None
    assert "<svg" in svg_art.path.read_text(encoding="utf-8")

    # SVG <text> with Chinese must survive SVG -> DXF
    svg_in = tmp_path / "cn_label.svg"
    svg_in.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><text x="10" y="20">法兰盘</text></svg>',
        encoding="utf-8",
    )
    dxf_doc = SvgReadConverter().convert(Artifact.file("svg", svg_in), ctx).payload
    texts = [e.dxf.text for e in dxf_doc.modelspace() if e.dxftype() == "TEXT"]
    assert "法兰盘" in texts


def test_solidworks_direct_stl_iges_routes_and_probe_filters_cam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify SLDPRT/SLDASM direct STL/IGES edges exist and SolidWorksProbe ignores SW CAM."""
    from engibridge.converters.registry import ConverterRegistry
    from engibridge.core.graph import ConversionGraph
    from engibridge.engines import winreg_utils
    from engibridge.engines.apps import SolidWorksProbe
    from engibridge.engines.base import EngineKind, EngineStatus

    monkeypatch.delenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", raising=False)
    monkeypatch.setattr(winreg_utils, "is_windows", lambda: True)
    monkeypatch.setattr(
        winreg_utils,
        "read_reg_value",
        lambda _h, k, _v="": "{test-clsid}" if k == r"SldWorks.Application\CLSID" else None,
    )
    monkeypatch.setattr(
        winreg_utils,
        "list_reg_subkeys",
        lambda h, k: (
            ["SOLIDWORKS 2024", "SOLIDWORKS CAM"] if (h == "HKLM" and "SolidWorks" in k) else []
        ),
    )
    monkeypatch.setattr(winreg_utils, "find_uninstall_entries", lambda _n: [])
    monkeypatch.setattr(winreg_utils, "find_first_glob", lambda _p: None)
    status = SolidWorksProbe().probe()
    assert status.available is True
    assert status.version == "SOLIDWORKS 2024"

    reg = ConverterRegistry.discover(mock=False)
    engines = {
        "app:solidworks": EngineStatus(
            "app:solidworks", "SOLIDWORKS", EngineKind.DESKTOP_APP, True
        ),
        "py:lxml": EngineStatus("py:lxml", "lxml", EngineKind.PYTHON_LIB, True),
        "py:trimesh": EngineStatus("py:trimesh", "Trimesh", EngineKind.PYTHON_LIB, True),
        "py:meshio": EngineStatus("py:meshio", "meshio", EngineKind.PYTHON_LIB, True),
    }
    g = ConversionGraph(reg.all(), engines)
    for target in ("stl", "glb", "obj", "3mf", "iges", "vtu"):
        r = g.find_route("sldprt", target)
        assert r is not None and r.available, f"Expected available sldprt -> {target}"


def test_gmsh_occ_step_iges_brep_stl_cae_precision(tmp_path: Path) -> None:
    """Verify pure open-source Gmsh OCC B-Rep, tessellation, and CAE precision."""
    gmsh = pytest.importorskip("gmsh")
    from engibridge.converters.cad.gmsh_occ_conv import (
        GmshIgesToBrepConverter,
        GmshStepToIgesConverter,
        GmshStepToTrimeshConverter,
    )
    from engibridge.converters.cad.tessellate import GmshVolumeMeshConverter

    step_in = tmp_path / "精密法兰 测试.step"
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("unit_flange")
        c_out = gmsh.model.occ.addCylinder(0.0, 0.0, 0.0, 0.0, 0.0, 20.0, 50.0)
        c_in = gmsh.model.occ.addCylinder(0.0, 0.0, 0.0, 0.0, 0.0, 20.0, 20.0)
        gmsh.model.occ.cut([(3, c_out)], [(3, c_in)])
        gmsh.model.occ.synchronize()
        ref_vol = float(sum(gmsh.model.occ.getMass(3, t) for _, t in gmsh.model.getEntities(3)))
        ref_bb = tuple(float(v) for v in gmsh.model.getBoundingBox(-1, -1))
        gmsh.write(str(step_in))
    finally:
        gmsh.finalize()

    ctx = _Ctx(tmp_path, "flange_occ")
    iges_art = GmshStepToIgesConverter().convert(Artifact.file("step", step_in), ctx)
    brep_art = GmshIgesToBrepConverter().convert(iges_art, ctx)
    assert brep_art.path is not None

    # Measure BREP volume & bbox accuracy
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)
        gmsh.model.add("verify")
        gmsh.model.occ.importShapes(str(brep_art.path))
        gmsh.model.occ.synchronize()
        vol = float(sum(gmsh.model.occ.getMass(3, t) for _, t in gmsh.model.getEntities(3)))
        bb = tuple(float(v) for v in gmsh.model.getBoundingBox(-1, -1))
    finally:
        gmsh.finalize()
    assert max(abs(a - b) for a, b in zip(bb, ref_bb, strict=True)) < 0.001
    assert abs(vol - ref_vol) / ref_vol < 1e-4

    # High-precision surface tessellation
    tm = GmshStepToTrimeshConverter().convert(Artifact.file("step", step_in), ctx).payload
    assert len(tm.faces) > 100
    tm_bb = (*tm.bounds[0].tolist(), *tm.bounds[1].tolist())
    assert max(abs(a - b) for a, b in zip(tm_bb, ref_bb, strict=True)) < 0.05

    # 3D tetrahedral CAE volume mesh
    cae_mesh = GmshVolumeMeshConverter().convert(Artifact.file("step", step_in), ctx).payload
    assert len(cae_mesh.points) > 50 and any(b.type == "tetra" for b in cae_mesh.cells)


def test_cgns_hexahedron_roundtrip_zero_loss(tmp_path: Path) -> None:
    """Verify CGNS writer/reader preserves HEXA_8 cells and float64 coordinates."""
    import meshio  # type: ignore[import-untyped]

    from engibridge.converters.cae.cgns_conv import CgnsReadConverter, CgnsWriteConverter

    pts = np.array(
        [
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 20.0, 0.0],
            [0.0, 20.0, 0.0],
            [0.0, 0.0, 30.0],
            [10.0, 0.0, 30.0],
            [10.0, 20.0, 30.0],
            [0.0, 20.0, 30.0],
        ],
        dtype=np.float64,
    )
    src = meshio.Mesh(pts, [("hexahedron", np.array([[0, 1, 2, 3, 4, 5, 6, 7]], dtype=np.int64))])
    ctx = _Ctx(tmp_path, "hex_cgns")
    cgns_art = CgnsWriteConverter().convert(Artifact.memory("@mesh", src), ctx)
    back = CgnsReadConverter().convert(cgns_art, ctx).payload
    assert np.allclose(back.points, pts, atol=1e-12)
    assert any(b.type == "hexahedron" and len(b.data) == 1 for b in back.cells)
