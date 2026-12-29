"""AVS-UCD must preserve signed topology and associate field values by ID."""

from pathlib import Path

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.cae.extra_cae_formats import AvsUcdReadConverter, AvsUcdWriteConverter
from engibridge.core.errors import EngiBridgeError, ErrorCode


def test_avs_mixed_volume_order_and_signed_tetra(tmp_path: Path) -> None:
    meshio = pytest.importorskip("meshio")
    points = np.array(
        [
            [0.0, 0, 0],
            [1.0, 0, 0],
            [0.0, 1, 0],
            [0.0, 0, 1],
            [1.0, 1, 0],
            [1.0, 0, 1],
            [0.0, 1, 1],
            [1.0, 1, 1],
        ]
    )
    mesh = meshio.Mesh(
        points,
        [
            ("tetra", [[0, 1, 2, 3]]),
            ("pyramid", [[0, 1, 4, 2, 7]]),
            ("wedge", [[0, 1, 2, 3, 5, 6]]),
            ("hexahedron", [[0, 1, 4, 2, 3, 5, 7, 6]]),
        ],
        cell_data={"Stress": [[0.125], [0.25], [0.5], [1.0]]},
    )
    ctx = _TestCtx(tmp_path)
    out = AvsUcdWriteConverter().convert(Artifact.memory("@mesh", mesh), ctx)
    back = AvsUcdReadConverter().convert(out, ctx).payload
    tet = back.points[back.cells_dict["tetra"][0]]
    assert np.linalg.det(tet[1:] - tet[0]) / 6 == pytest.approx(1 / 6)
    for kind, conn in mesh.cells_dict.items():
        np.testing.assert_array_equal(back.cells_dict[kind], conn)
        np.testing.assert_array_equal(
            back.cell_data_dict["Stress"][kind], mesh.cell_data_dict["Stress"][kind]
        )


_AVS = """3 1 1 0 0
10 0 0 0
20 1 0 0
30 0 1 0
50 1 tri 10 20 30
1 1
Temperature, real
20 290
10 275
30 300
"""


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("30 300", "20 300"),
        ("30 300", "99 300"),
        ("3 1 1", "3 1 2"),
        ("1 1\nTemperature, real\n20 290\n10 275\n30 300", ""),
        ("10 0 0 0", "20 0 0 0"),
        ("50 1 tri 10 20 30", "50 1 tri 10 20"),
        ("3 1 1 0 0", "3 1 -1 0 0"),
    ],
)
def test_avs_bad_fields_never_silently_reassigned(tmp_path: Path, old: str, new: str) -> None:
    pytest.importorskip("meshio")
    src = tmp_path / "bad.avs"
    src.write_text(_AVS.replace(old, new), encoding="utf8")
    with pytest.raises(EngiBridgeError) as exc:
        AvsUcdReadConverter().convert(Artifact.file("avsucd", src), _TestCtx(tmp_path))
    assert exc.value.code == ErrorCode.CONVERSION_FAILED


def test_avs_reordered_node_field(tmp_path: Path) -> None:
    pytest.importorskip("meshio")
    src = tmp_path / "good.avs"
    src.write_text(_AVS, encoding="utf8")
    mesh = AvsUcdReadConverter().convert(Artifact.file("avsucd", src), _TestCtx(tmp_path)).payload
    np.testing.assert_array_equal(mesh.point_data["Temperature"], [275, 290, 300])


@pytest.mark.parametrize(
    "data",
    [
        "3 1 0 0 0\n10 0 0 0\n10 1 0 0\n30 0 1 0\n50 1 tri 10 10 30",
        "3 2 0 0 0\n10 0 0 0\n20 1 0 0\n30 0 1 0\n50 1 tri 10 20 30\n50 1 tri 30 20 10",
    ],
)
def test_avs_duplicate_entity_ids(tmp_path: Path, data: str) -> None:
    pytest.importorskip("meshio")
    src = tmp_path / "ids.avs"
    src.write_text(data, encoding="utf8")
    with pytest.raises(EngiBridgeError):
        AvsUcdReadConverter().convert(Artifact.file("avsucd", src), _TestCtx(tmp_path))
