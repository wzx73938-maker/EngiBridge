"""3MF additive manufacturing mesh read/write converters on the @trimesh hub."""

from __future__ import annotations

import importlib
import zipfile
from pathlib import Path
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.mesh.common import export_trimesh_artifact, load_trimesh_artifact
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _assembly_instances(path: Path, scene: Any, ctx: ConversionContext) -> Any:
    """Check single-model build paths before accepting a flattened scene."""
    import numpy as np
    import trimesh

    etree = importlib.import_module("lxml.etree")

    # Traverse just the graph records. Trimesh loads geometry in resource order,
    # but duplicate part numbers and deeply reused components may lose paths.
    groups: dict[str, list[Any]] = {}
    meshes: dict[str, None] = {}
    with zipfile.ZipFile(path) as archive:
        parts = [n for n in archive.namelist() if n.lower().endswith(".model")]
        if len(parts) != 1:
            return scene
        with archive.open(parts[0]) as stream:
            tags = ("{*}object", "{*}build", "{*}vertices", "{*}triangles")
            for _, el in etree.iterparse(stream, tag=tags, resolve_entities=False, no_network=True):
                if el.tag.endswith("object"):
                    key = el.attrib["id"]
                    if key in groups or key in meshes:
                        raise ValueError("Duplicate 3MF object ID")
                    if el.find("{*}mesh") is not None:
                        meshes[key] = None
                    else:
                        groups[key] = [dict(c.attrib) for c in el.iter("{*}component")]
                elif el.tag.endswith("build"):
                    groups[""] = [dict(c.attrib) for c in el.iter("{*}item")]
                el.clear()
    names = dict(zip(meshes, scene.geometry, strict=True))
    queue: list[tuple[str, Any, frozenset[str]]] = [("", np.eye(4), frozenset())]
    instances = []
    while queue:
        key, matrix, parents = queue.pop()
        if key in names:
            instances.append((names[key], matrix))
            continue
        if key in parents or not groups.get(key):
            raise ValueError("Missing or cyclic component")
        if len(queue) + len(instances) + len(groups[key]) > 250_000:
            raise ValueError("Too many 3MF instances")
        ctx.check_cancelled()
        for item in reversed(groups[key]):
            local = np.eye(4)
            if "transform" in item:
                local[:3, :] = np.array(item["transform"].split(), dtype=float).reshape(4, 3).T
            absolute = matrix @ local
            if not np.isfinite(absolute).all():
                raise ValueError("Invalid 3MF transform")
            queue.append((item["objectid"], absolute, parents | {key}))
    if len(instances) == len(scene.graph.nodes_geometry):
        return scene
    corrected = trimesh.Scene(metadata=scene.metadata.copy())
    for i, (name, matrix) in enumerate(instances):
        corrected.geometry[name] = scene.geometry[name]
        corrected.graph.update(frame_to=f"instance_{i}", geometry=name, matrix=matrix)
    return corrected


@register
class ThreeMfReadConverter(BaseConverter):
    id: ClassVar[str] = "mesh.threemf_read"
    source: ClassVar[str] = "3mf"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh", "py:lxml")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        loaded = load_trimesh_artifact(src, ctx, file_type="3mf", source_format=self.source)
        scene = loaded.payload
        if src.path is not None:
            try:
                scene = _assembly_instances(src.path, scene, ctx)
            except EngiBridgeError:
                raise
            except Exception as exc:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "3MF 装配引用缺失、变换无效或实例过多，已停止以避免漏件。",
                    details=str(exc),
                ) from exc
        unit = str(scene.metadata.get("units", "millimeter")).strip().lower()
        scale = {
            "micron": 0.001,
            "millimeter": 1.0,
            "millimeters": 1.0,
            "centimeter": 10.0,
            "inch": 25.4,
            "foot": 304.8,
            "meter": 1000.0,
        }.get(unit)
        if scale is None:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, f"不支持的 3MF 长度单位：{unit}。")
        if scale != 1.0:
            # Scale geometry and instance translations together.
            scene = scene.scaled(scale)
        scene.units = "mm"
        scene.metadata["units"] = "mm"
        return Artifact.memory("@trimesh", scene, source_format=self.source, source_unit=unit)


@register
class ThreeMfWriteConverter(BaseConverter):
    id: ClassVar[str] = "mesh.threemf_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "3mf"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh", "py:lxml")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return export_trimesh_artifact(
            src,
            ctx,
            file_type="3mf",
            suffix=".3mf",
            target_format=self.target,
            single_mesh=False,
        )
