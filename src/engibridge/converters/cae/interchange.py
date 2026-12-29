"""Single-grid XDMF and Medit interchange through the simulation mesh hub."""

from __future__ import annotations

from typing import Any, ClassVar
from xml.etree import ElementTree as ET

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import (
    clone_mesh_shallow,
    import_meshio,
    import_numpy,
    read_meshio_artifact,
    write_meshio_artifact,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _verify_mesh(mesh: Any, out: Artifact, ctx: ConversionContext) -> None:
    """Some meshio writers skip unsupported cell blocks without raising."""
    ctx.check_cancelled()
    np = import_numpy()
    try:
        back = import_meshio().read(str(out.path), file_format=out.format_id)
        if not np.array_equal(mesh.points, back.points):
            raise ValueError("Node coordinates changed")
        source = mesh.cells_dict
        result = back.cells_dict
        if source.keys() != result.keys() or not all(
            np.array_equal(c, result[k]) for k, c in source.items()
        ):
            raise ValueError("Cell topology changed")
        if out.format_id == "medit":
            if mesh.point_data and not np.array_equal(
                mesh.point_data["medit:ref"], back.point_data["medit:ref"]
            ):
                raise ValueError("Node labels changed")
            if mesh.cell_data:
                labels = back.cell_data_dict["medit:ref"]
                for kind, array in mesh.cell_data_dict["medit:ref"].items():
                    if not np.array_equal(array, labels[kind]):
                        raise ValueError("Region labels changed")
        if out.format_id == "xdmf":
            for key, values in mesh.point_data.items():
                if not np.array_equal(values, back.point_data[key], equal_nan=True):
                    raise ValueError(f"Point field {key} changed")
            for key, fields in mesh.cell_data_dict.items():
                for cell_type, values in fields.items():
                    if not np.array_equal(
                        values, back.cell_data_dict[key][cell_type], equal_nan=True
                    ):
                        raise ValueError(f"Cell field {key} changed")
    except (Exception, SystemExit) as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"{out.format_id.upper()} 回读校验失败，请检查单元类型和字段或改用 VTU。",
            details=str(exc),
        ) from exc


@register
class XdmfReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.xdmf_read"
    source: ClassVar[str] = "xdmf"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = "读取单个网格及节点、单元数据，部分求解器元数据不保留。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "找不到 XDMF 文件。")
        ctx.check_cancelled()
        try:
            grids = 0
            for _, el in ET.iterparse(src.path):
                name = el.tag.rsplit("}", 1)[-1]
                if name == "Grid":
                    grids += 1
                if name == "DataItem":
                    fmt = el.get("Format", "XML")
                    if fmt == "HDF":
                        filename = (el.text or "").strip().split(":", 1)[0]
                        companion = (src.path.parent / filename).resolve()
                        if (
                            companion.parent != src.path.parent.resolve()
                            or not companion.is_file()
                            or companion.suffix.lower() not in {".h5", ".hdf5", ".hdf"}
                        ):
                            raise ValueError("Missing or non-local HDF5 file")
                    elif fmt != "XML":
                        raise ValueError("Unsupported XDMF data storage")
                el.clear()
            if grids != 1:
                raise ValueError("Expected one grid")
        except (ET.ParseError, OSError, ValueError) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "请使用单网格 XDMF，数据须内嵌为 XML 或存放于同目录的 HDF5 文件。",
                details=str(exc),
            ) from exc
        return read_meshio_artifact(
            src, ctx, file_format=self.source, source_format=self.source, require_h5py=True
        )


@register
class XdmfWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.xdmf_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "xdmf"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = "保留网格与支持的节点、单元字段，集合及求解器元数据可能丢失。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        # meshio emits Mixed for repeated blocks, which its XDMF reader cannot
        # decode for quadratic elements. Preserve row order in one uniform block.
        mesh = src.payload
        if mesh is not None and len(mesh.cells) > 1 and len({b.type for b in mesh.cells}) == 1:
            merged = import_meshio().Mesh(
                mesh.points,
                mesh.cells_dict,
                point_data=mesh.point_data,
                cell_data={k: [import_numpy().concatenate(v)] for k, v in mesh.cell_data.items()},
            )
            src = Artifact.memory(self.source, merged)
        out = write_meshio_artifact(
            src,
            ctx,
            file_format=self.target,
            suffix=".xdmf",
            target_format=self.target,
            require_h5py=True,
        )
        _verify_mesh(mesh, out, ctx)
        return out


@register
class MeditReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.medit_read"
    source: ClassVar[str] = "medit"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = "读取网格及整数区域编号，不读取独立的解文件。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(src, ctx, file_format=self.source, source_format=self.source)


def _integer_labels(fields: dict[str, Any], *, cells: bool) -> dict[str, Any]:
    """Prefer solver labels to arbitrary integer fields such as Gmsh dimension/tag pairs."""
    for key in dict.fromkeys(("medit:ref", "gmsh:physical", "su2:tag", *fields)):
        if key not in fields:
            continue
        arrays = fields[key] if cells else [fields[key]]
        if arrays and all(
            a.dtype.kind in "iu" and (a.ndim == 1 or a.shape[1:] == (1,)) for a in arrays
        ):
            labels = [a.reshape(-1) for a in arrays]
            return {"medit:ref": labels if cells else labels[0]}
    return {}


@register
class MeditWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.medit_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "medit"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = "导出线性单元以及一组节点和单元整数标记，物理场和其他集合不保留。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        for block in getattr(src.payload, "cells", ()):
            if block.type not in {
                "line",
                "triangle",
                "quad",
                "tetra",
                "hexahedron",
                "wedge",
                "pyramid",
            }:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, f"Medit 不支持 {block.type} 单元，请改用 VTU。"
                )
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少仿真网格。")
        m = clone_mesh_shallow(src.payload)
        m.point_data = _integer_labels(m.point_data, cells=False)
        m.cell_data = _integer_labels(m.cell_data, cells=True)
        out = write_meshio_artifact(
            Artifact.memory("@mesh", m),
            ctx,
            file_format=self.target,
            suffix=".mesh",
            target_format=self.target,
        )
        _verify_mesh(m, out, ctx)
        return out
