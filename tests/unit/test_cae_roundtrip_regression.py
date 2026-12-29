"""CAE node and element sets must survive actual VTU interchange."""

from pathlib import Path

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.cae.inp_conv import InpReadConverter, InpWriteConverter
from engibridge.converters.cae.vtk_conv import VtuReadConverter, VtuWriteConverter
from engibridge.core.errors import EngiBridgeError

meshio = pytest.importorskip("meshio")


def test_inp_overlapping_sets_through_vtu(tmp_path: Path) -> None:
    src = tmp_path / "分区.inp"
    src.write_text(
        """*NODE
10,0,0,0
20,1,0,0
30,0,1,0
40,0,0,1
50,0,0,-1
*ELEMENT, TYPE=C3D4
101,10,20,30,40
102,10,30,20,50
*ELEMENT, TYPE=S3
103,10,20,30
*NSET, NSET=FIXED
10,20,30
*NSET, NSET=LOAD
20,40
*ELSET, ELSET=BODY
101,102
*ELSET, ELSET=CONTACT
102,103
""",
        encoding="utf8",
    )
    ctx = _TestCtx(tmp_path)
    original = InpReadConverter().convert(Artifact.file("inp", src), ctx)
    out = VtuWriteConverter().convert(original, ctx)
    raw = meshio.read(out.path)
    np.testing.assert_array_equal(raw.point_data["EngiBridge:NSET:FIXED"], [1, 1, 1, 0, 0])
    np.testing.assert_array_equal(raw.point_data["EngiBridge:NSET:LOAD"], [0, 1, 0, 1, 0])
    np.testing.assert_array_equal(
        np.concatenate(raw.cell_data["EngiBridge:ELSET:CONTACT"]), [0, 1, 1]
    )
    back = VtuReadConverter().convert(out, ctx)
    inp = InpWriteConverter().convert(back, ctx)
    mesh = meshio.read(inp.path)
    np.testing.assert_array_equal(mesh.points, original.payload.points)
    for a, b in zip(mesh.cells, original.payload.cells, strict=True):
        assert a.type == b.type
        np.testing.assert_array_equal(a.data, b.data)
    assert set(mesh.point_sets) == {"FIXED", "LOAD"}
    assert set(mesh.cell_sets) == {"BODY", "CONTACT"}
    for name, ids in original.payload.point_sets.items():
        np.testing.assert_array_equal(mesh.point_sets[name], ids)
    for name, blocks in original.payload.cell_sets.items():
        for a, b in zip(mesh.cell_sets[name], blocks, strict=True):
            np.testing.assert_array_equal(a, b)


def test_named_masks_keep_fields_and_empty_sets(tmp_path: Path) -> None:
    ctx = _TestCtx(tmp_path)
    mesh = meshio.Mesh(
        np.eye(3),
        [("triangle", [[0, 1, 2]])],
        point_sets={"壁&面": [0, 2], "unused": []},
        cell_sets={"unused": [None]},
        point_data={"EngiBridge:NSET:壁&面": np.array([6.0, 7.0, 8.0])},
    )
    out = VtuWriteConverter().convert(Artifact.memory("@mesh", mesh), ctx)
    back = VtuReadConverter().convert(out, ctx).payload
    np.testing.assert_array_equal(back.point_sets["壁&面"], [0, 2])
    assert not len(back.point_sets["unused"])
    assert not len(back.cell_sets["unused"][0])
    np.testing.assert_array_equal(back.point_data["EngiBridge:NSET:壁&面"], [6.0, 7.0, 8.0])
    assert set(mesh.point_sets) == {"壁&面", "unused"}


def test_invalid_negative_set_index_cannot_select_last_node(tmp_path: Path) -> None:
    mesh = meshio.Mesh(np.eye(3), [("triangle", [[0, 1, 2]])], point_sets={"BAD": [-1]})
    with pytest.raises(EngiBridgeError):
        VtuWriteConverter().convert(Artifact.memory("@mesh", mesh), _TestCtx(tmp_path))


def test_unmarked_user_field_is_not_a_set(tmp_path: Path) -> None:
    path = tmp_path / "third_party.vtu"
    key = "EngiBridge:NSET:FIXED"
    meshio.write(
        path,
        meshio.Mesh(
            np.eye(3),
            [("triangle", [[0, 1, 2]])],
            point_data={key: np.array([1, 0, 1], dtype=np.uint8)},
        ),
    )
    back = VtuReadConverter().convert(Artifact.file("vtu", path), _TestCtx(tmp_path)).payload
    assert not back.point_sets
    np.testing.assert_array_equal(back.point_data[key], [1, 0, 1])


def test_name_with_comma_roundtrips_vtu_but_is_rejected_for_inp(tmp_path: Path) -> None:
    ctx = _TestCtx(tmp_path)
    mesh = meshio.Mesh(np.eye(3), [("triangle", [[0, 1, 2]])], point_sets={"A,B": [0]})
    out = VtuWriteConverter().convert(Artifact.memory("@mesh", mesh), ctx)
    back = VtuReadConverter().convert(out, ctx)
    np.testing.assert_array_equal(back.payload.point_sets["A,B"], [0])
    with pytest.raises(EngiBridgeError):
        InpWriteConverter().convert(back, ctx)
