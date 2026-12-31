"""Regression tests for assembly node collisions on 3MF interchange."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact

trimesh = pytest.importorskip("trimesh")


def test_3mf_part_named_world_keeps_placement(tmp_path: Path) -> None:
    scene = trimesh.Scene(base_frame="root")
    scene.geometry["box"] = trimesh.creation.box(extents=[2, 4, 6])
    for name, x in (("world", 50), ("sibling", -20)):
        scene.graph.update(
            frame_to=name,
            geometry="box",
            matrix=trimesh.transformations.translation_matrix([x, 0, 0]),
        )
    source = tmp_path / "fixture.3mf"
    scene.export(str(source))
    read = hop("mesh.threemf_read", Artifact.file("3mf", source), tmp_path)
    exported = hop("mesh.obj_write", read, tmp_path)
    mesh = trimesh.load(str(exported.path), force="mesh", process=False)
    parts = mesh.split(only_watertight=False)
    assert len(parts) == 2
    np.testing.assert_allclose(sorted(p.centroid[0] for p in parts), [-20, 50], rtol=0, atol=1e-10)


@pytest.mark.parametrize("label", ["empty", "plate"])
def test_glb_empty_frames_do_not_become_3mf_parts(tmp_path: Path, label: str) -> None:
    scene = trimesh.Scene()
    scene.geometry["plate"] = trimesh.creation.box(extents=[2, 4, 6])
    scene.graph.update(
        frame_to="group", matrix=trimesh.transformations.translation_matrix([7, 0, 0])
    )
    scene.graph.update(frame_from="group", frame_to="actual", geometry="plate", matrix=np.eye(4))
    scene.graph.update(frame_from="group", frame_to="datum", matrix=np.eye(4))
    scene.graph.update(frame_from="datum", frame_to=label, matrix=np.eye(4))
    source = tmp_path / "fixture.glb"
    scene.export(str(source))
    read = hop("mesh.glb_read", Artifact.file("glb", source), tmp_path)
    exported = hop("mesh.threemf_write", read, tmp_path)
    result = hop("mesh.threemf_read", exported, tmp_path).payload
    assert len(result.graph.nodes_geometry) == 1
    np.testing.assert_allclose(result.centroid, [7, 0, 0], rtol=0, atol=1e-10)
