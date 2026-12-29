"""Netgen VOL and AFLR UGRID geometry with checked region labels."""

from __future__ import annotations

from pathlib import Path
from typing import Any, BinaryIO, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import (
    ensure_3d_points,
    import_meshio,
    import_numpy,
    read_meshio_artifact,
    validate_mesh,
    write_meshio_artifact,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import UGRID_BINARY_TAGS

_UGRID = {"triangle": 3, "quad": 4, "tetra": 4, "pyramid": 5, "wedge": 6, "hexahedron": 8}
_NETGEN = {
    *_UGRID,
    "vertex",
    "line",
    "triangle6",
    "quad8",
    "tetra10",
    "pyramid13",
    "wedge15",
    "hexahedron20",
}
_SURFACE = ("triangle", "quad")


def _prepare(src: Artifact, *, netgen: bool) -> Any:
    mesh = src.payload
    if mesh is None:
        raise EngiBridgeError(ErrorCode.INTERNAL, "缺少仿真网格。")
    validate_mesh(mesh)
    np = import_numpy()
    key = "netgen:index" if netgen else "ugrid:ref"
    fields = mesh.cell_data
    candidates = (
        key,
        "gmsh:physical",
        "netgen:index",
        "medit:ref",
        "su2:tag",
        "ugrid:ref",
        "gmsh:geometrical",
    )
    cells = []
    labels = []
    for i, block in enumerate(mesh.cells):
        if not len(block.data):
            continue
        if block.type not in (_NETGEN if netgen else _UGRID):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, f"目标格式不支持 {block.type} 单元，请改用 VTU。"
            )
        cells.append((block.type, block.data))
        if not netgen and block.type not in _SURFACE:
            labels.append(np.zeros(len(block.data), dtype=np.int64))
            continue
        ref = np.ones(len(block.data), dtype=np.int64)
        for name in candidates:
            # UGRID carries surface IDs only. The zero-filled volume array
            # is a placeholder and must not become a Netgen material ID.
            if name not in fields or (name == "ugrid:ref" and block.type not in _SURFACE):
                continue
            values = np.asarray(fields[name][i])
            if values.shape not in ((len(ref),), (len(ref), 1)) or values.dtype.kind not in "iu":
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, f"{name} 必须是每个单元一个整数。"
                )
            if name == "gmsh:physical" and not values.any() and "gmsh:geometrical" in fields:
                continue
            # Netgen's writer expands a dense name table up to the largest label.
            limit = 100_000 if netgen else 2_147_483_647
            if int(values.min()) < 0 or int(values.max()) > limit:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    f"区域或边界编号超出 0 至 {limit} 的导出范围，请改用 VTU。",
                )
            ref = values.reshape(-1).astype(np.int64)
            break
        labels.append(ref)
    if not cells:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "没有可写入的仿真单元。")
    return import_meshio().Mesh(ensure_3d_points(mesh.points), cells, cell_data={key: labels})


def _verify(mesh: Any, back: Any) -> None:
    np = import_numpy()
    source, result = mesh.cells_dict, back.cells_dict
    key = next(iter(mesh.cell_data))
    expected = mesh.cell_data_dict[key]
    actual = back.cell_data_dict.get(key, {})
    if (
        not np.array_equal(mesh.points, back.points)
        or source.keys() != result.keys()
        or any(
            not np.array_equal(nodes, result[kind])
            or not np.array_equal(expected[kind], actual.get(kind))
            for kind, nodes in source.items()
        )
    ):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "导出回读时坐标、连接关系或区域编号发生变化，请改用 VTU。"
        )


@register
class NetgenReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.netgen_read"
    source: ClassVar[str] = "netgen"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = "读取 VOL 网格与整数编号，几何约束和求解器配置不保留。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        out = read_meshio_artifact(src, ctx, file_format=self.source, source_format=self.source)
        np = import_numpy()
        # Netgen returns uint32 indices and list-valued region metadata.
        # Fluent expects signed connectivity and VTU expects numeric arrays.
        for block in out.payload.cells:
            block.data = block.data.astype(np.int64, copy=False)
        out.payload.field_data = {k: np.asarray(v) for k, v in out.payload.field_data.items()}
        return out


@register
class NetgenWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.netgen_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "netgen"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = "保留网格及一组区域和边界编号，不保留物理场、集合和区域名称。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ctx.check_cancelled()
        mesh = _prepare(src, netgen=True)
        out = write_meshio_artifact(
            Artifact.memory(self.source, mesh),
            ctx,
            file_format=self.target,
            suffix=".vol",
            target_format=self.target,
        )
        _verify(mesh, NetgenReadConverter().convert(out, ctx).payload)
        return out


def _ugrid_header(stream: BinaryIO, path: Path, binary: bool) -> tuple[int, list[int], str, str]:
    np = import_numpy()
    size = path.stat().st_size
    if binary:
        tag = Path(path.stem).suffix.lower()
        if tag not in UGRID_BINARY_TAGS:
            raise ValueError("Missing binary UGRID encoding suffix")
        endian = "<" if tag.startswith(".l") else ">"
        integer = endian + ("i8" if tag.endswith("l") else "i4")
        real = endian + ("f4" if tag.endswith("4") else "f8")
        header = np.fromfile(stream, dtype=integer, count=7)
    else:
        # Read text directly as float64, avoiding meshio's float32 conversion.
        integer, real = "int64", "float64"
        header = stream.readline(4096).split()
        if not all(v.isdigit() for v in header):
            raise ValueError("Invalid ASCII UGRID header")
    if len(header) != 7:
        raise ValueError("Invalid UGRID header length")
    n, *counts = map(int, header)
    if n < 1 or min(counts) < 0 or not any(counts):
        raise ValueError("Invalid number of points or elements")
    indices = sum(k * w for k, w in zip(counts, _UGRID.values(), strict=True)) + sum(counts[:2])
    if binary:
        expected = (7 + indices) * np.dtype(integer).itemsize + 3 * n * np.dtype(real).itemsize
        if expected != size:
            raise ValueError("UGRID byte count does not match its header or encoding")
    elif 3 * n + indices > size:
        raise ValueError("Truncated ASCII UGRID")
    return n, counts, integer, real


def _read_ugrid(path: Path, *, binary: bool = False) -> Any:
    np = import_numpy()
    with path.open("rb") as stream:
        n, counts, integer, real = _ugrid_header(stream, path, binary)

        def read(size: int, *, coords: bool = False) -> Any:
            data = np.fromfile(
                stream, dtype=real if coords else integer, count=size, sep="" if binary else " "
            )
            if len(data) != size:
                raise ValueError("Truncated UGRID section")
            return data.astype(np.float64 if coords else np.int64, copy=False)

        points = read(n * 3, coords=True).reshape(n, 3)
        cells = []
        labels: list[Any] = []
        for kind, count in zip(_UGRID, counts, strict=True):
            if kind == "tetra":
                labels.extend(read(k) for k in counts[:2] if k)
            if count:
                width = _UGRID[kind]
                nodes = read(count * width).reshape(count, width)
                if nodes.min() < 1 or nodes.max() > n:
                    raise ValueError("Node index out of bounds")
                if kind == "pyramid":
                    nodes = nodes[:, [1, 0, 3, 4, 2]]
                cells.append((kind, nodes - 1))
                if kind not in _SURFACE:
                    labels.append(np.zeros(count, dtype=np.int64))
        if stream.read(1):
            raise ValueError("Unexpected UGRID sections")
    mesh = import_meshio().Mesh(points, cells, cell_data={"ugrid:ref": labels})
    validate_mesh(mesh)
    return mesh


def _write_ugrid(path: Path, mesh: Any, *, binary: bool) -> None:
    np = import_numpy()
    blocks = mesh.cells_dict
    refs = mesh.cell_data_dict["ugrid:ref"]
    with path.open("wb") as stream:

        def write(values: Any, *, coords: bool = False) -> None:
            if binary:
                if not coords and np.max(values) > 2_147_483_647:
                    raise ValueError("LB8 index exceeds signed 32-bit range")
                np.asarray(values, dtype="<f8" if coords else "<i4").tofile(stream)
            else:
                np.savetxt(stream, values, fmt="%.17g" if coords else "%d")

        counts = [len(mesh.points), *(len(blocks.get(k, ())) for k in _UGRID)]
        write([counts])
        write(mesh.points, coords=True)
        for kind in _UGRID:
            if kind == "tetra":
                for surface in _SURFACE:
                    if surface in refs:
                        write(refs[surface])
            if kind in blocks:
                nodes = blocks[kind].astype(np.int64) + 1
                if kind == "pyramid":
                    nodes = nodes[:, [1, 0, 4, 2, 3]]
                write(nodes)


@register
class UgridReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.ugrid_read"
    source: ClassVar[str] = "ugrid"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = "仅支持 ASCII UGRID 的基本网格和表面边界编号，不含求解结果。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "找不到 UGRID 文件。")
        ctx.check_cancelled()
        binary = self.source == "ugrid_binary"
        ctx.report(0.1, "读取 UGRID 网格")
        try:
            mesh = _read_ugrid(src.path, binary=binary)
        except (OSError, ValueError, OverflowError) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法读取 UGRID，请核对编码后缀、单元计数、节点编号和文件完整性。",
                details=str(exc),
            ) from exc
        return Artifact.memory(self.target, mesh, source_format=self.source)


@register
class UgridBinaryReadConverter(UgridReadConverter):
    id: ClassVar[str] = "cae.ugrid_binary_read"
    source: ClassVar[str] = "ugrid_binary"
    loss_note: ClassVar[str] = "读取 C 二进制基本网格和表面编号，不支持追加数据段。"


@register
class UgridWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.ugrid_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "ugrid"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = "导出线性单元与表面边界编号，不保留体分区、场数据或集合。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ctx.check_cancelled()
        mesh = _prepare(src, netgen=False)
        binary = self.target == "ugrid_binary"
        path = ctx.output_path(".lb8.ugrid" if binary else ".ugrid")
        if not binary and Path(path.stem).suffix.lower() in UGRID_BINARY_TAGS | {
            ".lr4",
            ".lr8",
            ".r4",
            ".r8",
        }:
            if src.meta.get("source_format") != "ugrid_binary":
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "文件名包含 UGRID 二进制标识，请去掉 .lb8 等后缀后再导出文本。",
                )
            path = ctx.output_path(".ascii.ugrid")
        ctx.report(0.25, "写入 UGRID 网格")
        try:
            _write_ugrid(path, mesh, binary=binary)
            ctx.check_cancelled()
            _verify(mesh, _read_ugrid(path, binary=binary))
        except (OSError, ValueError, OverflowError) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "UGRID 网格写入或回读失败。", details=str(exc)
            ) from exc
        return Artifact.file(self.target, path)


@register
class UgridBinaryWriteConverter(UgridWriteConverter):
    id: ClassVar[str] = "cae.ugrid_binary_write"
    target: ClassVar[str] = "ugrid_binary"
