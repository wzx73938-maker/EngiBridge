"""Mesh a single closed triangle shell without changing the boundary triangulation."""

from __future__ import annotations

import importlib
from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cad.gmsh_occ_conv import gmsh_occ_session
from engibridge.converters.cae.common import import_meshio, import_numpy
from engibridge.converters.cae.extra_cae_formats import Su2WriteConverter
from engibridge.converters.mesh.common import as_single_trimesh, validate_geometry
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


@register
class SurfaceSu2Converter(BaseConverter):
    id: ClassVar[str] = "cae.surface_su2"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "su2"
    requires: ClassVar[tuple[str, ...]] = ("py:gmsh", "py:meshio", "py:trimesh")
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = (
        "仅支持单个封闭实体，内部生成四面体，外表面归为边界 1，需自行设置求解条件。"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        np = import_numpy()
        meshio = import_meshio()
        ctx.check_cancelled()
        shell = as_single_trimesh(src.payload).copy()
        validate_geometry(shell)
        # OBJ/GLB attributes may split an otherwise shared geometric vertex.
        shell.merge_vertices(merge_tex=True, merge_norm=True)
        shell.remove_unreferenced_vertices()
        # Face connectivity can use NetworkX in the slim build without SciPy csgraph.
        graph = importlib.import_module("trimesh.graph")
        if (
            not shell.is_watertight
            or not shell.is_winding_consistent
            or len(
                graph.connected_components(shell.face_adjacency, nodes=np.arange(len(shell.faces)))
            )
            != 1
        ):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "SU2 体网格需单个封闭、法向一致的实体。开放曲面请改用 VTU。",
            )
        if shell.volume < 0:
            shell.invert()
        if not shell.is_volume:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "三维模型无法确定有效封闭体积。")
        ctx.report(0.2, "保持外表面，生成 SU2 内部四面体")
        try:
            with gmsh_occ_session() as gmsh:
                model = gmsh.model
                tag = model.addDiscreteEntity(2)
                model.mesh.addNodes(
                    2, tag, np.arange(1, len(shell.vertices) + 1), shell.vertices.ravel()
                )
                model.mesh.addElementsByType(tag, 2, [], (shell.faces + 1).ravel())
                model.geo.addVolume([model.geo.addSurfaceLoop([tag])])
                model.geo.synchronize()
                gmsh.option.setNumber("Mesh.MeshOnlyEmpty", 1)
                model.mesh.generate(3)
                ctx.check_cancelled()
                ids, xyz, _ = model.mesh.getNodes()
                order = np.argsort(ids)
                if not np.array_equal(ids[order], np.arange(1, len(ids) + 1)):
                    raise ValueError("Unexpected node numbering")
                points = xyz.reshape(-1, 3)[order]
                tetra = model.mesh.getElementsByType(4)[1].astype(np.int64).reshape(-1, 4) - 1
                surface = model.mesh.getElementsByType(2)[1].astype(np.int64).reshape(-1, 3) - 1
            if not len(tetra) or len(surface) != len(shell.faces):
                raise ValueError("Invalid domain or changed boundary count")
            total = 0.0
            for i in range(0, len(tetra), 65536):
                ctx.check_cancelled()
                vertices = points[tetra[i : i + 65536]]
                volumes = np.linalg.det(vertices[:, 1:] - vertices[:, :1]) / 6
                if not np.all(volumes > 0):
                    raise ValueError("Degenerate or inverted tetrahedron")
                total += float(volumes.sum())
            if not np.isclose(total, shell.volume, rtol=1e-6, atol=0):
                raise ValueError("Tetrahedra volume differs from boundary volume")
            mesh = meshio.Mesh(points, [("tetra", tetra), ("triangle", surface)])
        except EngiBridgeError:
            raise
        except (Exception, SystemExit) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "SU2 体网格生成或体积校核失败，请检查自交、重叠和退化面。",
                details=str(exc),
            ) from exc
        return Su2WriteConverter().convert(Artifact.memory("@mesh", mesh), ctx)
