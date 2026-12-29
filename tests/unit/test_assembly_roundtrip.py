"""3MF assembly instances must survive repeated names and nested reuse."""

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


def _assembly(tmp_path: Path, depth: int, broken: bool = False) -> Artifact:
    model = trimesh.creation.box(extents=[2, 4, 6])
    model.apply_translation([1, 2, 3])
    template = tmp_path / "base.3mf"
    model.export(template)
    src = tmp_path / "装配.3mf"
    with zipfile.ZipFile(template) as z, zipfile.ZipFile(src, "w") as out:
        for name in z.namelist():
            data = z.read(name)
            if name.endswith(".model"):
                root = ET.fromstring(data)
                resources, build = root.find("{*}resources"), root.find("{*}build")
                build.clear()
                ns = root.tag.split("}")[0] + "}"
                for i in range(depth):
                    part = ET.SubElement(resources, ns + "object", id=str(i + 2))
                    group = ET.SubElement(part, ns + "components")
                    for dx in [0, 3 * 2**i]:
                        ref = "999" if broken and dx else str(i + 1)
                        ET.SubElement(
                            group,
                            ns + "component",
                            objectid=ref,
                            transform=f"1 0 0 0 1 0 0 0 1 {dx} 0 0",
                        )
                for sign in [1, -1]:
                    ET.SubElement(
                        build,
                        ns + "item",
                        objectid=str(depth + 1),
                        partnumber="Bolt",
                        transform=f"{sign} 0 0 0 1 0 0 0 1 {sign} 0 0",
                    )
                data = ET.tostring(root)
            out.writestr(name, data)
    return ThreeMfReadConverter().convert(Artifact.file("3mf", src), _TestCtx(tmp_path))


@pytest.mark.parametrize("depth", [0, 6])
def test_reused_mirrored_assembly(tmp_path: Path, depth: int) -> None:
    source = _assembly(tmp_path, depth)
    count = 2**depth
    for scene in (
        source.payload,
        trimesh.load(
            ThreeMfWriteConverter().convert(source, _TestCtx(tmp_path)).path, process=False
        ),
    ):
        assert len(scene.graph.nodes_geometry) == count * 2
        np.testing.assert_allclose(scene.bounds, [[-3 * count, 0, 0], [3 * count, 4, 6]])
        assert scene.to_geometry().volume == pytest.approx(48 * count * 2)


def test_missing_child_is_not_a_partial_success(tmp_path: Path) -> None:
    with pytest.raises(EngiBridgeError, match="3MF"):
        _assembly(tmp_path, 1, broken=True)
