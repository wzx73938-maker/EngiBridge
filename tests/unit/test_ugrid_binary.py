"""AFLR C binary variants, strict byte counts and final filename stability."""

import struct
from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG
from engibridge.core.output import deliver

meshio = pytest.importorskip("meshio")


def grid() -> meshio.Mesh:
    pts = np.array([[0.0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0], [1, 1, 0.00123456789]]) + 1e3
    return meshio.Mesh(
        pts,
        [("triangle", [[0, 1, 4]]), ("quad", [[0, 3, 2, 1]]), ("pyramid", [[0, 1, 2, 3, 4]])],
        cell_data={"ugrid:ref": [[17], [39], [0]]},
    )


def binary(tag: str) -> bytes:
    endian = "<" if tag.startswith("l") else ">"
    integer = "q" if tag.endswith("l") else "i"
    real = "f" if "4" in tag else "d"
    return struct.pack(
        endian + "7" + integer + "15" + real + "14" + integer,
        5,
        1,
        1,
        0,
        1,
        0,
        0,
        *grid().points.ravel(),
        1,
        2,
        5,
        1,
        4,
        3,
        2,
        17,
        39,
        2,
        1,
        5,
        3,
        4,
    )


@pytest.mark.parametrize("tag", ["lb8", "b8", "b4", "lb4", "lb8l", "b8l"])
def test_independent_binary_input(tmp_path: Path, tag: str) -> None:
    mesh = grid()
    p = tmp_path / f"叶片.{tag}.ugrid"
    p.write_bytes(binary(tag))
    p = p.rename(p.with_name(p.name.upper()))
    assert detect(p).format_id == "ugrid_binary"
    loaded = hop("cae.ugrid_binary_read", Artifact.file("ugrid_binary", p), tmp_path)
    assert loaded.payload.points.dtype == np.float64
    back = meshio.read(hop("cae.vtu_write", loaded, tmp_path).path)
    np.testing.assert_array_equal(
        back.points, mesh.points.astype(np.float32) if "4" in tag else mesh.points
    )
    for name, nodes in mesh.cells_dict.items():
        np.testing.assert_array_equal(back.cells_dict[name], nodes)
        np.testing.assert_array_equal(
            back.cell_data_dict["ugrid:ref"][name], mesh.cell_data_dict["ugrid:ref"][name]
        )


def test_binary_roundtrip_and_collision(tmp_path: Path) -> None:
    mesh = grid()
    for filename in ["part.lb8.ugrid", "part (1).lb8.ugrid"]:
        out = hop("cae.ugrid_binary_write", Artifact.memory("@mesh", mesh), tmp_path)
        assert out.path and out.path.name.endswith(".lb8.ugrid")
        p = deliver(
            [out.path],
            out.path,
            source_stem="part",
            target=CATALOG.get("ugrid_binary"),
            source_format="vtu",
            out_dir=tmp_path,
        ).primary
        assert p.name == filename and detect(p).format_id == "ugrid_binary"
        back = meshio.read(p)
        np.testing.assert_array_equal(back.points, mesh.points)
        np.testing.assert_array_equal(back.cells_dict["pyramid"], [[0, 1, 2, 3, 4]])
        np.testing.assert_array_equal(back.cell_data_dict["ugrid:ref"]["quad"], [39])
    loaded = hop("cae.ugrid_binary_read", Artifact.file("ugrid_binary", p), tmp_path)
    writer = ConverterRegistry.discover().get("cae.ugrid_write")()
    text = writer.convert(loaded, _TestCtx(tmp_path / "text", p.stem))
    assert text.path and detect(text.path).format_id == "ugrid"
    np.testing.assert_array_equal(hop("cae.ugrid_read", text, tmp_path).payload.points, mesh.points)


@pytest.mark.parametrize(
    "change", ["truncated", "extra", "wrong_endian", "huge", "negative", "bad_node"]
)
def test_invalid_binary(tmp_path: Path, change: str) -> None:
    p = tmp_path / "bad.lb8.ugrid"
    p.write_bytes(binary("lb8"))
    data = p.read_bytes()
    p.write_bytes(
        {
            "truncated": data[:-1],
            "extra": data + b"x",
            "wrong_endian": data[:4][::-1] + data[4:],
            "huge": (2**31 - 1).to_bytes(4, "little") + data[4:],
            "negative": b"\xff" * 4 + data[4:],
            "bad_node": data[:-4] + bytes(4),
        }[change]
    )
    with pytest.raises(EngiBridgeError) as err:
        hop("cae.ugrid_binary_read", Artifact.file("ugrid_binary", p), tmp_path)
    assert err.value.code == ErrorCode.CONVERSION_FAILED


def test_binary_rejects_high_order(tmp_path: Path) -> None:
    mesh = meshio.Mesh(np.eye(10, 3), [("tetra10", [np.arange(10)])])
    with pytest.raises(EngiBridgeError, match="tetra10"):
        hop("cae.ugrid_binary_write", Artifact.memory("@mesh", mesh), tmp_path)


def test_binary_encoding_suffix_does_not_leak_into_vtu_name() -> None:
    from engibridge.core.output import build_output_name

    assert build_output_name("part.lb8", CATALOG.get("vtu"), "ugrid_binary") == "part.vtu"
    assert build_output_name("part.b4", CATALOG.get("ugrid"), "ugrid_binary") == "part_ugrid.ugrid"
