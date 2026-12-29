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
    if not multipart and len(instances) == len(scene.graph.nodes_geometry):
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
