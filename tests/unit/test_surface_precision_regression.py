"""Physical mesh checks across STL import and single-precision surface exports."""

from pathlib import Path

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.errors import EngiBridgeError, ErrorCode

trimesh = pytest.importorskip("trimesh")


def _convert(tmp_path: Path, src: Artifact, name: str, **options: object) -> Artifact:
    converter = ConverterRegistry.discover().get(f"mesh.{name}")()
    ctx = _TestCtx(tmp_path / name, "薄壁支架")
    ctx.options.update(options)
    result = converter.convert(src, ctx)
    converter.validate_output(result)
    return result


@pytest.mark.parametrize("width", [2, 2e-9])
def test_ascii_stl_multiple_solids_weld_per_part(tmp_path: Path, width: float) -> None:
    src = tmp_path / "两件.stl"
    parts = [trimesh.creation.box(extents=[width, 3, 4]) for _ in range(2)]
    parts[1].apply_translation([width, 0, 0])
    src.write_text("".join(part.export(file_type="stl_ascii") for part in parts), encoding="ascii")
    scene = _convert(tmp_path, Artifact.file("stl", src), "stl_read").payload
    assert len(scene.geometry) == 2
    for mesh in scene.geometry.values():
        assert mesh.is_watertight and len(mesh.vertices) == 8
        assert mesh.volume == pytest.approx(width * 12)
    out = _convert(tmp_path, Artifact.memory("@trimesh", scene), "off_write")
    back = _convert(tmp_path, out, "off_read").payload
    assert len(back.vertices) == 16 and back.body_count == 2 and back.is_watertight


@pytest.mark.parametrize(("x", "width"), [(0, 2e-9), (1e11, 0.5)])
def test_ascii_stl_does_not_weld_distinct_coordinates(
    tmp_path: Path, x: float, width: float
) -> None:
    mesh = trimesh.creation.box(extents=[width, 2, 3])
    mesh.apply_translation([x, 0, 0])
    out = _convert(tmp_path, Artifact.memory("@trimesh", mesh), "stl_write", stl_ascii=True)
    back = _convert(tmp_path, out, "stl_read").payload
    assert len(back.vertices) == 8 and back.is_watertight
    np.testing.assert_array_equal(back.bounds, mesh.bounds)


@pytest.mark.parametrize("target", ["stl", "ply", "glb", "gltf"])
def test_float32_must_not_reverse_triangle(tmp_path: Path, target: str) -> None:
    points = np.array([[0, 0, 0], [1.49, 0.51, 0], [1.51, 1.49, 0]]) + 1e7
    mesh = trimesh.Trimesh(vertices=points, faces=[[0, 1, 2]], process=False)
    src = Artifact.memory("@trimesh", mesh)
    with pytest.raises(EngiBridgeError, match="翻转") as exc:
        _convert(tmp_path, src, f"{target}_write")
    assert exc.value.code == ErrorCode.CONVERSION_FAILED
    assert not list((tmp_path / f"{target}_write").glob("*"))
    out = _convert(tmp_path, src, "stl_write", stl_ascii=True)
    back = _convert(tmp_path, out, "stl_read").payload
    np.testing.assert_array_equal(back.triangles, mesh.triangles)
