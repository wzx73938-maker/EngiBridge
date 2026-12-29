"""B-Rep surface tessellation (@shape -> @trimesh) and Gmsh volume meshing (step -> @mesh)."""

from __future__ import annotations

import importlib
import math
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cad.gmsh_occ_conv import gmsh_occ_session, import_occ_shapes
from engibridge.converters.cad.ocp_conv import extract_shape
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


class TessellateOptions(BaseModel):
    """User-configurable chordal and angular tessellation tolerances."""

    linear_deflection: float = Field(default=0.1, gt=0)
    angular_deflection: float = Field(default=0.5, gt=0)


@register
class ShapeTessellateConverter(BaseConverter):
    id: ClassVar[str] = "cad.shape_tessellate"
    source: ClassVar[str] = "@shape"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    requires: ClassVar[tuple[str, ...]] = ("py:OCP", "py:trimesh")
    loss_note: ClassVar[str] = "实体 B-Rep 曲面离散为三角面片（默认弦高 0.1 mm）"
    options_model: ClassVar[type[BaseModel] | None] = TessellateOptions

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        trimesh: Any = importlib.import_module("trimesh")
        BRep_Tool = importlib.import_module("OCP.BRep").BRep_Tool
        BRepMesh_IncrementalMesh = importlib.import_module("OCP.BRepMesh").BRepMesh_IncrementalMesh
        topabs_mod: Any = importlib.import_module("OCP.TopAbs")
        TopAbs_FACE = topabs_mod.TopAbs_FACE
        TopAbs_REVERSED = topabs_mod.TopAbs_REVERSED
        TopExp_Explorer = importlib.import_module("OCP.TopExp").TopExp_Explorer
        TopLoc_Location = importlib.import_module("OCP.TopLoc").TopLoc_Location
        TopoDS = importlib.import_module("OCP.TopoDS").TopoDS

        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间实体几何对象。")
        ctx.check_cancelled()

        opts = TessellateOptions.model_validate(ctx.options)
        shape = extract_shape(src.payload)
        if shape is None or (callable(getattr(shape, "IsNull", None)) and shape.IsNull()):
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "输入实体几何为空，无法离散化。")

        ctx.report(0.15, "正在执行 B-Rep 曲面三角剖分")
        try:
            mesher = BRepMesh_IncrementalMesh(
                shape,
                opts.linear_deflection,
                False,
                opts.angular_deflection,
                True,
            )
            mesher.Perform()
            ctx.check_cancelled()

            vertices: list[tuple[float, float, float]] = []
            faces: list[tuple[int, int, int]] = []
            vertex_offset = 0

            # OCP 8 exposes TopoDS.Face, while 7.x uses Face_s.
            as_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
            explorer = TopExp_Explorer(shape, TopAbs_FACE)
            while explorer.More():
                face = as_face(explorer.Current())
                loc = TopLoc_Location()
                tri = BRep_Tool.Triangulation_s(face, loc)
                if tri is not None:
                    trsf = loc.Transformation()
                    nb_nodes = int(tri.NbNodes())
                    nb_tris = int(tri.NbTriangles())
                    for i in range(1, nb_nodes + 1):
                        pt = tri.Node(i).Transformed(trsf)
                        vertices.append((float(pt.X()), float(pt.Y()), float(pt.Z())))

                    reversed_face = face.Orientation() == TopAbs_REVERSED
                    for i in range(1, nb_tris + 1):
                        n1, n2, n3 = tri.Triangle(i).Get()
                        i1 = vertex_offset + int(n1) - 1
                        i2 = vertex_offset + int(n2) - 1
                        i3 = vertex_offset + int(n3) - 1
                        if reversed_face:
                            faces.append((i1, i3, i2))
                        else:
                            faces.append((i1, i2, i3))
                    vertex_offset += nb_nodes
                explorer.Next()
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "实体曲面离散化失败。",
                hint="请尝试调整弦高容差参数或检查实体拓扑有效性。",
                details=str(exc),
            ) from exc

        if not vertices or not faces:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "实体几何未生成有效三角面片。",
                hint="请确认模型包含可网格化的三维曲面或实体。",
            )

        ctx.report(0.85, "构建表面网格对象")
        # Adjacent faces have separate node indices. Join exact matches only.
        unique, inverse = np.unique(
            np.asarray(vertices, dtype=np.float64), axis=0, return_inverse=True
        )
        indices = inverse.ravel()[np.asarray(faces, dtype=np.int64)]
        # At a pole, distinct parametric nodes can collapse to a single position.
        # Drop only repeated-index triangles, never thin but distinct features.
        a, b, c = indices.T
        valid = (a != b) & (b != c) & (a != c)
        if not valid.any():
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "实体三角面片全部退化。")
        mesh = trimesh.Trimesh(vertices=unique, faces=indices[valid], process=False)
        ctx.report(1.0, "曲面离散完成")
        return Artifact.memory(
            self.target,
            mesh,
            linear_deflection=opts.linear_deflection,
            angular_deflection=opts.angular_deflection,
        )


_VOLUME_CELL_TYPES = frozenset(
    {"tetra", "hexahedron", "wedge", "pyramid", "tetra10", "hexahedron20"}
)
_SURFACE_CELL_TYPES = frozenset({"triangle", "quad", "triangle6", "quad8", "quad9"})


class _GmshVolumeMeshBase(BaseConverter):
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    requires: ClassVar[tuple[str, ...]] = ("py:gmsh", "py:meshio")
    loss_note: ClassVar[str] = "使用内置 OpenCASCADE (Gmsh) 自动划分三维四面体仿真体网格"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        meshio: Any = importlib.import_module("meshio")

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(
                ErrorCode.FILE_NOT_FOUND, f"源 {self.source.upper()} 文件不存在。"
            )
        ctx.check_cancelled()
        ctx.report(0.1, "初始化内置 OpenCASCADE (Gmsh) 网格内核")

        ctx.work_dir.mkdir(parents=True, exist_ok=True)
        tmp_msh = ctx.work_dir / "occ_volume_mesh.msh"
        try:
            with gmsh_occ_session() as gmsh:
                ctx.report(0.25, f"导入 {self.source.upper()} 实体至 OpenCASCADE")
                entities, bbox = import_occ_shapes(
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
                quality = str(ctx.options.get("cad_quality", "standard"))
                vol_presets: dict[str, tuple[int, float, float, float, float]] = {
                    "draft": (24, 6.0, 200.0, 1.0, 1e-2),
                    "standard": (36, 10.0, 400.0, 0.5, 1e-3),
                    "high": (72, 18.0, 1000.0, 0.2, 1e-4),
                }
                curv_pts, div_max, div_min, floor_max, floor_min = vol_presets.get(
                    quality, vol_presets["standard"]
                )
                size_max = float(ctx.options.get("mesh_size_max", max(diag / div_max, floor_max)))
                size_min = float(ctx.options.get("mesh_size_min", max(diag / div_min, floor_min)))
                if size_min > size_max:
                    size_min = size_max
                gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", float(curv_pts))
                gmsh.option.setNumber("Mesh.MinimumCirclePoints", float(curv_pts))
                gmsh.option.setNumber("Mesh.CharacteristicLengthMin", size_min)
                gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size_max)
                gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
                gmsh.option.setNumber("Mesh.Binary", 0)

                has_volumes = any(dim == 3 for dim, _ in entities)
                sheets = {tag for dim, tag in entities if dim == 2}
                ctx.report(0.5, "生成三维四面体体网格中" if has_volumes else "生成二维曲面网格中")
                gmsh.model.mesh.generate(3 if has_volumes else 2)
                ctx.check_cancelled()
                if has_volumes and sheets:
                    # Only the solid skin is redundant; standalone shells carry their own cells.
                    for _, tag in gmsh.model.getEntities(2):
                        if tag not in sheets:
                            gmsh.model.mesh.removeElements(2, tag)
                gmsh.write(str(tmp_msh))
        except EngiBridgeError:
            raise
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - guard against C-extension / SystemExit
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "Gmsh 自动体网格划分失败。",
                hint="请确认 CAD 模型为有效实体且无自交曲面。",
                details=str(exc),
            ) from exc

        if not tmp_msh.is_file() or tmp_msh.stat().st_size == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "Gmsh 未能生成有效的仿真网格文件。",
            )

        ctx.report(0.85, "加载仿真网格并清理辅助低维单元")
        try:
            mesh = meshio.read(str(tmp_msh), file_format="gmsh")
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "读取 Gmsh 生成的网格失败。",
                details=str(exc),
            ) from exc

        nonempty = [i for i, block in enumerate(mesh.cells) if len(block.data)]
        volumes = [i for i in nonempty if mesh.cells[i].type in _VOLUME_CELL_TYPES]
        surfaces = [i for i in nonempty if mesh.cells[i].type in _SURFACE_CELL_TYPES]
        if (has_volumes and not volumes) or (sheets and not surfaces):
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "网格未包含预期的实体或独立曲面。")
        selected = volumes + (surfaces if sheets else [])
        if len(mesh.points) == 0 or not selected:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "Gmsh 生成的网格不包含有效节点或单元。",
            )

        # Select fields by the same block indices to retain each body's entity ID.
        clean_mesh = meshio.Mesh(
            points=mesh.points,
            cells=[mesh.cells[i] for i in selected],
            cell_data={
                name: [blocks[i] for i in selected] for name, blocks in mesh.cell_data.items()
            },
        )
        ctx.report(1.0, "仿真网格划分完成")
        return Artifact.memory(self.target, clean_mesh, source_format=self.source)


@register
class GmshVolumeMeshConverter(_GmshVolumeMeshBase):
    id: ClassVar[str] = "cad.gmsh_volume_mesh"
    source: ClassVar[str] = "step"


@register
class GmshIgesVolumeMeshConverter(_GmshVolumeMeshBase):
    id: ClassVar[str] = "cad.gmsh_iges_volume_mesh"
    source: ClassVar[str] = "iges"


@register
class GmshBrepVolumeMeshConverter(_GmshVolumeMeshBase):
    id: ClassVar[str] = "cad.gmsh_brep_volume_mesh"
    source: ClassVar[str] = "brep"
