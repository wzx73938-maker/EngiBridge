"""Red-team verification suite for Data/MATLAB and CAE converters (Worker 2).

Covers:
1. Multi-sheet Chinese XLSX and heterogeneous MAT (v5 & v7.3) / HDF5 zero-loss cross-conversions,
   nested MATLAB structs, cell string arrays, complex128, 3D tensors, NaN/Inf, headers, and
   multi-table -> multi-file UTF-8 BOM CSV output.
2. 30MB+ large numeric CSV & large MAT stress tests (speed + rtol=1e-12 precision).
3. CAE mixed-element (hexahedron + tetra + triangle) + physical fields (Temperature,
   VonMisesStress) + sets fidelity & honest Chinese loss_note audits.
4. Verified zero-bloat format expansion (.tsv, .txt, .dat data vs .dat Tecplot, .su2, .avs)
   including content-based sniffing and conditional registration safety.
"""

from __future__ import annotations

import math
import subprocess
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest

from engibridge.converters.base import Artifact, Fidelity
from engibridge.converters.cae.bdf_conv import BdfReadConverter, BdfWriteConverter
from engibridge.converters.cae.cdb_conv import CdbReadConverter
from engibridge.converters.cae.cgns_conv import CgnsReadConverter, CgnsWriteConverter
from engibridge.converters.cae.extra_cae_formats import (
    EXTRA_CAE_FORMAT_SPECS,
    AvsUcdReadConverter,
    AvsUcdWriteConverter,
    Su2ReadConverter,
    Su2WriteConverter,
    TecplotReadConverter,
    TecplotWriteConverter,
    sniff_avsucd,
    sniff_su2,
    sniff_tecplot,
)
from engibridge.converters.cae.fluent_conv import FluentReadConverter, FluentWriteConverter
from engibridge.converters.cae.gmsh_conv import GmshReadConverter, GmshWriteConverter
from engibridge.converters.cae.inp_conv import InpReadConverter, InpWriteConverter
from engibridge.converters.cae.med_conv import MedReadConverter, MedWriteConverter
from engibridge.converters.cae.vtk_conv import (
    VtkReadConverter,
    VtkWriteConverter,
    VtuReadConverter,
    VtuWriteConverter,
)
from engibridge.converters.data.bundle import DataBundle
from engibridge.converters.data.extra_text_formats import (
    EXTRA_DATA_FORMAT_SPECS,
    DatTableReadConverter,
    DatTableWriteConverter,
    TsvReadConverter,
    TsvWriteConverter,
    TxtTableReadConverter,
    TxtTableWriteConverter,
    sniff_dat_table,
    sniff_tsv,
    sniff_txt_table,
)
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
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG, FormatCatalog
from engibridge.core.output import deliver


@dataclass
class _RedTeamCtx:
    work_dir: Path
    source_stem: str = "redteam"
    job_id: str = "rt-job"
    options: Mapping[str, Any] = field(default_factory=dict)
    logs: list[tuple[str, str]] = field(default_factory=list)
    progress: list[tuple[float, str]] = field(default_factory=list)

    def report(self, fraction: float, message: str = "") -> None:
        self.progress.append((fraction, message))

    def log(
        self,
        level: Literal["debug", "info", "warning", "error"],
        message: str,
    ) -> None:
        self.logs.append((level, message))

    def check_cancelled(self) -> None:
        return None

    def output_path(self, suffix: str) -> Path:
        norm = suffix if suffix.startswith(".") else f".{suffix}"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        return self.work_dir / f"{self.source_stem}{norm}"


# ---------------------------------------------------------------------------
# 0. Lazy-import & registry isolation guard
# ---------------------------------------------------------------------------


def test_extra_modules_keep_zero_heavy_top_level_imports_and_safe_discovery() -> None:
    """Importing all data/cae modules including extra formats must not pull heavy libs."""
    code = (
        "import sys\n"
        "from engibridge.converters.registry import ConverterRegistry\n"
        "reg_d = ConverterRegistry.discover(package='engibridge.converters.data')\n"
        "reg_c = ConverterRegistry.discover(package='engibridge.converters.cae')\n"
        "heavy = {'numpy', 'scipy', 'h5py', 'openpyxl', 'meshio', 'trimesh', 'pyarrow'}\n"
        "loaded = sorted(heavy.intersection(sys.modules))\n"
        "assert not loaded, f'Heavy libs eagerly imported: {loaded}'\n"
        "assert len(reg_d.all()) >= 18 and len(reg_c.all()) >= 19\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout


# ---------------------------------------------------------------------------
# 1. Multi-sheet Chinese XLSX & heterogeneous MAT/HDF5 zero-loss audit
# ---------------------------------------------------------------------------


def _build_three_sheet_chinese_xlsx(path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "温度曲线"
    ws1.append(["时间_s", "温度_C"])
    ws1.append([0.0, 25.5])
    ws1.append([1.5, 88.25])
    ws1.append([3.0, 142.75])

    ws2 = wb.create_sheet("应力分布")
    ws2.append(["节点编号", "等效应力_MPa"])
    ws2.append([101, 120.5])
    ws2.append([102, 245.875])

    ws3 = wb.create_sheet("材料参数")
    ws3.append(["材料名称", "牌号"])
    ws3.append(["合金结构钢", "42CrMo"])
    ws3.append(["航空铝合金", "7075-T6"])

    wb.save(path)


def test_chinese_multisheet_xlsx_zero_loss_across_all_formats_and_multifile_csv(
    tmp_path: Path,
) -> None:
    """3 Chinese sheets survive xlsx <-> mat <-> mat73 <-> hdf5 <-> npz <-> json and -> csv."""
    pytest.importorskip("openpyxl")
    pytest.importorskip("scipy")
    pytest.importorskip("h5py")

    xlsx_in = tmp_path / "多表实验数据.xlsx"
    _build_three_sheet_chinese_xlsx(xlsx_in)

    src_art = XlsxReadConverter().convert(
        Artifact.file("xlsx", xlsx_in),
        _RedTeamCtx(tmp_path / "read_xlsx", "多表实验数据"),
    )
    src_bundle: DataBundle = src_art.payload
    expected_sheets = ["温度曲线", "应力分布", "材料参数"]
    assert list(src_bundle.tables.keys()) == expected_sheets
    assert src_bundle.headers == {
        "温度曲线": ["时间_s", "温度_C"],
        "应力分布": ["节点编号", "等效应力_MPa"],
        "材料参数": ["材料名称", "牌号"],
    }

    # 1. Cross-convert xlsx -> mat73 -> hdf5 -> npz -> json -> xlsx (ALL 3 sheets survive!)
    art = src_art
    for step, (writer, reader) in enumerate(
        (
            (Mat73WriteConverter(), Mat73ReadConverter()),
            (Hdf5WriteConverter(), Hdf5ReadConverter()),
            (JsonWriteConverter(), JsonReadConverter()),
            (XlsxWriteConverter(), XlsxReadConverter()),
        )
    ):
        w_out = writer.convert(art, _RedTeamCtx(tmp_path / f"chain_{step}_{writer.target}", "cn3"))
        art = reader.convert(w_out, _RedTeamCtx(tmp_path / f"chain_{step}_r", "cn3"))
        cur: DataBundle = art.payload
        assert set(cur.tables.keys()) == set(expected_sheets), f"Sheets lost at {writer.id}"
        assert cur.headers == src_bundle.headers, f"Headers lost at {writer.id}"
        np.testing.assert_allclose(cur.tables["温度曲线"], src_bundle.tables["温度曲线"])
        np.testing.assert_allclose(cur.tables["应力分布"], src_bundle.tables["应力分布"])
        assert cur.tables["材料参数"].tolist() == src_bundle.tables["材料参数"].tolist()

    # 2. XLSX -> MAT v5 -> read (ASCII identifiers, ZERO sheets dropped)
    mat_out = MatWriteConverter().convert(src_art, _RedTeamCtx(tmp_path / "to_mat", "cn3"))
    mat_back: DataBundle = (
        MatReadConverter().convert(mat_out, _RedTeamCtx(tmp_path / "from_mat", "cn3")).payload
    )
    assert len(mat_back.tables) == 3

    # 3. XLSX -> NPZ -> read (exact Chinese table keys preserved)
    npz_out = NpzWriteConverter().convert(src_art, _RedTeamCtx(tmp_path / "to_npz", "cn3"))
    npz_back: DataBundle = (
        NpzReadConverter().convert(npz_out, _RedTeamCtx(tmp_path / "from_npz", "cn3")).payload
    )
    assert set(npz_back.tables.keys()) == set(expected_sheets)
    np.testing.assert_allclose(npz_back.tables["温度曲线"], src_bundle.tables["温度曲线"])

    # 4. Multi-table -> CSV MUST write 3 UTF-8 BOM CSV files preserving Chinese sheet names!
    csv_out = CsvWriteConverter().convert(src_art, _RedTeamCtx(tmp_path / "to_csv", "多表实验数据"))
    CsvWriteConverter().validate_output(csv_out)
    assert csv_out.path is not None
    all_csv_files = (csv_out.path, *csv_out.extra_files)
    assert len(all_csv_files) == 3
    assert {p.name for p in all_csv_files} == {"温度曲线.csv", "应力分布.csv", "材料参数.csv"}

    for csv_file in all_csv_files:
        raw = csv_file.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), f"{csv_file.name} missing UTF-8 BOM"
        reread = (
            CsvReadConverter()
            .convert(
                Artifact.file("csv", csv_file),
                _RedTeamCtx(tmp_path / f"reread_{csv_file.stem}", csv_file.stem),
            )
            .payload
        )
        sheet = csv_file.stem
        assert reread.headers[sheet] == src_bundle.headers[sheet]
        if sheet == "材料参数":
            assert reread.tables[sheet].tolist() == src_bundle.tables[sheet].tolist()
        else:
            np.testing.assert_allclose(reread.tables[sheet], src_bundle.tables[sheet])

    # 5. Verify core/output.py deliver() auto-bundles the 3 CSV files into {stem}_csv/
    delivered = deliver(
        all_csv_files,
        csv_out.path,
        source_stem="多表实验数据",
        target=CATALOG.get("csv"),
        source_format="xlsx",
        out_dir=tmp_path / "desktop_out",
    )
    assert delivered.primary.parent.name == "多表实验数据_csv"
    assert len(delivered.outputs) == 3
    assert {p.name for p in delivered.outputs} == {"温度曲线.csv", "应力分布.csv", "材料参数.csv"}


def test_heterogeneous_mat_v5_and_v73_nested_struct_complex_3d_nan_inf_chinese(
    tmp_path: Path,
) -> None:
    """Heterogeneous MAT v5 (nested struct, complex128, 3D, NaN/Inf, Chinese) is zero-loss."""
    scipy_io = pytest.importorskip("scipy.io")
    h5py = pytest.importorskip("h5py")
    pytest.importorskip("openpyxl")

    mat2d = np.array([[1.5, math.nan], [math.inf, -2.5]], dtype=np.float64)
    vec1d = np.array([[10.0, 20.0, 30.0]], dtype=np.float64)
    tensor3d = np.arange(24, dtype=np.float64).reshape((2, 3, 4))
    cplx = np.array([[1.5 + 2.25j, -3.0 + 4.75j]], dtype=np.complex128)
    cn_str = np.array(["温度", "应力", "材料"], dtype=object)

    mat_v5_path = tmp_path / "hetero_v5.mat"
    scipy_io.savemat(
        str(mat_v5_path),
        {
            "mat2d": mat2d,
            "vec1d": vec1d,
            "tensor3d": tensor3d,
            "cplx": cplx,
            "cn_str": cn_str,
            "cfg": {
                "alpha": np.array([[0.25]], dtype=np.float64),
                "sub": {
                    "k": np.array([[42.0]], dtype=np.float64),
                    "label": "钢材",
                },
            },
        },
    )

    art_v5 = MatReadConverter().convert(
        Artifact.file("mat", mat_v5_path),
        _RedTeamCtx(tmp_path / "read_v5", "hetero_v5"),
    )
    b: DataBundle = art_v5.payload

    # Nested struct flattened cleanly as cfg__alpha, cfg__sub__k, cfg__sub__label!
    expected_keys = {
        "mat2d",
        "vec1d",
        "tensor3d",
        "cplx",
        "cn_str",
        "cfg__alpha",
        "cfg__sub__k",
        "cfg__sub__label",
    }
    assert set(b.tables.keys()) == expected_keys
    assert b.tables["cn_str"].dtype.kind == "U"
    assert b.tables["cn_str"].ravel().tolist() == ["温度", "应力", "材料"]
    assert float(b.tables["cfg__alpha"].ravel()[0]) == pytest.approx(0.25)
    assert float(b.tables["cfg__sub__k"].ravel()[0]) == pytest.approx(42.0)
    assert b.tables["cfg__sub__label"].ravel().tolist() == ["钢材"]

    # Roundtrip through binary lossless containers: MAT v7.3 -> HDF5 -> NPZ -> MAT v5
    cur_art = art_v5
    for idx, (writer, reader) in enumerate(
        (
            (Mat73WriteConverter(), Mat73ReadConverter()),
            (Hdf5WriteConverter(), Hdf5ReadConverter()),
            (NpzWriteConverter(), NpzReadConverter()),
            (MatWriteConverter(), MatReadConverter()),
        )
    ):
        w = writer.convert(cur_art, _RedTeamCtx(tmp_path / f"bin_{idx}_{writer.target}", "hetero"))
        cur_art = reader.convert(w, _RedTeamCtx(tmp_path / f"bin_{idx}_r", "hetero"))
        out: DataBundle = cur_art.payload
        assert set(out.tables.keys()) == expected_keys, f"Dropped vars after {writer.id}"
        assert math.isnan(float(out.tables["mat2d"][0, 1]))
        assert math.isinf(float(out.tables["mat2d"][1, 0]))
        assert float(out.tables["mat2d"][0, 0]) == pytest.approx(1.5)
        assert float(out.tables["mat2d"][1, 1]) == pytest.approx(-2.5)
        np.testing.assert_allclose(out.tables["vec1d"], vec1d)
        assert out.tables["tensor3d"].shape == (2, 3, 4)
        np.testing.assert_array_equal(out.tables["tensor3d"], tensor3d)
        np.testing.assert_array_equal(out.tables["cplx"], cplx)
        assert out.tables["cn_str"].ravel().tolist() == ["温度", "应力", "材料"]
        assert float(out.tables["cfg__alpha"].ravel()[0]) == pytest.approx(0.25)
        assert float(out.tables["cfg__sub__k"].ravel()[0]) == pytest.approx(42.0)
        assert out.tables["cfg__sub__label"].ravel().tolist() == ["钢材"]

    # Also verify XLSX, JSON, and multi-file CSV export ALL 8 variables without crashing!
    json_out = JsonWriteConverter().convert(art_v5, _RedTeamCtx(tmp_path / "to_json", "hetero"))
    json_back = (
        JsonReadConverter().convert(json_out, _RedTeamCtx(tmp_path / "from_json", "hetero")).payload
    )
    assert set(json_back.tables.keys()) == expected_keys

    xlsx_out = XlsxWriteConverter().convert(art_v5, _RedTeamCtx(tmp_path / "to_xlsx", "hetero"))
    xlsx_back = (
        XlsxReadConverter().convert(xlsx_out, _RedTeamCtx(tmp_path / "from_xlsx", "hetero")).payload
    )
    assert set(xlsx_back.tables.keys()) == expected_keys

    csv_out = CsvWriteConverter().convert(art_v5, _RedTeamCtx(tmp_path / "to_csv", "hetero"))
    assert csv_out.path is not None
    assert 1 + len(csv_out.extra_files) == len(expected_keys)

    # Also test native HDF5-style MATLAB v7.3 file with nested HDF5 struct group + #refs# cell array
    mat73_native = tmp_path / "native_v73.mat"
    with h5py.File(mat73_native, "w", userblock_size=512) as hf:
        grp = hf.create_group("struct_nested")
        ds_a = grp.create_dataset("gain", data=np.array([[3.5, 7.25]], dtype=np.float64).T)
        ds_a.attrs["MATLAB_class"] = b"double"
        refs_grp = hf.create_group("#refs#")
        r1 = refs_grp.create_dataset("a", data=np.array([ord(c) for c in "温度"], dtype=np.uint16))
        r1.attrs["MATLAB_class"] = b"char"
        r2 = refs_grp.create_dataset("b", data=np.array([ord(c) for c in "压力"], dtype=np.uint16))
        r2.attrs["MATLAB_class"] = b"char"
        ref_dt = h5py.special_dtype(ref=h5py.Reference)
        cell_ds = hf.create_dataset("labels", shape=(2,), dtype=ref_dt)
        cell_ds[0] = r1.ref
        cell_ds[1] = r2.ref
        cell_ds.attrs["MATLAB_class"] = b"cell"
    with mat73_native.open("r+b") as fh:
        fh.seek(0)
        fh.write(b"MATLAB 7.3 MAT-file".ljust(124, b" ") + b"\x00\x02IM" + b"\x00" * 384)

    assert detect(mat73_native).format_id == "mat73"
    m73_loaded: DataBundle = (
        Mat73ReadConverter()
        .convert(
            Artifact.file("mat73", mat73_native),
            _RedTeamCtx(tmp_path / "r_native73", "native_v73"),
        )
        .payload
    )
    assert "struct_nested/gain" in m73_loaded.tables
    np.testing.assert_allclose(m73_loaded.tables["struct_nested/gain"], [[3.5, 7.25]])
    assert m73_loaded.tables["labels"].ravel().tolist() == ["温度", "压力"]


# ---------------------------------------------------------------------------
# 2. 30MB+ Large Table Stress Test
# ---------------------------------------------------------------------------


def test_large_30mb_csv_and_mat_stress_speed_and_precision(tmp_path: Path) -> None:
    """Generate >30MB numeric CSV and convert to NPZ/HDF5/MAT/CSV with rtol=1e-12 precision."""
    pytest.importorskip("h5py")
    pytest.importorskip("scipy")

    rng = np.random.default_rng(2026)
    data = rng.uniform(-1e6, 1e6, size=(215_000, 8)).astype(np.float64)
    big_csv = tmp_path / "stress_30mb.csv"
    with big_csv.open("w", encoding="utf-8", newline="") as fh:
        fh.write("c0,c1,c2,c3,c4,c5,c6,c7\n")
        np.savetxt(fh, data, delimiter=",", fmt="%.17g")

    size_mb = big_csv.stat().st_size / (1024 * 1024)
    assert size_mb >= 30.0, f"Expected >= 30MB CSV, got {size_mb:.2f} MB"

    t0 = time.perf_counter()
    mem = CsvReadConverter().convert(
        Artifact.file("csv", big_csv),
        _RedTeamCtx(tmp_path / "read_big", "stress_30mb"),
    )
    read_s = time.perf_counter() - t0
    loaded = mem.payload.tables["stress_30mb"]
    assert loaded.shape == data.shape
    assert np.allclose(loaded, data, rtol=1e-12, atol=1e-12)
    assert read_s < 5.0, f"30MB CSV read too slow: {read_s:.2f}s"

    # Convert 30MB table -> NPZ, HDF5, MAT, and back to CSV
    for label, writer, reader in (
        ("npz", NpzWriteConverter(), NpzReadConverter()),
        ("hdf5", Hdf5WriteConverter(), Hdf5ReadConverter()),
        ("mat", MatWriteConverter(), MatReadConverter()),
        ("csv", CsvWriteConverter(), CsvReadConverter()),
    ):
        out = writer.convert(mem, _RedTeamCtx(tmp_path / f"big_{label}", "stress_30mb"))
        back = reader.convert(out, _RedTeamCtx(tmp_path / f"big_{label}_r", "stress_30mb"))
        arr_back = next(iter(back.payload.tables.values()))
        assert arr_back.shape == data.shape
        assert np.allclose(arr_back, data, rtol=1e-12, atol=1e-12), f"Precision drift in {label}"


# ---------------------------------------------------------------------------
# 3. CAE Mixed Cells + Physical Fields Fidelity
# ---------------------------------------------------------------------------


def _make_mixed_cae_mesh_with_fields() -> tuple[Any, Any, list[Any]]:
    meshio = pytest.importorskip("meshio")
    pts = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [1.0, 1.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
            [1.0, 0.0, 1.0],
            [1.0, 1.0, 1.0],
            [0.0, 1.0, 1.0],
            [0.5, 0.5, 2.0],
        ],
        dtype=np.float64,
    )
    cells = [
        ("hexahedron", np.array([[0, 1, 2, 3, 4, 5, 6, 7]], dtype=np.int64)),
        ("tetra", np.array([[4, 5, 6, 8], [4, 6, 7, 8]], dtype=np.int64)),
        ("triangle", np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)),
    ]
    temp = np.linspace(300.0, 600.0, len(pts), dtype=np.float64)
    stress = [
        np.array([150.5], dtype=np.float64),
        np.array([210.25, 225.75], dtype=np.float64),
        np.array([80.0, 85.0], dtype=np.float64),
    ]
    cell_sets = {
        "VolumeZone": [np.array([0]), np.array([0, 1]), np.array([], dtype=np.int64)],
        "BottomBoundary": [
            np.array([], dtype=np.int64),
            np.array([], dtype=np.int64),
            np.array([0, 1]),
        ],
    }
    point_sets = {"HotTip": np.array([8])}
    mesh = meshio.Mesh(
        points=pts,
        cells=cells,
        point_data={"Temperature": temp},
        cell_data={"VonMisesStress": stress},
        cell_sets=cell_sets,
        point_sets=point_sets,
    )
    return mesh, temp, stress


def test_cae_mixed_cells_and_physical_fields_full_preservation_matrix(tmp_path: Path) -> None:
    """VTK, VTU, Gmsh, MED, and CGNS preserve mixed hex+tet+tri and Temperature/VonMisesStress."""
    pytest.importorskip("h5py")
    src_mesh, exp_temp, exp_stress = _make_mixed_cae_mesh_with_fields()
    exp_stress_flat = np.concatenate(exp_stress)

    for name, writer, reader in (
        ("vtk", VtkWriteConverter(), VtkReadConverter()),
        ("vtu", VtuWriteConverter(), VtuReadConverter()),
        ("msh_gmsh", GmshWriteConverter(), GmshReadConverter()),
        ("med", MedWriteConverter(), MedReadConverter()),
        ("cgns", CgnsWriteConverter(), CgnsReadConverter()),
    ):
        out = writer.convert(
            Artifact.memory("@mesh", src_mesh),
            _RedTeamCtx(tmp_path / f"cae_w_{name}", "mixed"),
        )
        writer.validate_output(out)
        # Ensure writer NEVER mutated caller's in-memory mesh sets!
        assert "VolumeZone" in src_mesh.cell_sets
        assert "HotTip" in src_mesh.point_sets

        back = reader.convert(out, _RedTeamCtx(tmp_path / f"cae_r_{name}", "mixed")).payload
        assert np.allclose(back.points, src_mesh.points, atol=1e-12), f"{name}: point drift"
        cell_counts = {b.type: len(b.data) for b in back.cells}
        assert cell_counts == {"hexahedron": 1, "tetra": 2, "triangle": 2}, (
            f"{name}: mixed cell blocks altered: {cell_counts}"
        )
        assert "Temperature" in back.point_data, f"{name}: dropped Temperature"
        assert np.allclose(back.point_data["Temperature"].ravel(), exp_temp, rtol=1e-12)
        assert "VonMisesStress" in back.cell_data, f"{name}: dropped VonMisesStress"
        got_stress = np.concatenate(
            [np.asarray(x).ravel() for x in back.cell_data["VonMisesStress"]]
        )
        assert np.allclose(np.sort(got_stress), np.sort(exp_stress_flat), rtol=1e-12)


def test_cae_lossy_formats_preserve_mixed_topology_and_declare_explicit_loss_notes(
    tmp_path: Path,
) -> None:
    """INP, BDF, Fluent, CGNS preserve mixed cells and explicitly declare field/set losses."""
    src_mesh, _, _ = _make_mixed_cae_mesh_with_fields()

    for name, writer, reader in (
        ("inp", InpWriteConverter(), InpReadConverter()),
        ("bdf", BdfWriteConverter(), BdfReadConverter()),
        ("msh_fluent", FluentWriteConverter(), FluentReadConverter()),
    ):
        assert writer.fidelity != Fidelity.LOSSLESS
        assert "物理场" in writer.loss_note, f"{writer.id} must declare field loss in Chinese"
        out = writer.convert(
            Artifact.memory("@mesh", src_mesh),
            _RedTeamCtx(tmp_path / f"lossy_w_{name}", "mixed"),
        )
        back = reader.convert(out, _RedTeamCtx(tmp_path / f"lossy_r_{name}", "mixed")).payload
        assert len(back.points) == len(src_mesh.points)
        cell_counts = {b.type: len(b.data) for b in back.cells}
        assert cell_counts == {"hexahedron": 1, "tetra": 2, "triangle": 2}
        if name == "inp":
            # INP retains point/cell sets!
            assert "HotTip" in back.point_sets
            assert "BottomBoundary" in back.cell_sets

    # CGNS must also honestly declare set/higher-order loss
    assert CgnsWriteConverter.fidelity == Fidelity.METADATA_LOSS
    assert "分组" in CgnsWriteConverter.loss_note

    # CDB mixed hex + tet + quad + triangle reader verification
    cdb_path = tmp_path / "mixed.cdb"
    cdb_path.write_text(
        "\n".join(
            [
                "ET,1,SOLID185",
                "ET,2,SHELL181",
                "NBLOCK,6,SOLID,9,9",
                "(3i8,6e20.13)",
                "1 0 0 0.0 0.0 0.0",
                "2 0 0 1.0 0.0 0.0",
                "3 0 0 1.0 1.0 0.0",
                "4 0 0 0.0 1.0 0.0",
                "5 0 0 0.0 0.0 1.0",
                "6 0 0 1.0 0.0 1.0",
                "7 0 0 1.0 1.0 1.0",
                "8 0 0 0.0 1.0 1.0",
                "9 0 0 0.5 0.5 2.0",
                "-1",
                "EBLOCK,19,SOLID,3,3",
                "(19i8)",
                "1 1 1 1 0 0 0 0 8 0 1 1 2 3 4 5 6 7 8",
                "1 1 1 1 0 0 0 0 4 0 2 5 6 7 9",
                "1 2 1 1 0 0 0 0 3 0 3 1 2 3",
                "-1",
                "FINISH",
            ]
        ),
        encoding="utf-8",
    )
    cdb_mesh = (
        CdbReadConverter()
        .convert(
            Artifact.file("cdb", cdb_path),
            _RedTeamCtx(tmp_path / "cdb_r", "mixed"),
        )
        .payload
    )
    cdb_counts = {b.type: len(b.data) for b in cdb_mesh.cells}
    assert cdb_counts == {"hexahedron": 1, "tetra": 1, "triangle": 1}


# ---------------------------------------------------------------------------
# 4. Verified zero-bloat format expansion (.tsv, .txt, .dat, .su2, .avs)
# ---------------------------------------------------------------------------


def test_extra_data_formats_tsv_txt_dat_roundtrip_and_sniffers(tmp_path: Path) -> None:
    """Verify .tsv (GB18030 + UTF-8 BOM + multi-table), .txt numeric, and .dat numeric tables."""
    # 1. TSV: GB18030 Chinese read -> UTF-8 BOM write -> roundtrip
    tsv_gbk = tmp_path / "sensor.tsv"
    tsv_gbk.write_bytes("时间\t温度\t压力\n0.0\t25.5\t101.3\n1.0\t36.75\t102.4\n".encode("gb18030"))
    assert sniff_tsv(tsv_gbk.read_bytes(), tsv_gbk) >= 0.9

    tsv_mem = TsvReadConverter().convert(
        Artifact.file("tsv", tsv_gbk), _RedTeamCtx(tmp_path / "tsv_r", "sensor")
    )
    assert tsv_mem.payload.headers["sensor"] == ["时间", "温度", "压力"]
    tsv_out = TsvWriteConverter().convert(tsv_mem, _RedTeamCtx(tmp_path / "tsv_w", "sensor"))
    assert tsv_out.path is not None and tsv_out.path.read_bytes().startswith(b"\xef\xbb\xbf")
    tsv_back = TsvReadConverter().convert(tsv_out, _RedTeamCtx(tmp_path / "tsv_r2", "sensor"))
    np.testing.assert_allclose(tsv_back.payload.tables["sensor"], tsv_mem.payload.tables["sensor"])

    # Multi-table TSV writes one file per table
    multi_b = DataBundle(
        tables={
            "曲线A": np.array([[1.0, 2.0], [3.0, 4.0]]),
            "曲线B": np.array([[5.0, 6.0], [7.0, 8.0]]),
        }
    )
    tsv_multi = TsvWriteConverter().convert(
        Artifact.memory("@table", multi_b), _RedTeamCtx(tmp_path / "tsv_m", "multi")
    )
    assert tsv_multi.path is not None and len(tsv_multi.extra_files) == 1
    assert {tsv_multi.path.name, tsv_multi.extra_files[0].name} == {"曲线A.tsv", "曲线B.tsv"}

    # 2. TXT numeric table with leading comments + whitespace columns
    txt_in = tmp_path / "spectrum.txt"
    txt_in.write_text("# freq_Hz amplitude_dB\n10.0 -3.5\n20.0 -1.25\n30.0 0.5\n", encoding="utf-8")
    assert sniff_txt_table(txt_in.read_bytes(), txt_in) >= 0.85
    txt_mem = TxtTableReadConverter().convert(
        Artifact.file("txt_table", txt_in), _RedTeamCtx(tmp_path / "txt_r", "spectrum")
    )
    assert txt_mem.payload.headers["spectrum"] == ["freq_Hz", "amplitude_dB"]
    txt_out = TxtTableWriteConverter().convert(txt_mem, _RedTeamCtx(tmp_path / "txt_w", "spectrum"))
    txt_back = TxtTableReadConverter().convert(
        txt_out, _RedTeamCtx(tmp_path / "txt_r2", "spectrum")
    )
    np.testing.assert_allclose(
        txt_back.payload.tables["spectrum"],
        [[10.0, -3.5], [20.0, -1.25], [30.0, 0.5]],
    )

    # Non-numeric prose .txt MUST be rejected by sniffer & reader
    prose = tmp_path / "notes.txt"
    prose.write_text("Hello engineering world\nThis is plain prose.\n", encoding="utf-8")
    assert sniff_txt_table(prose.read_bytes(), prose) == 0.0
    with pytest.raises(EngiBridgeError) as exc_info:
        TxtTableReadConverter().convert(
            Artifact.file("txt_table", prose), _RedTeamCtx(tmp_path / "prose_r", "notes")
        )
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    # 3. DAT numeric table roundtrip
    dat_in = tmp_path / "curve.dat"
    dat_in.write_text("x y z\n0.0 1.5 2.5\n1.0 3.5 4.5\n", encoding="utf-8")
    assert sniff_dat_table(dat_in.read_bytes(), dat_in) >= 0.88
    assert sniff_tecplot(dat_in.read_bytes(), dat_in) == 0.0
    dat_mem = DatTableReadConverter().convert(
        Artifact.file("dat_table", dat_in), _RedTeamCtx(tmp_path / "dat_r", "curve")
    )
    dat_out = DatTableWriteConverter().convert(dat_mem, _RedTeamCtx(tmp_path / "dat_w", "curve"))
    dat_back = DatTableReadConverter().convert(dat_out, _RedTeamCtx(tmp_path / "dat_r2", "curve"))
    np.testing.assert_allclose(dat_back.payload.tables["curve"], [[0.0, 1.5, 2.5], [1.0, 3.5, 4.5]])


def test_extra_cae_formats_su2_avsucd_tecplot_and_dat_disambiguation(tmp_path: Path) -> None:
    """Verify .su2, .avs (with fields), and .dat Tecplot roundtrip + .dat disambiguation."""
    meshio = pytest.importorskip("meshio")
    src_mesh, exp_temp, exp_stress = _make_mixed_cae_mesh_with_fields()
    exp_stress_flat = np.concatenate(exp_stress)

    # 1. SU2 mixed 3D volume (hex + tet) + boundary triangles roundtrip!
    su2_out = Su2WriteConverter().convert(
        Artifact.memory("@mesh", src_mesh), _RedTeamCtx(tmp_path / "su2_w", "cfd")
    )
    assert su2_out.path is not None
    assert sniff_su2(su2_out.path.read_bytes(), su2_out.path) >= 0.95
    su2_back = Su2ReadConverter().convert(su2_out, _RedTeamCtx(tmp_path / "su2_r", "cfd")).payload
    assert np.allclose(su2_back.points, src_mesh.points, atol=1e-12)
    su2_counts = {b.type: len(b.data) for b in su2_back.cells}
    assert su2_counts == {"hexahedron": 1, "tetra": 2, "triangle": 2}

    # 2. AVS-UCD mixed 3D + Temperature + VonMisesStress roundtrip!
    avs_out = AvsUcdWriteConverter().convert(
        Artifact.memory("@mesh", src_mesh), _RedTeamCtx(tmp_path / "avs_w", "fem")
    )
    assert avs_out.path is not None
    assert sniff_avsucd(avs_out.path.read_bytes(), avs_out.path) >= 0.90
    avs_back = (
        AvsUcdReadConverter().convert(avs_out, _RedTeamCtx(tmp_path / "avs_r", "fem")).payload
    )
    assert np.allclose(avs_back.points, src_mesh.points, atol=1e-12)
    assert {b.type: len(b.data) for b in avs_back.cells} == {
        "hexahedron": 1,
        "tetra": 2,
        "triangle": 2,
    }
    assert np.allclose(avs_back.point_data["Temperature"].ravel(), exp_temp, rtol=1e-10)
    avs_stress = np.concatenate(
        [np.asarray(x).ravel() for x in avs_back.cell_data["VonMisesStress"]]
    )
    assert np.allclose(avs_stress, exp_stress_flat, rtol=1e-10)

    # 3. Tecplot ASCII (.dat) on pure 3D tetra mesh WITH fields + mixed non-crash check
    tet_pts = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [1.0, 1.0, 1.0]],
        dtype=np.float64,
    )
    tet_temp = np.array([300.0, 350.0, 400.0, 450.0, 500.0], dtype=np.float64)
    tet_stress = [np.array([111.5, 222.25], dtype=np.float64)]
    tet_mesh = meshio.Mesh(
        points=tet_pts,
        cells=[("tetra", np.array([[0, 1, 2, 3], [1, 2, 3, 4]], dtype=np.int64))],
        point_data={"Temperature": tet_temp},
        cell_data={"VonMisesStress": tet_stress},
    )
    tec_out = TecplotWriteConverter().convert(
        Artifact.memory("@mesh", tet_mesh), _RedTeamCtx(tmp_path / "tec_w", "flow")
    )
    assert tec_out.path is not None
    tec_head = tec_out.path.read_bytes()[:4096]
    assert sniff_tecplot(tec_head, tec_out.path) >= 0.95
    assert sniff_dat_table(tec_head, tec_out.path) == 0.0

    tec_back = (
        TecplotReadConverter().convert(tec_out, _RedTeamCtx(tmp_path / "tec_r", "flow")).payload
    )
    assert np.allclose(tec_back.points, tet_pts, atol=1e-12)
    assert {b.type: len(b.data) for b in tec_back.cells} == {"tetra": 2}
    assert np.allclose(tec_back.point_data["Temperature"].ravel(), tet_temp, rtol=1e-10)
    assert np.allclose(
        np.asarray(tec_back.cell_data["VonMisesStress"][0]).ravel(),
        tet_stress[0],
        rtol=1e-10,
    )

    # 4. Combined FormatCatalog detection test: .dat automatically disambiguates Tecplot vs Data!
    merged_specs = {
        s.id: s for s in (*CATALOG.all(), *EXTRA_DATA_FORMAT_SPECS, *EXTRA_CAE_FORMAT_SPECS)
    }
    extended_catalog = FormatCatalog(tuple(merged_specs.values()))
    dat_table_file = tmp_path / "experiment.dat"
    dat_table_file.write_text("# t temp\n0.0 25.0\n1.0 50.0\n2.0 75.0\n", encoding="utf-8")

    det_tec = detect(tec_out.path, catalog=extended_catalog)
    det_tbl = detect(dat_table_file, catalog=extended_catalog)
    det_su2 = detect(su2_out.path, catalog=extended_catalog)
    det_avs = detect(avs_out.path, catalog=extended_catalog)
    assert det_tec.format_id == "tecplot"
    assert det_tbl.format_id == "dat_table"
    assert det_su2.format_id == "su2"
    assert det_avs.format_id == "avsucd"

    # Also ensure DatTableReadConverter refuses a Tecplot .dat cleanly
    with pytest.raises(EngiBridgeError) as exc_info:
        DatTableReadConverter().convert(
            Artifact.file("dat_table", tec_out.path), _RedTeamCtx(tmp_path / "dat_reject", "flow")
        )
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    # Confirm default ConverterRegistry.discover() stays healthy before Step 3 formats.py edit
    reg = ConverterRegistry.discover(mock=False)
    assert len(reg.all()) >= 50
