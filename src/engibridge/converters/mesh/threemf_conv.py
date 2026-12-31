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

_Object = tuple[str, str]
_Reference = tuple[_Object, str | None]
_PART_PATH = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"


def _root_part(archive: zipfile.ZipFile, files: dict[str, str], etree: Any) -> str:
    if "_rels/.rels" in files:
        with archive.open(files["_rels/.rels"]) as stream:
            for _, rel in etree.iterparse(
                stream, tag="{*}Relationship", resolve_entities=False, no_network=True
            ):
                if (
                    rel.get("Type")
                    == "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
                ):
                    return str(rel.attrib["Target"]).strip("/").lower()
    return "3d/3dmodel.model"


def _assembly_parts(
    archive: zipfile.ZipFile, ctx: ConversionContext
) -> tuple[dict[_Object, list[_Reference]], dict[_Object, None], bool]:
    """Follow production references in the same resource order as the mesh loader."""
    etree = importlib.import_module("lxml.etree")
    groups: dict[_Object, list[_Reference]] = {}
    meshes: dict[_Object, None] = {}
    files = {n.lower(): n for n in archive.namelist()}
    root = _root_part(archive, files, etree)
    parts = [root]
    seen = {root}
    unit = ""
    tags = ("{*}object", "{*}build", "{*}vertices", "{*}triangles", "{*}model")
    for part in parts:
        ctx.check_cancelled()
        with archive.open(files[part]) as stream:
            for _, el in etree.iterparse(stream, tag=tags, resolve_entities=False, no_network=True):
                if el.tag.endswith("model"):
                    current = el.get("unit", "millimeter").strip().lower()
                    if current == "millimeters":
                        current = "millimeter"
                    if unit and unit != current:
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED,
                            "3MF 根装配与子模型单位不一致，请先统一长度单位。",
                        )
                    unit = current
                elif el.tag.endswith("object"):
                    key = (part, el.attrib["id"])
                    if key in groups or key in meshes:
                        raise ValueError("Duplicate 3MF object ID")
                    if el.find("{*}mesh") is not None:
                        meshes[key] = None
                    else:
                        groups[key] = []
                        for c in el.iter("{*}component"):
                            child = c.get(_PART_PATH, part).strip("/").lower()
                            if child not in seen:
                                seen.add(child)
                                parts.append(child)
                            ref = (child, c.attrib["objectid"])
                            groups[key].append((ref, c.get("transform")))
                elif part == root and el.tag.endswith("build"):
                    groups["", ""] = [
                        ((root, c.attrib["objectid"]), c.get("transform"))
                        for c in el.iter("{*}item")
                    ]
                el.clear()
    return groups, meshes, len(parts) > 1


def _assembly_instances(path: Path, scene: Any, ctx: ConversionContext) -> Any:
    """Validate build paths, including duplicate part numbers and reused components."""
    import numpy as np
    import trimesh

    with zipfile.ZipFile(path) as archive:
        groups, meshes, multipart = _assembly_parts(archive, ctx)
    names = dict(zip(meshes, scene.geometry, strict=True))
    queue: list[tuple[_Object, Any, frozenset[_Object]]] = [(("", ""), np.eye(4), frozenset())]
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
        for ref, transform in reversed(groups[key]):
            local = np.eye(4)
            if transform is not None:
                local[:3, :] = np.array(transform.split(), dtype=float).reshape(4, 3).T
            absolute = matrix @ local
            if not np.isfinite(absolute).all() or np.linalg.slogdet(absolute[:3, :3])[0] == 0:
                raise ValueError("Invalid 3MF transform")
            queue.append((ref, absolute, parents | {key}))
    # A child build can mask a missing root instance even when counts match.
    # A part named like the base frame becomes a self-edge and loses its placement.
    nodes = scene.graph.nodes_geometry
    if not multipart and scene.graph.base_frame not in nodes and len(instances) == len(nodes):
        return scene
    corrected = trimesh.Scene(metadata=scene.metadata.copy())
    for i, (name, matrix) in enumerate(instances):
        corrected.geometry[name] = scene.geometry[name]
        corrected.graph.update(frame_to=f"instance_{i}", geometry=name, matrix=matrix)
    return corrected


def _scale_units(scene: Any, scale: float) -> None:
    """Do not bake a distant instance's translation into every copy's vertices."""
    import numpy as np

    with np.errstate(over="raise", invalid="raise"):
        for mesh in scene.geometry.values():
            mesh.apply_scale(scale)
        edges = scene.graph.to_edgelist()
        scene.graph.clear()
        for parent, child, data in edges:
            matrix = np.array(data["matrix"], dtype=float)
            matrix[:3, 3] *= scale
            data["matrix"] = matrix
            scene.graph.update(frame_from=parent, frame_to=child, **data)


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
        if src.path is not None:
            try:
                scene = _assembly_instances(src.path, scene, ctx)
                if scale != 1.0:
                    _scale_units(scene, scale)
            except EngiBridgeError:
                raise
            except Exception as exc:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "3MF 装配引用缺失、变换无效或实例过多，已停止以避免漏件。",
                    details=str(exc),
                ) from exc
        # Small intentional scale and shear must not be projected onto a rotation.
        scene.graph.repair_rigid = None
        scene.units = "mm"
        scene.metadata["units"] = "mm"
        return Artifact.memory("@trimesh", scene, source_format=self.source, source_unit=unit)


def _prepare_3mf_scene(src: Artifact) -> Artifact:
    """Keep only assembly paths that end in geometry, including camera-named parts."""
    scene = src.payload
    graph = getattr(scene, "graph", None)
    if graph is None:
        return src
    import trimesh

    # Trimesh exports an empty leaf as a reference to a mesh with the same name.
    keep = {graph.base_frame}
    for node in graph.nodes_geometry:
        while node not in keep:
            keep.add(node)
            node = graph.transforms.parents[node]
    if len(keep) == 1:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "3MF 装配中没有可导出的网格实例。")

    reserved = set(graph.nodes)
    rename = {}
    for node in graph.nodes:
        if node in keep and node != graph.base_frame and str(node).startswith("camera"):
            alias = trimesh.util.unique_name(f"part_{node}", reserved)
            rename[node] = alias
            reserved.add(alias)
    if not rename and len(keep) == len(reserved):
        return src
    result = trimesh.Scene(base_frame=graph.base_frame, metadata=scene.metadata.copy())
    result.geometry.update(scene.geometry)
    for a, b, data in graph.to_edgelist():
        if b in keep:
            result.graph.update(frame_from=rename.get(a, a), frame_to=rename.get(b, b), **data)
    return Artifact.memory("@trimesh", result)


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
            _prepare_3mf_scene(src),
            ctx,
            file_type="3mf",
            suffix=".3mf",
            target_format=self.target,
            single_mesh=False,
        )
