"""Non-importing Python library probes using importlib.util.find_spec."""

from __future__ import annotations

import importlib.metadata
import importlib.util
from typing import ClassVar

from engibridge.engines.base import EngineKind, EngineProbe, EngineStatus, InstallHint


class PythonLibProbe(EngineProbe):
    kind: ClassVar[EngineKind] = EngineKind.PYTHON_LIB

    def __init__(
        self,
        engine_id: str,
        display_name: str,
        module_name: str,
        dist_name: str,
        extra_group: str,
        detail: str,
    ) -> None:
        self.id = engine_id  # type: ignore[misc]
        self.name = display_name  # type: ignore[misc]
        self._module = module_name
        self._dist = dist_name
        self._extra = extra_group
        self._detail = detail

    def probe(self) -> EngineStatus:
        spec = importlib.util.find_spec(self._module)
        if spec is None:
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=EngineKind.PYTHON_LIB,
                available=False,
                detail=f"未安装依赖模块 {self._module}",
                install_hint=InstallHint(
                    title=f"安装 {self._dist}（运行 uv sync --extra {self._extra}）",
                    url="https://pypi.org/project/" + self._dist + "/",
                    free_alternative="或使用完整版 EngiBridge 安装包",
                ),
            )
        try:
            ver = importlib.metadata.version(self._dist)
        except importlib.metadata.PackageNotFoundError:
            ver = "installed"
        loc = str(spec.origin or "")
        return EngineStatus(
            id=self.id,
            name=self.name,
            kind=EngineKind.PYTHON_LIB,
            available=True,
            version=ver,
            location=loc,
            detail=self._detail,
        )


PYTHON_LIB_PROBES: tuple[EngineProbe, ...] = (
    PythonLibProbe("py:numpy", "NumPy", "numpy", "numpy", "data", "基础科学计算数组引擎"),
    PythonLibProbe("py:scipy", "SciPy", "scipy", "scipy", "data", "MATLAB v4~v7.2 读写引擎"),
    PythonLibProbe(
        "py:h5py", "h5py", "h5py", "h5py", "data", "HDF5 / MATLAB v7.3 / CGNS / MED 引擎"
    ),
    PythonLibProbe(
        "py:openpyxl", "openpyxl", "openpyxl", "openpyxl", "data", "Excel XLSX 工作簿读写引擎"
    ),
    PythonLibProbe(
        "py:pyarrow", "PyArrow", "pyarrow", "pyarrow", "data", "Parquet 列式数据引擎（可选）"
    ),
    PythonLibProbe(
        "py:trimesh", "Trimesh", "trimesh", "trimesh", "mesh", "三维表面网格读写与修复引擎"
    ),
    PythonLibProbe("py:lxml", "lxml", "lxml", "lxml", "mesh", "AMF / 3MF XML 网格解析引擎"),
    PythonLibProbe(
        "py:meshio", "meshio", "meshio", "meshio", "cae", "多求解器 CAE 仿真网格互转引擎"
    ),
    PythonLibProbe(
        "py:gmsh",
        "OpenCASCADE (Gmsh)",
        "gmsh",
        "gmsh",
        "cad",
        "内置开源 OpenCASCADE 实体 B-Rep 与三维有限元网格内核（免装商业 CAD 离线直转）",
    ),
    PythonLibProbe(
        "py:OCP",
        "OpenCASCADE (OCP)",
        "OCP",
        "cadquery-ocp",
        "cad",
        "可选备用 B-Rep 内核（已内置 Gmsh OpenCASCADE，无需额外安装即可离线转换 CAD）",
    ),
    PythonLibProbe(
        "py:ezdxf",
        "ezdxf",
        "ezdxf",
        "ezdxf",
        "drawing",
        "二维 DXF / SVG / 离线矢量 PDF 图纸引擎",
    ),
    PythonLibProbe(
        "py:fitz",
        "PyMuPDF",
        "pymupdf",
        "pymupdf",
        "drawing-pdf-in",
        "PDF 整页渲染、文档转换与图纸提取",
    ),
    PythonLibProbe(
        "py:matplotlib",
        "Matplotlib",
        "matplotlib",
        "matplotlib",
        "drawing",
        "工程图纸 PDF/PNG 渲染引擎",
    ),
)
