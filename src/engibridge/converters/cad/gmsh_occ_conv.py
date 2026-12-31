"""Open-source OpenCASCADE B-Rep & high-precision tessellation converters via Gmsh OCC."""

from __future__ import annotations

import importlib
import math
import re
import shutil
import zipfile
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, ClassVar
from xml.etree import ElementTree as ET

from pydantic import BaseModel, Field

from engibridge.converters.base import (
    Artifact,
    BaseConverter,
    CadQuality,
    ConversionContext,
    Fidelity,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

# OpenCASCADE writes STEP as SI_UNIT(.MILLI.,.METRE.), IGES as 2HMM, and BREP
# without a unit header (millimetre convention). Pinning OCCTargetUnit="MM" on
# every session prevents process-wide OCCT static unit leakage across finalize()
# and guarantees exact physical scale preservation for mm / m / inch / ft inputs.
CANONICAL_OCC_UNIT: str = "MM"

# (curvature_points, diag_div_max, diag_div_min, floor_max_mm, floor_min_mm)
CAD_QUALITY_PRESETS: dict[CadQuality, tuple[int, float, float, float, float]] = {
    "draft": (24, 4.0, 150.0, 1.0, 1e-2),
    "standard": (48, 8.0, 500.0, 0.5, 1e-3),
    "high": (144, 16.0, 2000.0, 0.1, 1e-4),
}

_STEP_CONV_UNIT_RE = re.compile(
    r"CONVERSION_BASED_UNIT\s*\(\s*'([^']+)'",
    re.IGNORECASE,
)
_STEP_SI_UNIT_RE = re.compile(
    r"LENGTH_UNIT\s*\(\s*\)[^;]*?SI_UNIT\s*\(\s*(\.[A-Z]+\.|\$)\s*,\s*\.METRE\.\s*\)",
    re.IGNORECASE | re.DOTALL,
)


def _normalize_step_export(path: Path) -> None:
    """Fix the blank AP214 header emitted by some Gmsh/OCC builds, never user input."""
    with path.open("rb") as src:
        prefix = src.read(8192)
        header, marker, data = prefix.partition(b"ENDSEC;")
        if b"FILE_SCHEMA((''));" not in header:
            return
        if not marker or not re.search(
            rb"APPLICATION_PROTOCOL_DEFINITION\(\s*'international standard',"
            rb"\s*'automotive_design',",
            data,
        ):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "STEP 文件头缺失，无法确认应用协议。"
            )
        name = header.index(b"FILE_NAME(")
        description = header.index(b"FILE_DESCRIPTION(")
        schema = header.index(b"FILE_SCHEMA(")
        if name < description < schema:
            header = (
                header[:name]
                + header[description:schema]
                + header[name:description]
                + header[schema:]
            )
        header = header.replace(b"FILE_SCHEMA((''));", b"FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));")
        fixed = path.with_suffix(".normalized")
        with fixed.open("wb") as dst:
            dst.write(header + marker + data)
            shutil.copyfileobj(src, dst)
    fixed.replace(path)


def detect_step_length_unit(src_path: Path) -> str | None:
    """Best-effort inspection of a STEP file's declared ISO-10303-21 length unit."""
    try:
        # Read tail + head chunks where GLOBAL_UNIT_ASSIGNED_CONTEXT usually lives.
        size = src_path.stat().st_size
        with src_path.open("rb") as fh:
            if size <= 131_072:
                raw = fh.read()
            else:
                head = fh.read(65_536)
                fh.seek(max(size - 65_536, 0))
                raw = head + b"\n" + fh.read()
        text = raw.decode("latin-1", errors="ignore")
    except OSError:
        return None

    m_conv = _STEP_CONV_UNIT_RE.search(text)
    if m_conv:
        return m_conv.group(1).strip().upper()
    m_si = _STEP_SI_UNIT_RE.search(text)
    if m_si:
        prefix = m_si.group(1).strip().upper()
        if prefix == "$":
            return "M"
        if prefix == ".MILLI.":
            return "MM"
        if prefix == ".CENTI.":
            return "CM"
        if prefix == ".MICRO.":
            return "UM"
        return f"{prefix.strip('.')}M"
    return None


class GmshTessellateOptions(BaseModel):
    """Curvature-adaptive surface tessellation controls for Gmsh OpenCASCADE."""

    cad_quality: CadQuality = "standard"
    curvature_points: int | None = Field(default=None, ge=12, le=360)
    mesh_size_min: float | None = Field(default=None, gt=0)
    mesh_size_max: float | None = Field(default=None, gt=0)


def _pin_occ_canonical_units(gmsh: Any) -> None:
    """Force OpenCASCADE into deterministic millimetre space with unity scaling."""
    gmsh.option.setString("Geometry.OCCTargetUnit", CANONICAL_OCC_UNIT)
    gmsh.option.setNumber("Geometry.OCCScaling", 1.0)


@contextmanager
def gmsh_occ_session() -> Iterator[Any]:
    """Safely initialize and tear down an isolated Gmsh OpenCASCADE session."""
    gmsh: Any = importlib.import_module("gmsh")
    initialized = False
    try:
        try:
            gmsh.initialize(interruptible=False)
        except TypeError:
            gmsh.initialize()
        initialized = True
        gmsh.option.setNumber("General.Terminal", 0)
        _pin_occ_canonical_units(gmsh)
        gmsh.model.add("engibridge_occ")
        yield gmsh
    finally:
        if initialized:
            with suppress(Exception):
                gmsh.finalize()


def _safe_occ_import_path(src_path: Path, work_dir: Path, suffix: str) -> Path:
    """Return an import path safe for OpenCASCADE; falls back to ASCII staging if needed."""
    try:
        str(src_path).encode("ascii")
        return src_path
    except UnicodeEncodeError:
        staged = work_dir / f"occ_input{suffix}"
        work_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, staged)
        return staged


def _sew_surface_components_to_volumes(gmsh: Any) -> list[tuple[int, int]]:
    """Group disconnected boundary surfaces into closed shell components and build volumes."""
    surfs = list(gmsh.model.getEntities(2))
    if not surfs:
        return []

    edge_to_surfs: dict[int, list[int]] = {}
    surf_edges: dict[int, list[int]] = {}
    for _, s_tag in surfs:
        boundary = gmsh.model.getBoundary([(2, s_tag)], combined=False, oriented=False)
        edges = [abs(int(etag)) for dim, etag in boundary if dim == 1]
        surf_edges[s_tag] = edges
        for etag in edges:
            edge_to_surfs.setdefault(etag, []).append(s_tag)

    visited: set[int] = set()
    created = False
    for _, start_tag in surfs:
        if start_tag in visited:
            continue
        comp: list[int] = []
        queue: deque[int] = deque([start_tag])
        visited.add(start_tag)
        while queue:
            cur = queue.popleft()
            comp.append(cur)
            for etag in surf_edges.get(cur, ()):
                for nb in edge_to_surfs.get(etag, ()):
                    if nb not in visited:
                        visited.add(nb)
                        queue.append(nb)
        # OCC accepts open sheets as volumes. Require each edge twice,
        # including the two uses of a seam on a periodic surface.
        if any(len(edge_to_surfs[edge]) != 2 for tag in comp for edge in surf_edges[tag]):
            continue
        with suppress(Exception):
            sl = gmsh.model.occ.addSurfaceLoop(comp)
            gmsh.model.occ.addVolume([sl])
            created = True

    if created:
        gmsh.model.occ.synchronize()
    return list(gmsh.model.getEntities(3))


def import_occ_shapes(
    gmsh: Any,
    src_path: Path,
    work_dir: Path,
    *,
    source_format: str,
    heal_solids: bool = True,
) -> tuple[list[tuple[int, int]], tuple[float, float, float, float, float, float]]:
    """Import STEP/IGES/BREP into Gmsh OCC, sew closed shells to solids, and return bbox."""
    if not src_path.is_file() or src_path.stat().st_size == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"源 {source_format.upper()} 文件不存在或为空文件。",
            hint="请确认文件未损坏且包含有效三维实体或曲面。",
        )

    _pin_occ_canonical_units(gmsh)
    gmsh.option.setNumber("Geometry.OCCSewFaces", 1)
    gmsh.option.setNumber("Geometry.OCCAutoFix", 1)
    gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)

    suffix = src_path.suffix.lower() or f".{source_format}"
    # Import all dimensions so free shells next to solids are not discarded.
    try:
        gmsh.model.occ.importShapes(str(src_path.resolve()), highestDimOnly=False)
    except Exception as exc:
        staged = _safe_occ_import_path(src_path, work_dir, suffix)
        if source_format == "iges" and "Could not set OpenCASCADE target unit" in str(exc):
            # A fresh OCCT IGES reader can reject the explicit unit before its first
            # import. Use its native mm default for this read only, then re-pin MM.
            gmsh.option.setString("Geometry.OCCTargetUnit", "")
            try:
                gmsh.model.occ.importShapes(str(staged.resolve()), highestDimOnly=False)
            finally:
                _pin_occ_canonical_units(gmsh)
        elif staged != src_path:
            gmsh.model.occ.importShapes(str(staged.resolve()), highestDimOnly=False)
        else:
            raise

    gmsh.model.occ.synchronize()
    vols = list(gmsh.model.getEntities(3))
    surfs = list(gmsh.model.getEntities(2))
    if not vols and not surfs:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"无法从 {source_format.upper()} 文件中提取有效三维实体或曲面。",
            hint="请确认文件符合 ISO-10303 (STEP) / IGES / OpenCASCADE BREP 规范且未损坏。",
        )

    if heal_solids and not vols and surfs:
        with suppress(Exception):
            gmsh.model.occ.healShapes(
                dimTags=surfs,
                tolerance=1e-4,
                fixDegenerated=True,
                fixSmallEdges=True,
                fixSmallFaces=True,
                sewFaces=True,
                makeSolids=True,
            )
            gmsh.model.occ.synchronize()
            vols = list(gmsh.model.getEntities(3))
        if not vols:
            with suppress(Exception):
                vols = _sew_surface_components_to_volumes(gmsh)

    bb = gmsh.model.getBoundingBox(-1, -1)
    bbox = (float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]), float(bb[4]), float(bb[5]))
    if not all(math.isfinite(v) for v in bbox):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"{source_format.upper()} 文件几何包围盒无效。",
            hint="请检查源 CAD 模型是否存在退化或无穷大坐标。",
        )
    # Healing can renumber faces. Classify independent sheets only afterwards.
    boundary = set(gmsh.model.getBoundary(vols, combined=False, oriented=False)) if vols else set()
    free_faces = [face for face in gmsh.model.getEntities(2) if face not in boundary]
    return vols + free_faces, bbox


def _ensure_outward_normals(mesh: Any, trimesh: Any) -> Any:
    """Guarantee outward-pointing normals (positive signed volume) on every closed solid."""
    parts = mesh.split(only_watertight=False)
    if len(parts) <= 1:
        if mesh.is_watertight and float(mesh.volume) < 0.0:
            mesh.invert()
        return mesh

    changed = False
    for part in parts:
        if part.is_watertight and float(part.volume) < 0.0:
            part.invert()
            changed = True
    if not changed:
        return mesh
    return trimesh.util.concatenate(parts)


class _GmshBrepExchangeBase(BaseConverter):
    """Direct lossless/high-precision B-Rep exchange via built-in OpenCASCADE (Gmsh)."""

    requires: ClassVar[tuple[str, ...]] = ("py:gmsh",)
    cost_bias: ClassVar[float] = 0.5
    timeout_s: ClassVar[float] = 300.0
    _target_suffix: ClassVar[str]

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(
                ErrorCode.FILE_NOT_FOUND, f"源 {self.source.upper()} 文件不存在。"
            )
        ctx.check_cancelled()

        source_unit = detect_step_length_unit(src.path) if self.source == "step" else None
        out_path = ctx.output_path(self._target_suffix)
        ctx.report(0.15, f"使用内置 OpenCASCADE 导入 {self.source.upper()} 实体")
        entity_count = 0
        try:
            with gmsh_occ_session() as gmsh:
                entities, _ = import_occ_shapes(
                    gmsh,
                    src.path,
                    ctx.work_dir,
                    source_format=self.source,
                    heal_solids=True,
                )
                entity_count = len(entities)
                ctx.check_cancelled()
                ctx.report(0.65, f"正在写出精确 B-Rep {self.target.upper()} 文件")
                tmp_out = ctx.work_dir / f"occ_export{self._target_suffix}"
                gmsh.write(str(tmp_out))
                if not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        f"OpenCASCADE 未能生成有效的 {self.target.upper()} 文件。",
                    )
                if self.target == "step":
                    _normalize_step_export(tmp_out)
                shutil.move(str(tmp_out), str(out_path))
        except EngiBridgeError:
            raise
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - guard against C-extension / SystemExit
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"内置 OpenCASCADE 转换 {self.source.upper()} → {self.target.upper()} 失败。",
                hint="请确认源 CAD 文件完整且包含有效实体或曲面几何。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, f"{self.target.upper()} 实体导出完成")
        return Artifact.file(
            self.target,
            out_path,
            units=CANONICAL_OCC_UNIT,
            source_unit=source_unit or CANONICAL_OCC_UNIT,
            entity_count=entity_count,
        )


class _GmshToTrimeshBase(BaseConverter):
    """Curvature-adaptive high-precision B-Rep surface tessellation into @trimesh."""

    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    requires: ClassVar[tuple[str, ...]] = ("py:gmsh", "py:trimesh")
    cost_bias: ClassVar[float] = 0.5
    timeout_s: ClassVar[float] = 300.0
    options_model: ClassVar[type[BaseModel] | None] = GmshTessellateOptions
    loss_note: ClassVar[str] = (
        "由内置 OpenCASCADE (Gmsh) 按曲率自适应高精度离散为三角网格（统一毫米物理尺度）"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        np: Any = importlib.import_module("numpy")
        trimesh: Any = importlib.import_module("trimesh")

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(
                ErrorCode.FILE_NOT_FOUND, f"源 {self.source.upper()} 文件不存在。"
            )
        ctx.check_cancelled()
        opts = GmshTessellateOptions.model_validate(ctx.options)
        preset_curv, div_max, div_min, floor_max, floor_min = CAD_QUALITY_PRESETS[opts.cad_quality]
        curvature_points = (
            int(opts.curvature_points) if opts.curvature_points is not None else preset_curv
        )
        source_unit = detect_step_length_unit(src.path) if self.source == "step" else None
        ctx.work_dir.mkdir(parents=True, exist_ok=True)

        ctx.report(0.15, f"使用内置 OpenCASCADE 读取 {self.source.upper()} 实体")
        try:
            with gmsh_occ_session() as gmsh:
                _, bbox = import_occ_shapes(
                    gmsh,
                    src.path,
                    ctx.work_dir,
                    source_format=self.source,
                    heal_solids=True,
                )
                ctx.check_cancelled()
                diag = math.sqrt(
                    (bbox[3] - bbox[0]) ** 2 + (bbox[4] - bbox[1]) ** 2 + (bbox[5] - bbox[2]) ** 2
                )
                size_max = (
                    float(opts.mesh_size_max)
                    if opts.mesh_size_max is not None
                    else max(diag / div_max, floor_max)
                )
                size_min = (
                    float(opts.mesh_size_min)
                    if opts.mesh_size_min is not None
                    else max(diag / div_min, floor_min)
                )
                if size_min > size_max:
                    size_min = size_max
                gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", float(curvature_points))
                gmsh.option.setNumber("Mesh.MinimumCirclePoints", float(curvature_points))
                gmsh.option.setNumber("Mesh.MeshSizeMax", size_max)
                gmsh.option.setNumber("Mesh.MeshSizeMin", size_min)

                ctx.report(0.45, "正在执行曲率自适应高精度三角离散")
                gmsh.model.mesh.generate(2)
                ctx.check_cancelled()
                # Reading the kernel arrays avoids rounding coordinates to binary STL float32.
                node_tags, xyz, _ = gmsh.model.mesh.getNodes()
                types, _, connectivity = gmsh.model.mesh.getElements(2)
                if list(types) != [2] or not len(node_tags):
                    raise ValueError("Expected a non-empty linear triangle mesh")
                # Node tags are not necessarily contiguous or sorted.
                tags, indices = np.unique(connectivity[0], return_inverse=True)
                order = np.argsort(node_tags)
                rows = order[np.searchsorted(node_tags[order], tags)]
                if not np.array_equal(node_tags[rows], tags):
                    raise ValueError("Unknown Gmsh node tag")
                vertices = xyz.reshape(-1, 3)[rows]
                if not np.isfinite(vertices).all():
                    raise ValueError("Invalid CAD vertex")
                loaded = trimesh.Trimesh(
                    vertices=vertices, faces=indices.reshape(-1, 3), process=False
                )
                has_cavities = any(
                    len(gmsh.model.occ.getSurfaceLoops(tag)[0]) > 1
                    for _, tag in gmsh.model.getEntities(3)
                )
        except EngiBridgeError:
            raise
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - guard against C-extension / SystemExit
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"OpenCASCADE 曲面离散 {self.source.upper()} 失败。",
                hint="请检查 CAD 模型是否存在自交或退化曲面。",
                details=str(exc),
            ) from exc

        ctx.report(0.85, "校核网格法向与拓扑完整性")
        if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "离散后的三维网格不包含有效三角面片。",
            )

        # Remove any zero-area or degenerate sliver triangles.
        area_mask = np.asarray(loaded.area_faces, dtype=np.float64) > 1e-12
        nondeg_mask = np.asarray(loaded.nondegenerate_faces(height=1e-12), dtype=bool)
        valid_mask = area_mask & nondeg_mask
        if not bool(np.all(valid_mask)):
            loaded.update_faces(valid_mask)
            loaded.remove_unreferenced_vertices()
            if len(loaded.faces) == 0:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "离散后的三角面片全部退化，无法构建有效网格。",
                )

        # Inner shells have negative signed volume by design.
        if not has_cavities:
            loaded = _ensure_outward_normals(loaded, trimesh)

        ctx.report(1.0, "高精度曲面离散完成")
        return Artifact.memory(
            self.target,
            loaded,
            source_format=self.source,
            cad_quality=opts.cad_quality,
            units=CANONICAL_OCC_UNIT,
            source_unit=source_unit or CANONICAL_OCC_UNIT,
        )


@register
class GmshStepToIgesConverter(_GmshBrepExchangeBase):
    id: ClassVar[str] = "cad.gmsh_step_to_iges"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "iges"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "由内置 OpenCASCADE 导出 IGES，部分装配层级与颜色元数据不保留"
    _target_suffix: ClassVar[str] = ".igs"


@register
class GmshStepToBrepConverter(_GmshBrepExchangeBase):
    id: ClassVar[str] = "cad.gmsh_step_to_brep"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "brep"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _target_suffix: ClassVar[str] = ".brep"


@register
class GmshIgesToStepConverter(_GmshBrepExchangeBase):
    id: ClassVar[str] = "cad.gmsh_iges_to_step"
    source: ClassVar[str] = "iges"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _target_suffix: ClassVar[str] = ".step"


@register
class GmshIgesToBrepConverter(_GmshBrepExchangeBase):
    id: ClassVar[str] = "cad.gmsh_iges_to_brep"
    source: ClassVar[str] = "iges"
    target: ClassVar[str] = "brep"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _target_suffix: ClassVar[str] = ".brep"


@register
class GmshBrepToStepConverter(_GmshBrepExchangeBase):
    id: ClassVar[str] = "cad.gmsh_brep_to_step"
    source: ClassVar[str] = "brep"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _target_suffix: ClassVar[str] = ".step"


@register
class GmshBrepToIgesConverter(_GmshBrepExchangeBase):
    id: ClassVar[str] = "cad.gmsh_brep_to_iges"
    source: ClassVar[str] = "brep"
    target: ClassVar[str] = "iges"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "由内置 OpenCASCADE 导出 IGES，部分装配层级与颜色元数据不保留"
    _target_suffix: ClassVar[str] = ".igs"


@register
class GmshStepToTrimeshConverter(_GmshToTrimeshBase):
    id: ClassVar[str] = "cad.gmsh_step_to_trimesh"
    source: ClassVar[str] = "step"


@register
class GmshIgesToTrimeshConverter(_GmshToTrimeshBase):
    id: ClassVar[str] = "cad.gmsh_iges_to_trimesh"
    source: ClassVar[str] = "iges"


@register
class GmshBrepToTrimeshConverter(_GmshToTrimeshBase):
    id: ClassVar[str] = "cad.gmsh_brep_to_trimesh"
    source: ClassVar[str] = "brep"


def _fcstd_shapes(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Validate geometry references before exporting a partial or duplicated assembly."""
    shapes: dict[str, zipfile.ZipInfo] = {}
    manifest = "Document.xml"
    suffixes = (".brp", ".brep")
    if archive.namelist().count(manifest) > 1:
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "FreeCAD 文档中存在多个 Document.xml。")
    for info in archive.infolist():
        name = info.filename
        if info.is_dir() or name.startswith("__MACOSX/") or not name.lower().endswith(suffixes):
            continue
        if name in shapes:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, f"FreeCAD 文档中存在重名几何文件：{name}。"
            )
        shapes[name] = info

    # Older exports can contain raw shapes without a document manifest.
    if manifest in archive.namelist():
        try:
            with archive.open(manifest) as xml:
                for _, element in ET.iterparse(xml):
                    if element.tag == "Part":
                        ref = element.get("file", "")
                        if ref.lower().endswith(suffixes) and ref not in shapes:
                            raise EngiBridgeError(
                                ErrorCode.CONVERSION_FAILED,
                                f"Document.xml 引用的几何文件缺失：{ref}，已停止以避免遗漏零件。",
                            )
                    element.clear()
        except (ET.ParseError, LookupError, ValueError) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 FreeCAD 的 Document.xml，无法核对零件清单。",
                details=str(exc),
            ) from exc
    return list(shapes.values())


@register
class GmshFcstdToBrepConverter(BaseConverter):
    """Offline FreeCAD .FCStd B-Rep extractor powered by stdlib zipfile + built-in Gmsh OCC."""

    id: ClassVar[str] = "cad.gmsh_fcstd_to_brep"
    source: ClassVar[str] = "fcstd"
    target: ClassVar[str] = "brep"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    cost_bias: ClassVar[float] = 0.5
    requires: ClassVar[tuple[str, ...]] = ("py:gmsh",)
    loss_note: ClassVar[str] = (
        "纯离线提取 FreeCAD 文档内嵌 OpenCASCADE B-Rep 实体几何（免装 FreeCAD，不含参数化特征树）"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 FreeCAD (.FCStd) 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.1, "正在离线解析 FreeCAD 文档压缩包内的 B-Rep 几何")

        try:
            with zipfile.ZipFile(src.path, "r") as zf:
                brp_members = _fcstd_shapes(zf)
                if not brp_members:
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        "该 FreeCAD (.FCStd) 文件未包含可离线提取的 OpenCASCADE B-Rep 几何体。",
                        hint=(
                            "若文档仅含草图或纯网格对象，请在 FreeCAD 中导出为"
                            " .STEP 或 .STL 后再转换。"
                        ),
                    )

                extract_dir = ctx.work_dir / "fcstd_brp"
                extract_dir.mkdir(parents=True, exist_ok=True)
                staged_files: list[Path] = []
                for idx, info in enumerate(brp_members):
                    ctx.check_cancelled()
                    raw = zf.read(info)
                    if b"DBRep_DrawableShape" not in raw[:512] and b"CASCADE" not in raw[:512]:
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED,
                            f"内嵌几何文件无效：{info.filename}，已停止以避免遗漏零件。",
                        )
                    out_brp = extract_dir / f"part_{idx:04d}.brep"
                    out_brp.write_bytes(raw)
                    staged_files.append(out_brp)
        except EngiBridgeError:
            raise
        except zipfile.BadZipFile as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 FreeCAD (.FCStd) 文件，文件可能已损坏或并非有效的 FCStd 压缩包。",
                details=str(exc),
            ) from exc
        except OSError as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "读取 FreeCAD (.FCStd) 文件失败。",
                details=str(exc),
            ) from exc

        out_path = ctx.output_path(".brep")
        ctx.report(0.45, f"正在由内置 OpenCASCADE 合并 {len(staged_files)} 个 B-Rep 几何体")
        try:
            with gmsh_occ_session() as gmsh:
                for brp_file in staged_files:
                    ctx.check_cancelled()
                    if not gmsh.model.occ.importShapes(str(brp_file), highestDimOnly=False):
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED,
                            "文档中有无法导入的几何体，已停止以避免遗漏零件。",
                        )
                gmsh.model.occ.synchronize()
                if not (
                    gmsh.model.getEntities(3)
                    or gmsh.model.getEntities(2)
                    or gmsh.model.getEntities(1)
                ):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        "未能从 FreeCAD 文档中导入有效三维几何体。",
                    )
                if len(staged_files) == 1:
                    shutil.copy2(staged_files[0], out_path)
                    ctx.report(1.0, "FreeCAD B-Rep 离线提取完成")
                    return Artifact.file(self.target, out_path)
                staged_out = ctx.work_dir / "occ_fcstd_merged.brep"
                gmsh.write(str(staged_out))
                if not staged_out.is_file() or staged_out.stat().st_size == 0:
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        "内置 OpenCASCADE 未生成有效的 BREP 文件。",
                    )
                shutil.copy2(staged_out, out_path)
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "离线合并 FreeCAD B-Rep 几何失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "FreeCAD B-Rep 离线提取完成")
        return Artifact.file(self.target, out_path)
