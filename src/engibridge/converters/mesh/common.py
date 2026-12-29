"""Shared lazy-import helpers for @trimesh 3D mesh converters."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from engibridge.converters.base import Artifact, ConversionContext
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _import_trimesh() -> Any:
    try:
        return importlib.import_module("trimesh")
    except ImportError as exc:
        raise EngiBridgeError(
            ErrorCode.ENGINE_MISSING,
            "缺少三维网格依赖库 trimesh。",
            hint="请运行 uv sync --extra mesh 安装 trimesh。",
            details=str(exc),
        ) from exc


def _geometry_has_vertices(obj: Any, trimesh: Any) -> bool:
    if isinstance(obj, trimesh.Trimesh):
        return len(obj.vertices) > 0
    if isinstance(obj, trimesh.PointCloud):
        return len(obj.vertices) > 0
    if isinstance(obj, trimesh.Scene):
        if not obj.geometry:
            return False
        return any(_geometry_has_vertices(geom, trimesh) for geom in obj.geometry.values())
    return False


def validate_geometry(obj: Any) -> None:
    np = importlib.import_module("numpy")
    parts = obj.geometry.values() if hasattr(obj, "geometry") else (obj,)
    for part in parts:
        vertices = part.vertices
        if not np.isfinite(vertices).all():
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "三维网格顶点含无效坐标。")
        faces = np.asarray(getattr(part, "faces", ()))
        if len(faces) and (faces.min() < 0 or faces.max() >= len(vertices)):
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "三角面片引用了不存在的顶点。")


def _check_float32(mesh: Any, fmt: str) -> None:
    """Reject triangles that collapse or flip when rounded to float32."""
    np = importlib.import_module("numpy")
    for part in mesh.geometry.values() if hasattr(mesh, "geometry") else (mesh,):
        if np.abs(part.vertices).max(initial=0) > np.finfo(np.float32).max:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "坐标超出单精度格式可表示的范围。")
        faces = np.asarray(getattr(part, "faces", ()))
        vertices = np.asarray(part.vertices)
        for start in range(0, len(faces), 65536):
            pts = vertices[faces[start : start + 65536]]
            rounded = pts.astype(np.float32).astype(np.float64)
            edges = rounded[:, 1:] - rounded[:, :1]
            normals = np.cross(edges[:, 0], edges[:, 1])
            original = pts[:, 1:] - pts[:, :1]
            before = np.cross(original[:, 0], original[:, 1])
            # Only reject faces that originally had a defined normal.
            if np.any(np.any(before != 0, axis=1) & ((before * normals).sum(axis=1) <= 0)):
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    f"{fmt.upper()} 单精度会使面片退化或翻转，请移近原点或改用 ASCII STL、OBJ。",
                )


def as_single_trimesh(
    payload: Any,
    *,
    require_faces: bool = True,
) -> Any:
    """Normalize a Trimesh or Scene payload into a single non-empty Trimesh."""
    trimesh = _import_trimesh()
    if payload is None:
        raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间三维网格数据对象。")

    mesh: Any
    if isinstance(payload, trimesh.Trimesh):
        mesh = payload
    elif isinstance(payload, trimesh.Scene):
        if not payload.geometry:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "三维场景中不包含任何有效网格几何。",
                hint="请确认源文件包含至少一个三维实体或三角面片。",
            )
        try:
            dumped = (
                payload.to_geometry()
                if hasattr(payload, "to_geometry")
                else payload.dump(concatenate=True)
            )
        except Exception as primary_exc:
            # Fallback: bake per-node transforms via Scene.dump() and strip conflicting visuals.
            try:
                raw_parts = payload.dump(concatenate=False)
                stripped: list[Any] = []
                for item in raw_parts:
                    if isinstance(item, trimesh.Trimesh) and len(item.vertices) > 0:
                        clean = trimesh.Trimesh(
                            vertices=item.vertices,
                            faces=item.faces,
                            process=False,
                        )
                        stripped.append(clean)
                if not stripped:
                    raise primary_exc
                dumped = trimesh.util.concatenate(stripped)
            except Exception as exc:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "无法将三维场景合并为单一三角网格。",
                    hint="请检查场景中的几何体是否有效。",
                    details=str(exc),
                ) from exc

        if isinstance(dumped, list):
            parts = [
                item
                for item in dumped
                if isinstance(item, trimesh.Trimesh) and len(item.vertices) > 0
            ]
            if not parts:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "三维场景中未找到可合并的三角网格。",
                )
            mesh = trimesh.util.concatenate(parts)
        elif isinstance(dumped, trimesh.Trimesh):
            mesh = dumped
        else:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "场景导出结果不是有效的三角网格对象。",
            )
    else:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"不支持的三维网格内存对象类型：{type(payload).__name__}。",
        )

    if len(mesh.vertices) == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "三维网格不包含任何顶点数据。",
        )
    if require_faces and len(mesh.faces) == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "目标格式要求三角面片，但当前网格不包含面片数据。",
            hint="点云数据请转换为 PLY 等支持点云的格式。",
        )
    return mesh


def _load_stl(path: Path, trimesh: Any) -> Any:
    """Disable tolerance welding even inside multi-solid ASCII STL files."""
    with path.open("rb") as stream:
        data = trimesh.exchange.stl.load_stl(stream)
    if "geometry" in data:
        return trimesh.Scene(
            {
                name: trimesh.Trimesh(**part, process=False)
                for name, part in data["geometry"].items()
            }
        )
    return trimesh.Trimesh(**data, process=False)


def load_trimesh_artifact(
    src: Artifact,
    ctx: ConversionContext,
    *,
    file_type: str,
    source_format: str,
    weld_vertices: bool = False,
) -> Artifact:
    """Load a 3D mesh file into an in-memory @trimesh Artifact."""
    if src.path is None or not src.path.is_file():
        raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源文件不存在。")

    ctx.check_cancelled()
    trimesh = _import_trimesh()
    ctx.report(0.15, f"正在读取 {source_format.upper()} 三维网格")

    if src.path.stat().st_size == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "源文件为空，无法解析三维网格。",
            hint="请检查文件是否已正确导出。",
        )

    try:
        if file_type == "stl":
            loaded = _load_stl(src.path, trimesh)
        else:
            loaded = trimesh.load(str(src.path), file_type=file_type, process=False)
    except EngiBridgeError:
        raise
    except Exception as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"无法解析 {source_format.upper()} 网格文件，文件可能已损坏或格式不受支持。",
            hint="请确认文件能在原三维软件中正常打开。",
            details=str(exc),
        ) from exc

    ctx.check_cancelled()
    if not _geometry_has_vertices(loaded, trimesh):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"{source_format.upper()} 文件未包含任何有效顶点或网格几何。",
            hint="请确认文件未损坏且包含三维几何实体。",
        )

    validate_geometry(loaded)
    if weld_vertices:
        # Weld exact duplicates within each solid. Quantizing to a fixed grid
        # merges thin walls and can overflow for large world coordinates.
        np = importlib.import_module("numpy")
        parts = loaded.geometry.values() if isinstance(loaded, trimesh.Scene) else (loaded,)
        for part in parts:
            _, keep, inverse = np.unique(
                np.asarray(part.vertices), axis=0, return_index=True, return_inverse=True
            )
            part.update_vertices(mask=keep, inverse=inverse.reshape(-1))

    ctx.report(1.0, "三维网格读取完成")
    return Artifact.memory("@trimesh", loaded, source_format=source_format)


def _write_export_result(result: Any, out_path: Path) -> None:
    if out_path.is_file() and out_path.stat().st_size > 0:
        return
    if isinstance(result, (bytes, bytearray)) and len(result) > 0:
        out_path.write_bytes(bytes(result))
    elif isinstance(result, str) and len(result) > 0:
        out_path.write_text(result, encoding="utf-8")


def export_trimesh_artifact(
    src: Artifact,
    ctx: ConversionContext,
    *,
    file_type: str,
    suffix: str,
    target_format: str,
    single_mesh: bool = False,
    require_faces: bool = True,
    allow_point_cloud: bool = False,
) -> Artifact:
    """Export an in-memory @trimesh Artifact to a single target mesh file."""
    if src.payload is None:
        raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间三维网格数据对象。")

    ctx.check_cancelled()
    trimesh = _import_trimesh()
    ctx.report(0.2, f"正在写出 {target_format.upper()} 三维网格")

    obj: Any = src.payload
    if allow_point_cloud and isinstance(obj, trimesh.PointCloud):
        if len(obj.vertices) == 0:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "点云数据为空，无法写出。")
    elif single_mesh:
        obj = as_single_trimesh(obj, require_faces=require_faces)
    else:
        if not _geometry_has_vertices(obj, trimesh):
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "三维网格为空，无法写出。")

    out_path = ctx.output_path(suffix)
    try:
        validate_geometry(obj)
        if file_type in ("stl", "glb", "ply"):
            _check_float32(obj, file_type)
        before = set(out_path.parent.iterdir()) if file_type == "obj" else set()
        kwargs = {"digits": 17} if file_type in ("obj", "off") else {}
        result = obj.export(file_obj=str(out_path), file_type=file_type, **kwargs)
        _write_export_result(result, out_path)
    except EngiBridgeError:
        raise
    except Exception as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"写出 {target_format.upper()} 三维网格失败。",
            hint="请检查源网格拓扑与依赖环境是否完整。",
            details=str(exc),
        ) from exc

    ctx.check_cancelled()
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"未能生成有效的 {target_format.upper()} 输出文件。",
        )

    ctx.report(1.0, "三维网格写出完成")
    extras: tuple[Path, ...] = ()
    if file_type == "obj":
        extras = tuple(
            sorted(
                p
                for p in out_path.parent.iterdir()
                if p != out_path and p not in before and p.is_file()
            )
        )
    return Artifact.file(target_format, out_path, extra_files=extras)


def export_gltf_artifact(src: Artifact, ctx: ConversionContext) -> Artifact:
    """Export an in-memory @trimesh Artifact to glTF 2.0 plus any companion buffer files."""
    if src.payload is None:
        raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间三维网格数据对象。")

    ctx.check_cancelled()
    trimesh = _import_trimesh()
    obj: Any = src.payload
    if not _geometry_has_vertices(obj, trimesh):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "三维网格为空，无法写出 glTF。")

    ctx.report(0.2, "正在写出 glTF 2.0 及附属缓冲区文件")
    out_path = ctx.output_path(".gltf")
    work_dir = out_path.parent
    work_dir.mkdir(parents=True, exist_ok=True)
    before = {p.resolve() for p in work_dir.iterdir() if p.is_file()}

    try:
        validate_geometry(obj)
        _check_float32(obj, "gltf")
        result = obj.export(file_obj=str(out_path), file_type="gltf")
        if isinstance(result, dict):
            for name, data in result.items():
                if not isinstance(data, (bytes, bytearray)):
                    continue
                key_name = Path(str(name)).name
                target_file = (
                    out_path if key_name.lower().endswith(".gltf") else work_dir / key_name
                )
                if not target_file.exists():
                    target_file.write_bytes(bytes(data))
        else:
            _write_export_result(result, out_path)
    except EngiBridgeError:
        raise
    except Exception as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "写出 glTF 2.0 网格失败。",
            hint="请检查网格几何是否包含非法数值。",
            details=str(exc),
        ) from exc

    ctx.check_cancelled()
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "未能生成有效的 glTF 输出文件。",
        )

    resolved_out = out_path.resolve()
    extras = tuple(
        sorted(
            (
                p
                for p in work_dir.iterdir()
                if p.is_file() and p.resolve() != resolved_out and p.resolve() not in before
            ),
            key=lambda p: p.name,
        )
    )
    ctx.report(1.0, "glTF 2.0 写出完成")
    return Artifact.file("gltf", out_path, extra_files=extras)
