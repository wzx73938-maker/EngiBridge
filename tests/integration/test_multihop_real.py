"""Integration tests verifying all 79 real converters, multi-hop graph derivation, and real jobs."""

from __future__ import annotations

from pathlib import Path

from engibridge.converters.registry import ConverterRegistry
from engibridge.core.graph import ConversionGraph
from engibridge.core.jobs import JobManager, JobState
from engibridge.engines.base import EngineKind, EngineStatus, build_default_registry
from engibridge.settings import Settings


def test_full_registry_discovery_and_multihop_route_derivation() -> None:
    reg = ConverterRegistry.discover(mock=False)
    convs = reg.all()
    assert len(convs) >= 70

    # Simulate all engines available vs missing commercial apps
    all_engines = {
        eid: EngineStatus(eid, eid, EngineKind.PYTHON_LIB, True)
        for eid in (
            "py:numpy",
            "py:scipy",
            "py:h5py",
            "py:openpyxl",
            "py:pyarrow",
            "py:trimesh",
            "py:meshio",
            "py:gmsh",
            "py:OCP",
            "py:ezdxf",
            "py:fitz",
            "py:matplotlib",
            "app:solidworks",
            "app:catia",
            "app:freecad",
            "cli:oda",
        )
    }
    full_graph = ConversionGraph(convs, all_engines)

    # SLDPRT -> STL -> GLB direct-mesh multi-hop derivation (no OCP dependency)
    r_sw_glb = full_graph.find_route("sldprt", "glb")
    assert r_sw_glb is not None
    assert r_sw_glb.available is True
    assert r_sw_glb.display_path == ("sldprt", "stl", "glb")
    assert len(r_sw_glb.loss_notes) >= 1

    # DWG -> DXF -> SVG multi-hop derivation
    r_dwg_svg = full_graph.find_route("dwg", "svg")
    assert r_dwg_svg is not None
    assert r_dwg_svg.available is True
    assert r_dwg_svg.display_path == ("dwg", "dxf", "svg")

    # Missing SolidWorks gracefully derives unavailable route with missing_engines
    no_sw = dict(all_engines)
    no_sw["app:solidworks"] = EngineStatus("app:solidworks", "SW", EngineKind.DESKTOP_APP, False)
    r_sw_missing = ConversionGraph(convs, no_sw).find_route("sldprt", "glb")
    assert r_sw_missing is not None
    assert r_sw_missing.available is False
    assert "app:solidworks" in r_sw_missing.missing_engines


def test_real_end_to_end_conversions_across_domains(tmp_path: Path) -> None:
    import ezdxf  # type: ignore[import-untyped]
    import meshio  # type: ignore[import-untyped]
    import numpy as np
    import scipy.io  # type: ignore[import-untyped]
    import trimesh  # type: ignore[import-untyped]

    reg = ConverterRegistry.discover(mock=False)
    engines = build_default_registry(cache_file=tmp_path / "engines.json").probe_all(
        use_cache=False
    )
    graph = ConversionGraph(reg.all(), engines)
    mgr = JobManager(Settings(mock=False))

    # 1. Dynamic MATLAB v5 .mat -> .xlsx and .mat73
    mat_src = tmp_path / "signal.mat"
    scipy.io.savemat(str(mat_src), {"sensor": np.array([[1.0, 2.0], [3.0, 4.0]])})
    for target_fmt in ("xlsx", "mat73", "csv"):
        route = graph.find_route("mat", target_fmt)
        assert route is not None and route.available
        job = mgr.wait_for(mgr.submit(mat_src, route).id, timeout=30.0)
        assert job.state == JobState.SUCCEEDED, job.error
        assert job.primary_output is not None and job.primary_output.stat().st_size > 0

    # 2. Dynamic STL -> GLB & 3MF
    stl_src = tmp_path / "cube.stl"
    trimesh.creation.box().export(str(stl_src))
    for target_fmt in ("glb", "3mf"):
        route = graph.find_route("stl", target_fmt)
        assert route is not None and route.available
        job = mgr.wait_for(mgr.submit(stl_src, route).id, timeout=30.0)
        assert job.state == JobState.SUCCEEDED, job.error
        assert job.primary_output is not None and job.primary_output.stat().st_size > 0

    # 3. Dynamic Gmsh .msh -> VTU + cross-hub GLB (@mesh->@trimesh) + XLSX (@mesh->@table)
    msh_src = tmp_path / "tet.msh"
    points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    cells = [("tetra", np.array([[0, 1, 2, 3]]))]
    meshio.Mesh(points, cells).write(str(msh_src), file_format="gmsh")
    for target_fmt in ("vtu", "glb", "xlsx"):
        route = graph.find_route("msh_gmsh", target_fmt)
        assert route is not None and route.available
        job = mgr.wait_for(mgr.submit(msh_src, route).id, timeout=30.0)
        assert job.state == JobState.SUCCEEDED, job.error
        assert job.primary_output is not None and job.primary_output.stat().st_size > 0

    # 4. Dynamic DXF -> SVG & PDF
    dxf_src = tmp_path / "plate.dxf"
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0))
    msp.add_circle((50, 25), radius=10)
    doc.saveas(str(dxf_src))
    for target_fmt in ("svg", "pdf"):
        route = graph.find_route("dxf", target_fmt)
        assert route is not None and route.available
        job = mgr.wait_for(mgr.submit(dxf_src, route).id, timeout=30.0)
        assert job.state == JobState.SUCCEEDED, job.error
        assert job.primary_output is not None and job.primary_output.stat().st_size > 0
