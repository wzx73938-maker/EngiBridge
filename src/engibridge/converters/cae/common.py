"""Shared lazy-import helpers for @mesh CAE converters."""

from __future__ import annotations

import html
import importlib
from math import prod
from typing import Any
from urllib.parse import quote, unquote

from engibridge.converters.base import Artifact, ConversionContext
from engibridge.converters.cae.vtu_sets import MARKER, decode_sets, encode_sets
from engibridge.core.errors import EngiBridgeError, ErrorCode

_VTK_TITLE = b"EngiBridge VTK v1"


def import_meshio() -> Any:
    try:
        meshio = importlib.import_module("meshio")
        # meshio 5.3 knows both VTK codes but omits their CellBlock dimensions.
        dims = importlib.import_module("meshio._mesh").topological_dimension
        for kind in ("wedge15", "pyramid13"):
            dims.setdefault(kind, 3)
        return meshio
    except ImportError as exc:
        raise EngiBridgeError(
            ErrorCode.ENGINE_MISSING,
            "缺少仿真网格依赖库 meshio。",
            hint="请运行 uv sync --extra cae 安装 meshio。",
            details=str(exc),
        ) from exc


def import_h5py() -> Any:
    try:
        return importlib.import_module("h5py")
    except ImportError as exc:
        raise EngiBridgeError(
            ErrorCode.ENGINE_MISSING,
            "缺少 HDF5 依赖库 h5py。",
            hint="请运行 uv sync --extra cae 安装 h5py。",
            details=str(exc),
        ) from exc


def import_numpy() -> Any:
    try:
        import numpy as np
    except ImportError as exc:
        raise EngiBridgeError(
            ErrorCode.ENGINE_MISSING,
            "缺少科学计算依赖库 numpy。",
            hint="请运行 uv sync 安装基础依赖。",
            details=str(exc),
        ) from exc
    return np


def ensure_3d_points(points: Any) -> Any:
    """Normalize a 2D or 3D point array into float64 shape (N, 3)."""
    np = import_numpy()
    arr = np.asarray(points, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "仿真网格不包含有效的节点坐标数组。",
        )
    if arr.shape[1] == 2:
        zeros = np.zeros((arr.shape[0], 1), dtype=np.float64)
        return np.hstack([arr, zeros])
    if arr.shape[1] >= 3:
        return np.ascontiguousarray(arr[:, :3], dtype=np.float64)
    raise EngiBridgeError(
        ErrorCode.CONVERSION_FAILED,
        f"仿真网格节点维度不受支持：{arr.shape[1]}。",
    )


def _has_valid_mesh(mesh: Any) -> bool:
    points = getattr(mesh, "points", None)
    if points is None or len(points) == 0:
        return False
    cells = getattr(mesh, "cells", None)
    if cells is None:
        return False
    if not any(len(block.data) > 0 for block in cells):
        return False
    validate_mesh(mesh)
    return True


def validate_mesh(mesh: Any) -> None:
    """Reject invalid geometry before indexing or invoking a native writer."""
    np = import_numpy()
    pts = np.asarray(mesh.points)
    if (
        pts.ndim != 2
        or pts.shape[1] not in (2, 3)
        or not len(pts)
        or pts.dtype.kind not in "fiu"
        or not np.isfinite(pts).all()
    ):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "网格坐标为空、维度不正确或含非有限数值。"
        )
    for block in mesh.cells:
        if not len(block.data):
            continue
        cells = np.asarray(block.data)
        if (
            cells.ndim != 2
            or not cells.size
            or cells.dtype.kind not in "iu"
            or cells.min() < 0
            or cells.max() >= len(pts)
        ):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"{block.type} 单元连接表无效或节点编号越界，请检查原网格。",
            )


def clone_mesh_shallow(mesh: Any) -> Any:
    """Create a shallow copy of a meshio.Mesh so writers cannot mutate caller payloads."""
    meshio = import_meshio()
    np = import_numpy()

    def native(values: Any) -> Any:
        array = np.asarray(values)
        return array if array.dtype.isnative else array.astype(array.dtype.newbyteorder("="))

    point_data = {k: native(v) for k, v in (getattr(mesh, "point_data", None) or {}).items()}
    cell_data = {
        k: [native(arr) for arr in v] for k, v in (getattr(mesh, "cell_data", None) or {}).items()
    }
    field_data = dict(getattr(mesh, "field_data", None) or {})
    point_sets = dict(getattr(mesh, "point_sets", None) or {})
    cell_sets = {k: list(v) for k, v in (getattr(mesh, "cell_sets", None) or {}).items()}
    cells = [(block.type, native(block.data)) for block in getattr(mesh, "cells", ())]
    return meshio.Mesh(
        points=native(mesh.points),
        cells=cells,
        point_data=point_data,
        cell_data=cell_data,
        field_data=field_data,
        point_sets=point_sets,
        cell_sets=cell_sets,
    )


def read_meshio_artifact(
    src: Artifact,
    ctx: ConversionContext,
    *,
    file_format: str,
    source_format: str,
    require_h5py: bool = False,
) -> Artifact:
    """Read a CAE mesh file via meshio into an in-memory @mesh Artifact."""
    if src.path is None or not src.path.is_file():
        raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源文件不存在。")

    ctx.check_cancelled()
    if require_h5py:
        import_h5py()
    meshio = import_meshio()
    ctx.report(0.15, f"正在读取 {source_format.upper()} 仿真网格")

    if src.path.stat().st_size == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "源文件为空，无法解析仿真网格。",
            hint="请确认网格文件已完整导出。",
        )

    try:
        mesh = meshio.read(str(src.path), file_format=file_format)
        if file_format == "vtu":
            with src.path.open("rb") as stream:
                stream.seek(-len(MARKER), 2)
                if stream.read() == MARKER:
                    decode_sets(mesh)
        elif file_format == "vtk":
            with src.path.open("rb") as stream:
                stream.readline(256)
                if stream.readline(256).rstrip() == _VTK_TITLE:
                    for attr in ("point_data", "cell_data"):
                        fields = getattr(mesh, attr)
                        decoded = {
                            ("" if k == "%" else unquote(k, errors="strict")): v
                            for k, v in fields.items()
                        }
                        if len(decoded) != len(fields):
                            raise ValueError("VTK 字段名解码后重复。")
                        setattr(mesh, attr, decoded)
                    decode_sets(mesh)
    except EngiBridgeError:
        raise
    except (Exception, SystemExit) as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"无法解析 {source_format.upper()} 仿真网格，文件可能已损坏或格式不匹配。",
            hint="请确认文件在原求解器或前后处理软件中可正常打开。",
            details=str(exc),
        ) from exc

    ctx.check_cancelled()
    if not _has_valid_mesh(mesh):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"{source_format.upper()} 仿真网格不包含有效的节点或单元。",
            hint="请确认文件包含非空网格拓扑。",
        )

    ctx.report(1.0, "仿真网格读取完成")
    return Artifact.memory("@mesh", mesh, source_format=source_format)


def _vtu_name(name: str) -> str:
    # meshio's streaming VTU writer interpolates attributes verbatim with the
    # system code page. XML references keep the file portable on Windows.
    if any(ord(ch) < 32 and ch not in "\t\r\n" for ch in name):
        raise ValueError("VTU 字段名包含非法控制字符")
    escaped = html.escape(name).encode("ascii", "xmlcharrefreplace").decode("ascii")
    return escaped.replace("\t", "&#9;").replace("\n", "&#10;").replace("\r", "&#13;")


def _vtk_components(values: Any) -> Any:
    # meshio reads legacy TENSORS as (n,3,3), but both VTK writers
    # require a single component axis to emit the correct tuple count.
    if values.ndim > 2:
        return values.reshape(len(values), prod(values.shape[1:]))
    return values


def _vtk_name(name: str) -> str:
    # Legacy FIELD names are single tokens. A lone % can represent the
    # empty name because literal % always becomes %25.
    if name == "METADATA":
        return "%4DETADATA"
    return quote(name, safe=":") or "%"


def write_meshio_artifact(
    src: Artifact,
    ctx: ConversionContext,
    *,
    file_format: str,
    suffix: str,
    target_format: str,
    require_h5py: bool = False,
    allow_stripped_fallback: bool = False,
) -> Artifact:
    """Write an in-memory @mesh Artifact to a CAE mesh file via meshio."""
    if src.payload is None:
        raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间仿真网格数据对象。")

    ctx.check_cancelled()
    if require_h5py:
        import_h5py()
    meshio = import_meshio()
    mesh = src.payload

    if not _has_valid_mesh(mesh):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "中间仿真网格不包含有效的节点或单元，无法写出。",
        )

    ctx.report(0.2, f"正在写出 {target_format.upper()} 仿真网格")
    out_path = ctx.output_path(suffix)

    try:
        mesh_copy = clone_mesh_shallow(mesh)
        has_sets = file_format == "vtu" and bool(mesh_copy.point_sets or mesh_copy.cell_sets)
        if file_format in ("vtk", "vtu"):
            if has_sets or file_format == "vtk":
                encode_sets(mesh_copy)
            name = _vtu_name if file_format == "vtu" else _vtk_name
            mesh_copy.point_data = {
                name(k): _vtk_components(v) for k, v in mesh_copy.point_data.items()
            }
            mesh_copy.cell_data = {
                name(k): [_vtk_components(v) for v in blocks]
                for k, blocks in mesh_copy.cell_data.items()
            }
        kwargs = {"data_format": "XML"} if file_format == "xdmf" else {}
        meshio.write(str(out_path), mesh_copy, file_format=file_format, **kwargs)
        if has_sets:
            with out_path.open("ab") as stream:
                stream.write(MARKER)
        elif file_format == "vtk":
            # Legacy VTK reserves its second line for a free-form title. Keep
            # the original length so binary payload offsets never change.
            with out_path.open("r+b") as stream:
                stream.readline(256)
                pos = stream.tell()
                title = stream.readline(256)
                if not title.endswith(b"\n") or len(title) <= len(_VTK_TITLE):
                    raise ValueError("VTK 标题行无效。")
                stream.seek(pos)
                stream.write(_VTK_TITLE.ljust(len(title) - 1))
    except Exception as first_exc:
        if not allow_stripped_fallback:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"写出 {target_format.upper()} 仿真网格失败。",
                hint="请检查源网格单元类型是否被目标格式支持。",
                details=str(first_exc),
            ) from first_exc
        ctx.log(
            "warning",
            f"完整写入 {target_format} 失败，尝试剥离物理场后保留集合重试：{first_exc}",
        )
        try:
            pts = ensure_3d_points(mesh.points)
            sets_mesh = meshio.Mesh(
                points=pts,
                cells=[(b.type, b.data) for b in mesh.cells],
                point_sets=dict(getattr(mesh, "point_sets", None) or {}),
                cell_sets={k: list(v) for k, v in (getattr(mesh, "cell_sets", None) or {}).items()},
            )
            meshio.write(str(out_path), sets_mesh, file_format=file_format)
        except Exception:
            try:
                pts = ensure_3d_points(mesh.points)
                clean_mesh = meshio.Mesh(
                    points=pts,
                    cells=[(b.type, b.data) for b in mesh.cells],
                )
                meshio.write(str(out_path), clean_mesh, file_format=file_format)
            except Exception as retry_exc:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    f"写出 {target_format.upper()} 仿真网格失败。",
                    hint="请检查源网格单元类型是否被目标格式支持。",
                    details=str(retry_exc),
                ) from retry_exc

    ctx.check_cancelled()
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"未能生成有效的 {target_format.upper()} 输出文件。",
        )

    ctx.report(1.0, "仿真网格写出完成")
    return Artifact.file(target_format, out_path)
