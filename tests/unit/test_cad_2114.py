"""Keep small curved components accurate beside large assembly members."""

import math
import zipfile
from pathlib import Path

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.cad.gmsh_occ_conv import (
    GmshBrepToTrimeshConverter,
    GmshFcstdToBrepConverter,
    gmsh_occ_session,
    import_occ_shapes,
)
from engibridge.converters.cad.tessellate import GmshBrepVolumeMeshConverter
from engibridge.core.errors import EngiBridgeError, ErrorCode


@pytest.fixture
def mixed_scale(tmp_path: Path) -> Artifact:
    pytest.importorskip("gmsh")
    src = tmp_path / "mixed_scale.brep"
    with gmsh_occ_session() as gmsh:
        occ = gmsh.model.occ
        occ.addBox(0, 0, 0, 1000, 100, 50)
        occ.addSphere(1010, 0, 0, 1)
        occ.synchronize()
        gmsh.write(str(src))
    return Artifact.file("brep", src)


def test_small_bearing_surface(mixed_scale: Artifact, tmp_path: Path) -> None:
    pytest.importorskip("trimesh")
    mesh = GmshBrepToTrimeshConverter().convert(mixed_scale, _TestCtx(tmp_path)).payload
    assert mesh.is_watertight
    ball, rail = sorted(mesh.split(), key=lambda body: body.volume)
    assert rail.volume == pytest.approx(5000000)
    assert ball.volume == pytest.approx(4 * math.pi / 3, rel=0.01)


def test_small_bearing_volume(mixed_scale: Artifact, tmp_path: Path) -> None:
    pytest.importorskip("meshio")
    mesh = GmshBrepVolumeMeshConverter().convert(mixed_scale, _TestCtx(tmp_path)).payload
    tet = mesh.points[mesh.cells_dict["tetra"]]
    volumes = np.linalg.det(tet[:, 1:] - tet[:, :1]) / 6
    assert np.all(volumes > 0)
    ball = np.all(tet[:, :, 0] > 1000, axis=1)
    assert volumes[~ball].sum() == pytest.approx(5000000)
    assert volumes[ball].sum() == pytest.approx(4 * math.pi / 3, rel=0.02)


def test_iges_bearing_and_plate(tmp_path: Path) -> None:
    pytest.importorskip("gmsh")
    src = tmp_path / "bearing.igs"
    with gmsh_occ_session() as gmsh:
        occ = gmsh.model.occ
        occ.addBox(0, 0, 0, 10, 10, 1)
        occ.addSphere(15, 0, 0, 1)
        occ.addRectangle(20, 0, 0, 2, 2)
        occ.synchronize()
        gmsh.write(str(src))
    with gmsh_occ_session() as gmsh:
        parts, _ = import_occ_shapes(gmsh, src, tmp_path, source_format="iges")
        assert sorted(dim for dim, _ in parts) == [2, 3, 3]
        masses = sorted(gmsh.model.occ.getMass(dim, tag) for dim, tag in parts)
        assert masses == pytest.approx([4, 4 * math.pi / 3, 100])


@pytest.mark.parametrize("problem", ["missing", "duplicate", "malformed", "two_manifests"])
def test_fcstd_inconsistent_manifest(mixed_scale: Artifact, tmp_path: Path, problem: str) -> None:
    assert mixed_scale.path is not None
    src = tmp_path / "bearing.FCStd"
    manifest = '<Document><Part file="Rail.Shape.brp"/>'
    with zipfile.ZipFile(src, "w") as archive:
        archive.write(mixed_scale.path, "Rail.Shape.brp")
        if problem == "missing":
            manifest += '<Part file="Ball.Shape.brp"/>'
        elif problem == "duplicate":
            with pytest.warns(UserWarning, match="Duplicate name"):
                archive.write(mixed_scale.path, "Rail.Shape.brp")
        if problem != "malformed":
            manifest += "</Document>"
        archive.writestr("Document.xml", manifest)
        if problem == "two_manifests":
            with pytest.warns(UserWarning, match="Duplicate name"):
                archive.writestr("Document.xml", "<Document/>")
    ctx = _TestCtx(tmp_path / "convert")
    with pytest.raises(
        EngiBridgeError, match="Rail.Shape.brp|Ball.Shape.brp|Document.xml"
    ) as error:
        GmshFcstdToBrepConverter().convert(Artifact.file("fcstd", src), ctx)
    assert error.value.code == ErrorCode.CONVERSION_FAILED
    assert not ctx.output_path(".brep").exists()


def test_fcstd_valid_manifest(mixed_scale: Artifact, tmp_path: Path) -> None:
    assert mixed_scale.path is not None
    src = tmp_path / "bearing.FCStd"
    with zipfile.ZipFile(src, "w") as archive:
        archive.write(mixed_scale.path, "Rail.Shape.brp")
        archive.writestr(
            "Document.xml",
            '<Document><Part ElementMap="15.70200.5" file="Rail.Shape.brp"/></Document>',
        )
    result = GmshFcstdToBrepConverter().convert(
        Artifact.file("fcstd", src), _TestCtx(tmp_path / "convert")
    )
    assert result.path is not None
    assert result.path.read_bytes() == mixed_scale.path.read_bytes()
