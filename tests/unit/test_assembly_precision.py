"""Engineering instances must preserve local details and non-rigid placement."""

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.mesh.threemf_conv import ThreeMfReadConverter, ThreeMfWriteConverter
from engibridge.core.errors import EngiBridgeError

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("lxml")


def _multi_model(tmp_path: Path, unit: str, offset: float, scale: float) -> Artifact:
    """Reuse object ID 1, with the archive listing parts in reverse reference order."""
    src = tmp_path / "ordered.3mf"
    with zipfile.ZipFile(src, "w") as out:
        for name, size in (("B", [7, 8, 9]), ("A", [2, 4, 6])):
            template = tmp_path / f"{name}.3mf"
            trimesh.creation.box(extents=size).export(template)
            with zipfile.ZipFile(template) as z:
                for entry in z.namelist():
                    if not entry.endswith(".model"):
                        if name == "A":
                            out.writestr(entry, z.read(entry))
                        continue
                    part = ET.fromstring(z.read(entry))
                    part.set("unit", unit)
                    part.find("{*}build").clear()
                    out.writestr(f"3D/{name}.model", ET.tostring(part))
        ns = part.tag.split("}")[0] + "}"
        root = ET.Element(ns + "model", unit=unit)
        resources = ET.SubElement(root, ns + "resources")
        assembly = ET.SubElement(resources, ns + "object", id="1")
        group = ET.SubElement(assembly, ns + "components")
        path = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"
        for name, x in (("A", offset), ("B", 0), ("A", 100)):
            ref = ET.SubElement(group, ns + "component", objectid="1")
            ref.set(path, f"/3D/{name}.model")
            ref.set("transform", f"{scale} 0 0 0 1 0 0 0 1 {x} 0 0")
        build = ET.SubElement(root, ns + "build")
        ET.SubElement(build, ns + "item", objectid="1")
        out.writestr("3D/3dmodel.model", ET.tostring(root))
    return ThreeMfReadConverter().convert(Artifact.file("3mf", src), _TestCtx(tmp_path))


@pytest.mark.parametrize(
    ("unit", "offset", "scale", "factor"),
    [
        ("millimeter", 10000, 1.000004, 1.0),
        ("inch", 1e9, 1.0, 25.4),
    ],
)
def test_multipart_local_precision(
    tmp_path: Path, unit: str, offset: float, scale: float, factor: float
) -> None:
    source = _multi_model(tmp_path, unit, offset, scale)
    written = ThreeMfWriteConverter().convert(source, _TestCtx(tmp_path))
    for scene in (
        source.payload,
        ThreeMfReadConverter().convert(written, _TestCtx(tmp_path)).payload,
    ):
        parts = sorted(scene.dump(), key=lambda m: m.bounds[0][0])
        assert len(parts) == 3
        np.testing.assert_allclose(
            parts[0].extents, np.array([7 * scale, 8, 9]) * factor, rtol=1e-12
        )
        np.testing.assert_allclose(
            parts[1].extents, np.array([2 * scale, 4, 6]) * factor, rtol=1e-12
        )
        np.testing.assert_allclose(
            parts[2].bounds.mean(axis=0), [offset * factor, 0, 0], rtol=1e-14
        )
        for geom in scene.geometry.values():
            assert abs(geom.vertices).max() < 10 * factor


def test_camera_named_parts_are_not_skipped(tmp_path: Path) -> None:
    scene = trimesh.Scene()
    scene.add_geometry(trimesh.creation.box(), node_name="housing")
    scene.add_geometry(trimesh.creation.box(extents=[2, 3, 5]), node_name="camera_mount")
    written = ThreeMfWriteConverter().convert(
        Artifact.memory("@trimesh", scene), _TestCtx(tmp_path)
    )
    result = ThreeMfReadConverter().convert(written, _TestCtx(tmp_path)).payload
    assert len(result.graph.nodes_geometry) == 2
    assert result.to_geometry().volume == pytest.approx(31)


def test_converting_inches_retains_named_instances(tmp_path: Path) -> None:
    scene = trimesh.Scene()
    scene.add_geometry(trimesh.creation.box(), node_name="Bracket")
    src = tmp_path / "inches.3mf"
    template = tmp_path / "base.3mf"
    scene.export(template)
    with zipfile.ZipFile(template) as z, zipfile.ZipFile(src, "w") as out:
        for entry in z.namelist():
            out.writestr(entry, z.read(entry).replace(b'unit="millimeter"', b'unit="inch"'))
    result = ThreeMfReadConverter().convert(Artifact.file("3mf", src), _TestCtx(tmp_path)).payload
    assert list(result.graph.nodes_geometry) == ["Bracket"]
    np.testing.assert_allclose(result.extents, np.full(3, 25.4))


def test_cross_model_cycle_raises(tmp_path: Path) -> None:
    _multi_model(tmp_path, "millimeter", 10000, 1.0)
    src = tmp_path / "cycle.3mf"
    with zipfile.ZipFile(tmp_path / "ordered.3mf") as z, zipfile.ZipFile(src, "w") as out:
        for entry in z.namelist():
            data = z.read(entry)
            if entry == "3D/A.model":
                data = z.read("3D/3dmodel.model").replace(b"/3D/A.model", b"/3D/3dmodel.model")
            out.writestr(entry, data)
    with pytest.raises(EngiBridgeError, match="3MF"):
        ThreeMfReadConverter().convert(Artifact.file("3mf", src), _TestCtx(tmp_path))


def test_scale_overflow_rejects_unusable_placements(tmp_path: Path) -> None:
    with pytest.raises(EngiBridgeError, match="3MF"):
        _multi_model(tmp_path, "inch", 1e308, 1.0)
