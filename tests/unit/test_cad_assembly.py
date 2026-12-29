"""Mixed solid and independent shell assemblies must survive CAD meshing."""

import zipfile
from pathlib import Path

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.cad.gmsh_occ_conv import (
    GmshBrepToStepConverter,
    GmshBrepToTrimeshConverter,
    GmshFcstdToBrepConverter,
    GmshStepToBrepConverter,
    gmsh_occ_session,
)
from engibridge.converters.cad.tessellate import (
    GmshBrepVolumeMeshConverter,
    GmshIgesVolumeMeshConverter,
    GmshVolumeMeshConverter,
)
from engibridge.converters.cae.gmsh_conv import GmshWriteConverter
from engibridge.converters.cae.vtk_conv import VtuWriteConverter


def _assembly(tmp_path: Path, source: str) -> Path:
    pytest.importorskip("gmsh")
    src = tmp_path / f"混合装配.{source}"
    with gmsh_occ_session() as gmsh:
        occ = gmsh.model.occ
        occ.addRectangle(10, 0, 0, 3, 4)
        occ.addBox(0, 0, 0, 2, 3, 4)
        occ.addRectangle(14, 0, 0, 2, 1)
        occ.synchronize()
        gmsh.write(str(src))

    return src


@pytest.mark.parametrize("source", ["brep", "step", "iges"])
def test_mixed_assembly_has_only_independent_shells_and_volumes(
    tmp_path: Path, source: str
) -> None:
    meshio = pytest.importorskip("meshio")
    src = _assembly(tmp_path, source)
    ctx = _TestCtx(tmp_path / "mesh")
    converter = {
        "step": GmshVolumeMeshConverter,
        "brep": GmshBrepVolumeMeshConverter,
        "iges": GmshIgesVolumeMeshConverter,
    }[source]()
    result = converter.convert(Artifact.file(source, src), ctx)
    for writer in (VtuWriteConverter(), GmshWriteConverter()):
        out = writer.convert(result, ctx)
        assert out.path is not None
        mesh = meshio.read(out.path)
        assert set(mesh.cells_dict) == {"tetra", "triangle"}
        tet = mesh.points[mesh.cells_dict["tetra"]]
        volumes = np.linalg.det(tet[:, 1:] - tet[:, :1]) / 6
        assert np.all(volumes > 0)
        assert volumes.sum() == pytest.approx(24)
        tri = mesh.points[mesh.cells_dict["triangle"]]
        assert np.all(tri[:, :, 0] >= 10)
        areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
        tags = mesh.cell_data_dict["gmsh:geometrical"]["triangle"]
        assert sorted(areas[tags == t].sum() for t in np.unique(tags)) == pytest.approx([2, 12])
        assert np.unique(np.concatenate([c.data.ravel() for c in mesh.cells])).size == len(
            mesh.points
        )


@pytest.mark.parametrize("source", ["brep", "step"])
def test_mixed_exchange_and_surface_preserve_sheets(tmp_path: Path, source: str) -> None:
    pytest.importorskip("trimesh")
    src = _assembly(tmp_path, source)
    ctx = _TestCtx(tmp_path / "mesh")
    converter = GmshBrepToStepConverter() if source == "brep" else GmshStepToBrepConverter()
    result = converter.convert(Artifact.file(source, src), ctx)
    assert result.path is not None
    with gmsh_occ_session() as gmsh:
        gmsh.model.occ.importShapes(str(result.path), highestDimOnly=False)
        gmsh.model.occ.synchronize()
        assert len(gmsh.model.getEntities(3)) == 1
        assert len(gmsh.model.getEntities(2)) == 8
    assert result.meta["entity_count"] == 3
    part = result if source == "step" else Artifact.file("brep", src)
    mesh = GmshBrepToTrimeshConverter().convert(part, ctx).payload
    assert mesh.area == pytest.approx(66)
    np.testing.assert_allclose(mesh.extents, [16, 4, 4])


def test_multi_file_fcstd_keeps_sheet_in_mixed_part(tmp_path: Path) -> None:
    src = _assembly(tmp_path, "brep")
    second = tmp_path / "extra.brep"
    with gmsh_occ_session() as gmsh:
        gmsh.model.occ.addBox(-4, 0, 0, 1, 1, 1)
        gmsh.model.occ.synchronize()
        gmsh.write(str(second))
    package = tmp_path / "装配.fcstd"
    with zipfile.ZipFile(package, "w") as f:
        f.write(src, "Part1.brp")
        f.write(second, "Part2.brp")
    ctx = _TestCtx(tmp_path / "merged")
    output = GmshFcstdToBrepConverter().convert(Artifact.file("fcstd", package), ctx)
    assert output.path is not None
    with gmsh_occ_session() as gmsh:
        gmsh.model.occ.importShapes(str(output.path), highestDimOnly=False)
        gmsh.model.occ.synchronize()
        assert len(gmsh.model.getEntities(3)) == 2
        assert len(gmsh.model.getEntities(2)) == 14
