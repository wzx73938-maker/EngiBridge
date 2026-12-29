"""Numerical checks for CAD bodies crossing the tessellation boundary."""

from pathlib import Path

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.cad.gmsh_occ_conv import GmshBrepToStepConverter, gmsh_occ_session
from engibridge.converters.cad.tessellate import (
    GmshBrepVolumeMeshConverter,
    GmshVolumeMeshConverter,
    ShapeTessellateConverter,
)
from engibridge.converters.cae.gmsh_conv import GmshWriteConverter
from engibridge.converters.cae.vtk_conv import VtuWriteConverter


@pytest.mark.parametrize("fmt", ["brep", "step"])
def test_multiple_cad_bodies_stay_identifiable_after_meshing(tmp_path: Path, fmt: str) -> None:
    pytest.importorskip("gmsh")
    meshio = pytest.importorskip("meshio")
    src = tmp_path / f"bodies.{fmt}"
    with gmsh_occ_session() as gmsh:
        gmsh.model.occ.addBox(0, 0, 0, 2, 3, 4)
        gmsh.model.occ.addBox(10, 0, 0, 3, 4, 5)
        gmsh.model.occ.synchronize()
        gmsh.write(str(src))

    ctx = _TestCtx(tmp_path / "mesh")
    reader = GmshVolumeMeshConverter() if fmt == "step" else GmshBrepVolumeMeshConverter()
    result = reader.convert(Artifact.file(fmt, src), ctx)
    for writer in (VtuWriteConverter(), GmshWriteConverter()):
        out = writer.convert(result, ctx)
        assert out.path and out.path.is_file()
        mesh = meshio.read(out.path)
        cells = mesh.cells_dict["tetra"]
        tags = mesh.cell_data_dict["gmsh:geometrical"]["tetra"]
        assert len(np.unique(tags)) == 2
        points = mesh.points[cells]
        volumes = np.linalg.det(points[:, 1:] - points[:, :1]) / 6
        assert np.all(volumes > 0)
        left = points[:, :, 0].mean(axis=1) < 5
        assert np.unique(tags[left]).size == np.unique(tags[~left]).size == 1
        assert volumes[left].sum() == pytest.approx(24)
        assert volumes[~left].sum() == pytest.approx(60)


@pytest.mark.parametrize("kind", ["cylinder", "sphere", "torus"])
def test_curved_ocp_solids_are_watertight(tmp_path: Path, kind: str) -> None:
    occ = pytest.importorskip("OCP.BRepPrimAPI")
    pytest.importorskip("trimesh")
    shape = {
        "cylinder": occ.BRepPrimAPI_MakeCylinder(10, 20),
        "sphere": occ.BRepPrimAPI_MakeSphere(10),
        "torus": occ.BRepPrimAPI_MakeTorus(10, 3),
    }[kind].Shape()
    src = Artifact.memory("@shape", shape)
    out = ShapeTessellateConverter().convert(src, _TestCtx(tmp_path))
    assert out.payload.is_watertight and out.payload.is_winding_consistent
    assert out.payload.is_volume


def test_open_sheet_is_not_declared_as_solid_in_step(tmp_path: Path) -> None:
    pytest.importorskip("gmsh")
    src = tmp_path / "open.brep"
    with gmsh_occ_session() as gmsh:
        gmsh.model.occ.addRectangle(0, 0, 0, 10, 20)
        gmsh.model.occ.synchronize()
        gmsh.write(str(src))
    out = GmshBrepToStepConverter().convert(Artifact.file("brep", src), _TestCtx(tmp_path))
    assert out.path and out.path.is_file()
    text = out.path.read_text(encoding="ascii")
    assert "MANIFOLD_SOLID_BREP" not in text and "CLOSED_SHELL" not in text
    with gmsh_occ_session() as gmsh:
        gmsh.model.occ.importShapes(str(out.path))
        gmsh.model.occ.synchronize()
        assert not gmsh.model.getEntities(3)
        [(_, tag)] = gmsh.model.getEntities(2)
        assert gmsh.model.occ.getMass(2, tag) == pytest.approx(200)
