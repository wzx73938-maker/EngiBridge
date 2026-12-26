"""Unit tests for scientific & tabular data converters on the ``@table`` hub."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest

from engibridge.converters.base import Artifact, Fidelity
from engibridge.converters.data.bundle import (
    DataBundle,
    lazy_import,
    sanitize_matlab_identifier,
    sanitize_sheet_name,
)
from engibridge.converters.data.hdf5_io import Hdf5ReadConverter, Hdf5WriteConverter
from engibridge.converters.data.matlab_io import (
    Mat73ReadConverter,
    Mat73WriteConverter,
    MatReadConverter,
    MatWriteConverter,
    _build_mat73_userblock,
)
from engibridge.converters.data.numpy_io import (
    NpyReadConverter,
    NpyWriteConverter,
    NpzReadConverter,
    NpzWriteConverter,
)
from engibridge.converters.data.tabular import (
    CsvReadConverter,
    CsvWriteConverter,
    JsonReadConverter,
    JsonWriteConverter,
    ParquetReadConverter,
    ParquetWriteConverter,
    XlsxReadConverter,
    XlsxWriteConverter,
)
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG

EXPECTED_DATA_CONVERTER_IDS: frozenset[str] = frozenset(
    {
        "data.csv_read",
        "data.csv_write",
        "data.json_read",
        "data.json_write",
        "data.npy_read",
        "data.npy_write",
        "data.npz_read",
        "data.npz_write",
        "data.xlsx_read",
        "data.xlsx_write",
        "data.hdf5_read",
        "data.hdf5_write",
        "data.mat_read",
        "data.mat_write",
        "data.mat73_read",
        "data.mat73_write",
        "data.parquet_read",
        "data.parquet_write",
    }
)


class _DummyContext:
    """Minimal ConversionContext implementation for unit tests."""

    def __init__(
        self,
        work_dir: Path,
        source_stem: str = "sample",
        options: Mapping[str, Any] | None = None,
    ) -> None:
        self.job_id = "test-job"
        self.work_dir = work_dir
        self.options: Mapping[str, Any] = options or {}
        self.source_stem = source_stem
        self.logs: list[tuple[str, str]] = []
        self.progress: list[tuple[float, str]] = []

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


# --------------------------------------------------------------------------- imports & registry


def test_zero_heavy_top_level_imports() -> None:
    """Importing data converter modules must not eagerly pull heavy libraries."""
    code = (
        "import sys\n"
        "import engibridge.converters.data\n"
        "import engibridge.converters.data.bundle\n"
        "import engibridge.converters.data.tabular\n"
        "import engibridge.converters.data.numpy_io\n"
        "import engibridge.converters.data.hdf5_io\n"
        "import engibridge.converters.data.matlab_io\n"
        "heavy = ('numpy', 'scipy', 'h5py', 'openpyxl', 'pyarrow', 'pandas')\n"
        "loaded = [m for m in heavy if m in sys.modules]\n"
        "assert not loaded, f'Heavy modules loaded at import time: {loaded}'\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_registry_discovers_all_data_converters() -> None:
    registry = ConverterRegistry.discover(mock=False)
    ids = {cls.id for cls in registry.all()}
    assert EXPECTED_DATA_CONVERTER_IDS.issubset(ids)

    for cid in EXPECTED_DATA_CONVERTER_IDS:
        cls = registry.get(cid)
        assert CATALOG.contains(cls.source)
        assert CATALOG.contains(cls.target)
        if cls.fidelity == Fidelity.LOSSLESS:
            assert cls.loss_note == ""
        else:
            assert cls.loss_note.strip() != ""


def test_helper_sanitizers_and_mat73_header() -> None:
    used_mat: set[str] = set()
    first = sanitize_matlab_identifier("group/sub-1", used_mat)
    second = sanitize_matlab_identifier("group/sub-1", used_mat)
    digit_name = sanitize_matlab_identifier("123_sensor", used_mat)
    long_name = sanitize_matlab_identifier("a" * 100, used_mat)

    assert first == "group_sub_1"
    assert second == "group_sub_1_1"
    assert digit_name.startswith("v_")
    assert len(long_name) <= 63

    used_sheets: set[str] = set()
    s1 = sanitize_sheet_name("bad:name/with?chars*[]", used_sheets)
    s2 = sanitize_sheet_name("BAD:NAME/WITH?CHARS*[]", used_sheets)
    s3 = sanitize_sheet_name("x" * 50, used_sheets)
    assert s1 != s2
    assert len(s3) <= 31

    block = _build_mat73_userblock()
    assert len(block) == 512
    assert block.startswith(b"MATLAB 7.3 MAT-file")
    assert block[124:128] == b"\x00\x02IM"


# --------------------------------------------------------------------------- CSV


def test_csv_round_trip_with_headers(tmp_path: Path) -> None:
    csv_path = tmp_path / "signals.csv"
    csv_path.write_text("time,voltage,current\n0.0,1.25,0.5\n0.1,2.5,-0.25\n", encoding="utf-8")
    ctx = _DummyContext(tmp_path / "out", source_stem="signals")

    mem = CsvReadConverter().convert(Artifact.file("csv", csv_path), ctx)
    assert isinstance(mem.payload, DataBundle)
    assert mem.payload.headers["signals"] == ["time", "voltage", "current"]
    expected = np.array([[0.0, 1.25, 0.5], [0.1, 2.5, -0.25]], dtype=np.float64)
    np.testing.assert_allclose(mem.payload.tables["signals"], expected)

    written = CsvWriteConverter().convert(mem, ctx)
    assert written.path is not None and written.path.is_file() and written.path.stat().st_size > 0

    reread = CsvReadConverter().convert(written, ctx)
    assert reread.payload.headers["signals"] == ["time", "voltage", "current"]
    np.testing.assert_allclose(reread.payload.tables["signals"], expected)


def test_csv_round_trip_numeric_no_header(tmp_path: Path) -> None:
    csv_path = tmp_path / "matrix.csv"
    csv_path.write_text("1,2,3\n4,5,6\n", encoding="utf-8")
    ctx = _DummyContext(tmp_path / "out", source_stem="matrix")

    mem = CsvReadConverter().convert(Artifact.file("csv", csv_path), ctx)
    assert "matrix" not in mem.payload.headers
    np.testing.assert_allclose(mem.payload.tables["matrix"], [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])

    out = CsvWriteConverter().convert(mem, ctx)
    reread = CsvReadConverter().convert(out, ctx)
    np.testing.assert_allclose(reread.payload.tables["matrix"], [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])


def test_csv_corrupt_inputs_raise_conversion_failed(tmp_path: Path) -> None:
    ctx = _DummyContext(tmp_path / "out")

    binary_file = tmp_path / "bad.csv"
    binary_file.write_bytes(b"\x00\x01\x02\xff\xfe\x80")
    with pytest.raises(EngiBridgeError) as exc_info:
        CsvReadConverter().convert(Artifact.file("csv", binary_file), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    ragged = tmp_path / "ragged.csv"
    ragged.write_text("a,b,c\n1,2\n3,4,5\n", encoding="utf-8")
    with pytest.raises(EngiBridgeError) as exc_info:
        CsvReadConverter().convert(Artifact.file("csv", ragged), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    with pytest.raises(EngiBridgeError) as exc_info:
        CsvReadConverter().convert(Artifact.file("csv", empty), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# --------------------------------------------------------------------------- JSON


def test_json_round_trip_multi_table_and_records(tmp_path: Path) -> None:
    ctx = _DummyContext(tmp_path / "out", source_stem="experiment")
    bundle = DataBundle(
        tables={
            "stress": np.array([[10.5, 20.25], [30.0, 40.75]], dtype=np.float64),
            "strain": np.array([0.001, 0.002, 0.003], dtype=np.float64),
        },
        headers={"stress": ["sx", "sy"]},
        meta={"unit": "MPa"},
    )

    out = JsonWriteConverter().convert(Artifact.memory("@table", bundle), ctx)
    assert out.path is not None and out.path.is_file() and out.path.stat().st_size > 0

    reread = JsonReadConverter().convert(out, ctx)
    rb: DataBundle = reread.payload
    assert set(rb.tables) == {"stress", "strain"}
    assert rb.headers["stress"] == ["sx", "sy"]
    assert rb.meta["unit"] == "MPa"
    np.testing.assert_allclose(rb.tables["stress"], bundle.tables["stress"])
    np.testing.assert_allclose(rb.tables["strain"], bundle.tables["strain"])

    records_path = tmp_path / "records.json"
    records_path.write_text(
        json.dumps([{"temp": 25.0, "pressure": 101.3}, {"temp": 30.0, "pressure": 102.1}]),
        encoding="utf-8",
    )
    rec_art = JsonReadConverter().convert(Artifact.file("json", records_path), ctx)
    assert rec_art.payload.headers["records"] == ["temp", "pressure"]
    np.testing.assert_allclose(
        rec_art.payload.tables["records"],
        [[25.0, 101.3], [30.0, 102.1]],
    )


def test_json_corrupt_inputs_raise_conversion_failed(tmp_path: Path) -> None:
    ctx = _DummyContext(tmp_path / "out")

    broken = tmp_path / "broken.json"
    broken.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(EngiBridgeError) as exc_info:
        JsonReadConverter().convert(Artifact.file("json", broken), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    primitive = tmp_path / "primitive.json"
    primitive.write_text("42", encoding="utf-8")
    with pytest.raises(EngiBridgeError) as exc_info:
        JsonReadConverter().convert(Artifact.file("json", primitive), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# --------------------------------------------------------------------------- NPY & NPZ


def test_npy_round_trip_and_corrupt(tmp_path: Path) -> None:
    ctx = _DummyContext(tmp_path / "out", source_stem="tensor")
    arr = np.arange(12, dtype=np.float64).reshape(3, 4)
    src_path = tmp_path / "tensor.npy"
    np.save(src_path, arr, allow_pickle=False)

    mem = NpyReadConverter().convert(Artifact.file("npy", src_path), ctx)
    np.testing.assert_array_equal(mem.payload.tables["tensor"], arr)

    written = NpyWriteConverter().convert(mem, ctx)
    assert written.path is not None and written.path.stat().st_size > 0
    assert detect(written.path).format_id == "npy"

    reread = NpyReadConverter().convert(written, ctx)
    np.testing.assert_array_equal(reread.payload.tables["tensor"], arr)

    # Corrupt bytes
    bad = tmp_path / "bad.npy"
    bad.write_bytes(b"\x93NUMPYcorrupt_garbage")
    with pytest.raises(EngiBridgeError) as exc_info:
        NpyReadConverter().convert(Artifact.file("npy", bad), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    # Pickled object array MUST be rejected (allow_pickle=False)
    pickled = tmp_path / "pickled.npy"
    obj_arr = np.array([{"unsafe": 1}], dtype=object)
    np.save(pickled, obj_arr, allow_pickle=True)
    with pytest.raises(EngiBridgeError) as exc_info:
        NpyReadConverter().convert(Artifact.file("npy", pickled), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


def test_npz_round_trip_and_corrupt(tmp_path: Path) -> None:
    ctx = _DummyContext(tmp_path / "out", source_stem="archive")
    a = np.linspace(0.0, 1.0, 6).reshape(2, 3)
    b = np.array([10, 20, 30], dtype=np.int32)
    src_path = tmp_path / "archive.npz"
    np.savez_compressed(src_path, alpha=a, beta=b)

    mem = NpzReadConverter().convert(Artifact.file("npz", src_path), ctx)
    assert set(mem.payload.tables) == {"alpha", "beta"}
    np.testing.assert_allclose(mem.payload.tables["alpha"], a)
    np.testing.assert_array_equal(mem.payload.tables["beta"], b)

    written = NpzWriteConverter().convert(mem, ctx)
    assert written.path is not None and written.path.stat().st_size > 0
    assert detect(written.path).format_id == "npz"

    reread = NpzReadConverter().convert(written, ctx)
    assert set(reread.payload.tables) == {"alpha", "beta"}
    np.testing.assert_allclose(reread.payload.tables["alpha"], a)
    np.testing.assert_array_equal(reread.payload.tables["beta"], b)

    # Corrupt bytes
    bad = tmp_path / "bad.npz"
    bad.write_bytes(b"not a zip archive")
    with pytest.raises(EngiBridgeError) as exc_info:
        NpzReadConverter().convert(Artifact.file("npz", bad), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    # Empty zip archive
    empty_zip = tmp_path / "empty.npz"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w"):
        pass
    empty_zip.write_bytes(buf.getvalue())
    with pytest.raises(EngiBridgeError) as exc_info:
        NpzReadConverter().convert(Artifact.file("npz", empty_zip), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


def test_missing_file_and_invalid_payload_errors(tmp_path: Path) -> None:
    ctx = _DummyContext(tmp_path / "out")

    with pytest.raises(EngiBridgeError) as exc_info:
        CsvReadConverter().convert(Artifact.file("csv", tmp_path / "does_not_exist.csv"), ctx)
    assert exc_info.value.code == ErrorCode.FILE_NOT_FOUND

    with pytest.raises(EngiBridgeError) as exc_info:
        CsvWriteConverter().convert(Artifact.memory("@table", None), ctx)
    assert exc_info.value.code == ErrorCode.INTERNAL

    with pytest.raises(EngiBridgeError) as exc_info:
        CsvWriteConverter().convert(Artifact.memory("@table", DataBundle(tables={})), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    with pytest.raises(EngiBridgeError) as exc_info:
        lazy_import("_engibridge_nonexistent_optional_lib_", "py:fake")
    assert exc_info.value.code == ErrorCode.ENGINE_MISSING


# --------------------------------------------------------------------------- Optional: XLSX


def test_xlsx_round_trip_and_corrupt(tmp_path: Path) -> None:
    pytest.importorskip("openpyxl")
    ctx = _DummyContext(tmp_path / "out", source_stem="workbook")
    bundle = DataBundle(
        tables={
            "SheetA": np.array([[1.0, 2.5], [3.5, 4.0]], dtype=np.float64),
            "SheetB": np.array([[10.0], [20.0], [30.0]], dtype=np.float64),
        },
        headers={"SheetA": ["x", "y"], "SheetB": ["val"]},
    )

    written = XlsxWriteConverter().convert(Artifact.memory("@table", bundle), ctx)
    assert written.path is not None and written.path.stat().st_size > 0
    assert detect(written.path).format_id == "xlsx"

    reread = XlsxReadConverter().convert(written, ctx)
    assert set(reread.payload.tables) == {"SheetA", "SheetB"}
    assert reread.payload.headers["SheetA"] == ["x", "y"]
    np.testing.assert_allclose(reread.payload.tables["SheetA"], bundle.tables["SheetA"])
    np.testing.assert_allclose(reread.payload.tables["SheetB"], bundle.tables["SheetB"])

    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"corrupt xlsx bytes")
    with pytest.raises(EngiBridgeError) as exc_info:
        XlsxReadConverter().convert(Artifact.file("xlsx", bad), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# --------------------------------------------------------------------------- Optional: HDF5


def test_hdf5_round_trip_nested_groups_and_corrupt(tmp_path: Path) -> None:
    h5py = pytest.importorskip("h5py")
    ctx = _DummyContext(tmp_path / "out", source_stem="nested")

    src_path = tmp_path / "nested.h5"
    arr_a = np.array([[1.0, 2.0], [3.0, 4.0]], dtype=np.float64)
    arr_b = np.array([5, 6, 7], dtype=np.int64)
    with h5py.File(src_path, "w") as hf:
        grp = hf.create_group("sim/results")
        grp.create_dataset("field", data=arr_a)
        hf.create_dataset("nodes", data=arr_b)

    mem = Hdf5ReadConverter().convert(Artifact.file("hdf5", src_path), ctx)
    assert set(mem.payload.tables) == {"sim/results/field", "nodes"}
    np.testing.assert_allclose(mem.payload.tables["sim/results/field"], arr_a)
    np.testing.assert_array_equal(mem.payload.tables["nodes"], arr_b)

    written = Hdf5WriteConverter().convert(mem, ctx)
    assert written.path is not None and written.path.stat().st_size > 0
    assert detect(written.path).format_id == "hdf5"

    reread = Hdf5ReadConverter().convert(written, ctx)
    assert set(reread.payload.tables) == {"sim/results/field", "nodes"}
    np.testing.assert_allclose(reread.payload.tables["sim/results/field"], arr_a)

    bad = tmp_path / "bad.h5"
    bad.write_bytes(b"not hdf5")
    with pytest.raises(EngiBridgeError) as exc_info:
        Hdf5ReadConverter().convert(Artifact.file("hdf5", bad), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# --------------------------------------------------------------------------- Optional: MAT (v5)


def test_mat_round_trip_and_corrupt(tmp_path: Path) -> None:
    pytest.importorskip("scipy")
    ctx = _DummyContext(tmp_path / "out", source_stem="matlab_v5")
    bundle = DataBundle(
        tables={
            "group/matrix-1": np.array([[1.5, 2.5, 3.5], [4.5, 5.5, 6.5]], dtype=np.float64),
            "123vec": np.array([[7.0, 8.0]], dtype=np.float64),
        }
    )

    written = MatWriteConverter().convert(Artifact.memory("@table", bundle), ctx)
    assert written.path is not None and written.path.stat().st_size > 0
    assert detect(written.path).format_id == "mat"

    reread = MatReadConverter().convert(written, ctx)
    assert "__header__" not in reread.payload.tables
    assert "__version__" not in reread.payload.tables
    assert "__globals__" not in reread.payload.tables
    assert set(reread.payload.tables) == {"group_matrix_1", "v_123vec"}
    np.testing.assert_allclose(
        reread.payload.tables["group_matrix_1"],
        bundle.tables["group/matrix-1"],
    )

    bad = tmp_path / "bad.mat"
    bad.write_bytes(b"corrupt mat payload")
    with pytest.raises(EngiBridgeError) as exc_info:
        MatReadConverter().convert(Artifact.file("mat", bad), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# --------------------------------------------------------------------------- Optional: MAT v7.3


def test_mat73_round_trip_detect_and_corrupt(tmp_path: Path) -> None:
    pytest.importorskip("h5py")
    ctx = _DummyContext(tmp_path / "out", source_stem="matlab_v73")
    matrix = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], dtype=np.float64)
    bundle = DataBundle(tables={"stress_tensor": matrix})

    written = Mat73WriteConverter().convert(Artifact.memory("@table", bundle), ctx)
    assert written.path is not None and written.path.stat().st_size > 520

    raw_head = written.path.read_bytes()[:520]
    assert raw_head.startswith(b"MATLAB 7.3 MAT-file")
    assert raw_head[512:520] == b"\x89HDF\r\n\x1a\n"
    assert detect(written.path).format_id == "mat73"

    reread = Mat73ReadConverter().convert(written, ctx)
    assert "stress_tensor" in reread.payload.tables
    assert reread.payload.tables["stress_tensor"].shape == matrix.shape
    np.testing.assert_allclose(reread.payload.tables["stress_tensor"], matrix)

    bad = tmp_path / "bad73.mat"
    bad.write_bytes(b"MATLAB 7.3 MAT-file" + b"\x00" * 600)
    with pytest.raises(EngiBridgeError) as exc_info:
        Mat73ReadConverter().convert(Artifact.file("mat73", bad), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# --------------------------------------------------------------------------- Optional: Parquet


def test_parquet_round_trip_and_corrupt(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    ctx = _DummyContext(tmp_path / "out", source_stem="telemetry")
    bundle = DataBundle(
        tables={"telemetry": np.array([[1.0, 10.5], [2.0, 20.5], [3.0, 30.5]], dtype=np.float64)},
        headers={"telemetry": ["step", "force"]},
    )

    written = ParquetWriteConverter().convert(Artifact.memory("@table", bundle), ctx)
    assert written.path is not None and written.path.stat().st_size > 0
    assert detect(written.path).format_id == "parquet"

    reread = ParquetReadConverter().convert(written, ctx)
    assert reread.payload.headers["telemetry"] == ["step", "force"]
    np.testing.assert_allclose(reread.payload.tables["telemetry"], bundle.tables["telemetry"])

    bad = tmp_path / "bad.parquet"
    bad.write_bytes(b"PAR1corrupt")
    with pytest.raises(EngiBridgeError) as exc_info:
        ParquetReadConverter().convert(Artifact.file("parquet", bad), ctx)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


@pytest.mark.parametrize("body", ["a,b\n1,2,3\n", "1,2,3\n" * 12000 + "4,5\n6,7,8,9\n"])
def test_csv_never_reshapes_malformed_rows(tmp_path: Path, body: str) -> None:
    path = tmp_path / "misaligned.csv"
    path.write_text(body, encoding="utf8")
    with pytest.raises(EngiBridgeError) as exc:
        CsvReadConverter().convert(Artifact.file("csv", path), _DummyContext(tmp_path))
    assert exc.value.code == ErrorCode.CONVERSION_FAILED


def test_csv_xlsx_identifiers_and_literal_text(tmp_path: Path) -> None:
    import openpyxl

    ctx = _DummyContext(tmp_path)
    path = tmp_path / "survey.csv"
    for content, expected in [
        ("id,value\n00075,42.5\n", "00075"),
        ("id,value\n9007199254740993,42.5\n", "9007199254740993"),
        ("id,value\n9007199254740993,42\n", "9007199254740993"),
        ("id,value\n=1+2,42\n", "=1+2"),
    ]:
        path.write_text(content, encoding="utf8")
        table = CsvReadConverter().convert(Artifact.file("csv", path), ctx)
        out = XlsxWriteConverter().convert(table, ctx)
        wb = openpyxl.load_workbook(out.path, data_only=True)
        assert wb.active["A2"].value == expected
        wb.close()


def test_json_preserves_unsigned_and_scalar_identifiers(tmp_path: Path) -> None:
    path = tmp_path / "ids.json"
    path.write_text('{"id":9007199254740993,"serial":[18446744073709551615]}', encoding="utf8")
    table = JsonReadConverter().convert(Artifact.file("json", path), _DummyContext(tmp_path))
    assert int(table.payload.tables["id"][0]) == 9007199254740993
    assert int(table.payload.tables["serial"][0]) == 18446744073709551615
