"""Verify wedge mid-edge and face locations against native Gmsh, not a self-roundtrip."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact
from engibridge.converters.cae.common import import_meshio

gmsh = pytest.importorskip("gmsh")


def _vtk_wedge(points: np.ndarray) -> np.ndarray:
    # VTK quadratic wedge edge order, then the three quad centers for 18 nodes.
    edges = [(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (0, 3), (1, 4), (2, 5)]
    nodes = [*points[:6], *points[edges].mean(axis=1)]
    if len(points) == 18:
        faces = [(0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)]
        nodes.extend(points[faces].mean(axis=1))
    return np.asarray(nodes)


@pytest.mark.parametrize(("code", "kind"), [(13, "wedge18"), (18, "wedge15")])
def test_native_gmsh_wedge_to_vtu(tmp_path: Path, code: int, kind: str) -> None:
    path = tmp_path / "native.msh"
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("prism")
        mesh = gmsh.model.mesh
        points = mesh.getElementProperties(code)[4].reshape(-1, 3)
        tag = gmsh.model.addDiscreteEntity(3)
        ids = np.arange(1, len(points) + 1)
        mesh.addNodes(3, tag, ids, points.ravel())
        mesh.addElementsByType(tag, code, [1], ids)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    parsed = hop("cae.gmsh_read", Artifact.file("msh_gmsh", path), tmp_path)
    saved = hop("cae.vtu_write", parsed, tmp_path)
    back = hop("cae.vtu_read", saved, tmp_path).payload
    np.testing.assert_array_equal(back.points[back.cells_dict[kind][0]], _vtk_wedge(points))


@pytest.mark.parametrize(("code", "kind"), [(13, "wedge18"), (18, "wedge15")])
@pytest.mark.parametrize("multiple_tags", [False, True])
def test_export_wedge_in_native_gmsh(
    tmp_path: Path, code: int, kind: str, multiple_tags: bool
) -> None:
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        mesh = gmsh.model.mesh
        ref = mesh.getElementProperties(code)[4].reshape(-1, 3)
        points = _vtk_wedge(ref)
        data = {}
        if multiple_tags:
            points = np.vstack((points, points + [2, 0, 0]))
            data = {"gmsh:physical": [np.array([5, 6])]}
        ids = np.arange(len(points)).reshape(-1, len(ref))
        raw = import_meshio().Mesh(points, [(kind, ids.copy())], cell_data=data)
        saved = hop("cae.gmsh_write", Artifact.memory("@mesh", raw), tmp_path)
        np.testing.assert_array_equal(raw.cells_dict[kind], ids)
        gmsh.open(str(saved.path))
        _, nodes = mesh.getElementsByType(code)
        coords = np.asarray([mesh.getNode(int(i))[0] for i in nodes]).reshape(-1, len(ref), 3)
        expected = np.stack([ref, ref + [2, 0, 0]]) if multiple_tags else ref[None]
        np.testing.assert_array_equal(coords, expected)
    finally:
        gmsh.finalize()


@pytest.mark.parametrize("writing", [False, True])
def test_detect_meshio_wedge_order(monkeypatch: pytest.MonkeyPatch, writing: bool) -> None:
    from meshio.gmsh import common

    from engibridge.converters.cae.gmsh_conv import _align_wedge18
    from engibridge.core.errors import EngiBridgeError

    ids = np.arange(18)[None, :]
    mesh = import_meshio().Mesh(np.zeros((18, 3)), [("wedge18", ids.copy())])
    method = "_meshio_to_gmsh_order" if writing else "_gmsh_to_meshio_order"
    order = [0, 1, 2, 3, 4, 5, 6, 9, 7, 12, 14, 13, 8, 10, 11, 15, 17, 16]
    monkeypatch.setattr(
        common, method, lambda kind, data: data[:, np.argsort(order) if writing else order]
    )
    _align_wedge18(mesh, writing=writing)
    np.testing.assert_array_equal(mesh.cells[0].data, ids)
    monkeypatch.delattr(common, method)
    with pytest.raises(EngiBridgeError, match="Gmsh"):
        _align_wedge18(mesh, writing=writing)
