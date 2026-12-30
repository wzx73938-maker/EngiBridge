"""Check affine transforms survive glTF assemblies exported for manufacturing."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact
from engibridge.core.errors import EngiBridgeError

trimesh = pytest.importorskip("trimesh")


def _assembly(path: Path, scale: float) -> Artifact:
    scene = trimesh.Scene()
    scene.geometry["plate"] = trimesh.creation.box(extents=[1000, 20, 5])
    scene.graph.update(
        frame_to="parent",
        matrix=np.array([[0, -1, 0, 12], [1, 0, 0, 30], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=float),
    )
    for i, sign in enumerate((1, -1)):
        local = np.diag([sign * scale, 1.0, 1.0, 1.0])
        local[1, 3] = i * 50.0
        scene.graph.update(
            frame_from="parent", frame_to=f"plate{i}", geometry="plate", matrix=local
        )
    scene.export(str(path))
    return Artifact.file(path.suffix[1:], path)


@pytest.mark.parametrize("fmt", ["glb", "gltf"])
def test_nested_instances_preserve_small_scale_and_mirror(tmp_path: Path, fmt: str) -> None:
    src = _assembly(tmp_path / f"plates.{fmt}", 1.000004)
    loaded = hop(f"mesh.{fmt}_read", src, tmp_path)
    exported = hop("mesh.obj_write", loaded, tmp_path)
    mesh = trimesh.load(str(exported.path), force="mesh", process=False)
    parts = sorted(mesh.split(only_watertight=False), key=lambda part: part.centroid[0])
    assert len(parts) == 2
    for part, x in zip(parts, [-38.0, 12.0], strict=True):
        np.testing.assert_allclose(part.extents, [20.0, 1000.004, 5.0], rtol=0, atol=1e-9)
        np.testing.assert_allclose(part.centroid, [x, 30.0, 0.0], rtol=0, atol=1e-9)
        assert part.volume == pytest.approx(100000.4, abs=1e-8)


@pytest.mark.parametrize("fmt", ["glb", "gltf"])
def test_flattened_gl_scene_cannot_be_written_as_valid_solid(tmp_path: Path, fmt: str) -> None:
    src = _assembly(tmp_path / f"flat.{fmt}", 0.0)
    with pytest.raises(EngiBridgeError, match="变换"):
        hop(f"mesh.{fmt}_read", src, tmp_path)


@pytest.mark.parametrize("fmt", ["glb", "gltf"])
def test_nested_instances_preserve_plate_dimensions_through_3mf(tmp_path: Path, fmt: str) -> None:
    src = _assembly(tmp_path / f"plates.{fmt}", 1.000004)
    loaded = hop(f"mesh.{fmt}_read", src, tmp_path)
    exported = hop("mesh.threemf_write", loaded, tmp_path)
    result = hop("mesh.threemf_read", exported, tmp_path).payload
    assert len(result.graph.nodes_geometry) == 2
    np.testing.assert_allclose(result.extents, [70.0, 1000.004, 5.0], rtol=0, atol=1e-9)
