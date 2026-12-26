#!/usr/bin/env python
"""Build single slim Windows onedir EngiBridge.exe and run a 5-domain frozen-exe smoke test."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "engibridge.spec"
DIST_DIR = ROOT / "dist" / "EngiBridge"
DIST_EXE = DIST_DIR / "EngiBridge.exe"
STAGE_ROOT = ROOT / "build" / "dist_stage"
STAGE_DIR = STAGE_ROOT / "EngiBridge"
STAGE_EXE = STAGE_DIR / "EngiBridge.exe"
NPM = "npm.cmd" if os.name == "nt" else "npm"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _api_request(
    url: str,
    token: str,
    payload: dict[str, object] | None = None,
) -> dict[str, object]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method="POST" if payload is not None else "GET",
        headers={
            "X-EngiBridge-Token": token,
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]


def _run_job(base: str, token: str, src: Path, target_fmt: str) -> Path:
    job = _api_request(
        f"{base}/api/jobs",
        token,
        {"source_path": str(src), "target_format": target_fmt},
    )
    job_id = str(job["id"])
    deadline = time.monotonic() + 30.0
    final_job: dict[str, object] = job
    while time.monotonic() < deadline:
        final_job = _api_request(f"{base}/api/jobs/{job_id}", token)
        if final_job.get("state") in {"succeeded", "failed", "cancelled"}:
            break
        time.sleep(0.15)
    if final_job.get("state") != "succeeded":
        raise SystemExit(f"Frozen conversion {src.name} -> {target_fmt} failed: {final_job}")
    primary = Path(str(final_job["primary_output"]))
    if not primary.is_file() or primary.stat().st_size == 0:
        raise SystemExit(f"Frozen output missing/empty: {primary}")
    return primary


def build_frontend() -> None:
    print("[1/3] Building frontend/dist ...")
    proc = subprocess.run([NPM, "--prefix", str(ROOT / "frontend"), "run", "build"], check=False)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


def build_pyinstaller() -> Path:
    print("[2/3] Running PyInstaller slim onedir build ...")
    if STAGE_ROOT.is_dir():
        shutil.rmtree(STAGE_ROOT, ignore_errors=True)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(STAGE_ROOT),
            str(SPEC),
        ],
        cwd=ROOT,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    if not STAGE_EXE.is_file():
        raise SystemExit(f"Expected executable not found: {STAGE_EXE}")
    return STAGE_EXE


def smoke_test_frozen_exe(exe_path: Path) -> None:
    import ezdxf  # type: ignore[import-untyped]
    import gmsh  # type: ignore[import-untyped]
    import meshio  # type: ignore[import-untyped]
    import numpy as np
    import scipy.io  # type: ignore[import-untyped]
    import scipy.sparse  # type: ignore[import-untyped]
    import trimesh  # type: ignore[import-untyped]

    print(f"[3/3] Smoke testing frozen executable across all 5 ecosystems: {exe_path}")
    port = _free_port()
    token = secrets.token_urlsafe(24)
    base = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="eb_exe_smoke_") as tmp_str:
        tmp = Path(tmp_str)
        out_dir = tmp / "out"
        out_dir.mkdir()

        # Prepare dynamic test samples for all domains (deleted automatically with tmpdir)
        sample_csv = tmp / "中文传感_gbk.csv"
        sample_csv.write_bytes("测点,数值\r\n温度,25.5\r\n压力,101.25\r\n".encode("gb18030"))

        sample_mat = tmp / "smoke_mat.mat"
        z_ref = np.array([[1.5 - 2.0j, 3.0 + 4.0j]], dtype=np.complex128)
        t3_ref = np.arange(12, dtype=np.float64).reshape((2, 2, 3))
        sp_ref = scipy.sparse.csc_matrix(np.eye(3, dtype=np.float64))
        scipy.io.savemat(str(sample_mat), {"z": z_ref, "t3": t3_ref, "sp": sp_ref})

        sample_stl = tmp / "smoke_cube.stl"
        trimesh.creation.box(extents=(2.0, 3.0, 4.0)).export(str(sample_stl))

        sample_msh = tmp / "smoke_tet.msh"
        pts = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
        meshio.Mesh(pts, [("tetra", np.array([[0, 1, 2, 3]]))]).write(
            str(sample_msh), file_format="gmsh"
        )

        sample_dxf = tmp / "smoke_plan.dxf"
        doc = ezdxf.new("R2010")
        doc.modelspace().add_line((0, 0), (50, 0))
        doc.modelspace().add_circle((25, 10), radius=5)
        doc.modelspace().add_text("主视图 轴套", dxfattribs={"height": 4, "insert": (5, 15)})
        doc.saveas(str(sample_dxf))

        sample_step = tmp / "精密法兰_烟测.step"
        gmsh.initialize(interruptible=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.model.add("smoke_flange")
            c_out = gmsh.model.occ.addCylinder(0.0, 0.0, 0.0, 0.0, 0.0, 20.0, 50.0)
            c_in = gmsh.model.occ.addCylinder(0.0, 0.0, 0.0, 0.0, 0.0, 20.0, 20.0)
            gmsh.model.occ.cut([(3, c_out)], [(3, c_in)])
            gmsh.model.occ.synchronize()
            gmsh.write(str(sample_step))
        finally:
            gmsh.finalize()

        env = dict(os.environ)
        env.update(
            ENGIBRIDGE_TOKEN=token,
            ENGIBRIDGE_OUTPUT_DIR=str(out_dir),
            WIN_PD_OVERRIDE_LOCAL_APPDATA=str(tmp / "profile"),
            WIN_PD_OVERRIDE_APPDATA=str(tmp / "profile"),
            TMP=str(tmp),
            TEMP=str(tmp),
            TMPDIR=str(tmp),
            ENGIBRIDGE_DEV="0",
            ENGIBRIDGE_MOCK="0",
            ENGIBRIDGE_DISABLE_EXTERNAL_APPS="1",
        )

        proc = subprocess.Popen(
            [str(exe_path), "--browser", "--port", str(port)],
            env=env,
            cwd=exe_path.parent,
        )
        try:
            deadline = time.monotonic() + 25.0
            health: dict[str, object] | None = None
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise SystemExit(f"Frozen exe exited prematurely with code {proc.returncode}")
                try:
                    health = _api_request(f"{base}/api/health", token)
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(0.25)
            if not health or health.get("status") != "ok":
                raise SystemExit(f"Health check failed: {health}")
            print(f"  - /api/health OK: {health}")

            with urllib.request.urlopen(f"{base}/", timeout=10) as html_resp:
                if "EngiBridge" not in html_resp.read().decode("utf-8"):
                    raise SystemExit("Frozen exe did not serve frontend/dist/index.html")
            print("  - / (frontend/dist) OK")

            for src_file, target_fmt in (
                (sample_step, "stl"),
                (sample_step, "iges"),
                (sample_csv, "json"),
                (sample_csv, "xlsx"),
                (sample_mat, "xlsx"),
                (sample_mat, "mat73"),
                (sample_stl, "glb"),
                (sample_msh, "vtk"),
                (sample_msh, "vtu"),
                (sample_dxf, "svg"),
                (sample_dxf, "pdf"),
            ):
                out_file = _run_job(base, token, src_file, target_fmt)
                print(
                    f"  - Frozen {src_file.suffix.upper()[1:]} -> {target_fmt.upper()} OK "
                    f"({out_file.stat().st_size} bytes)"
                )
                if src_file == sample_step and target_fmt == "stl":
                    mesh_out = trimesh.load(str(out_file), force="mesh")
                    if len(mesh_out.faces) <= 100:
                        raise SystemExit(f"Frozen STEP -> STL too coarse: {len(mesh_out.faces)}")
                    print(
                        f"  - Frozen STEP -> STL OCC precision OK "
                        f"(faces={len(mesh_out.faces)}, watertight={mesh_out.is_watertight})"
                    )
                if src_file == sample_csv and target_fmt == "json":
                    if "温度" not in out_file.read_text(encoding="utf-8"):
                        raise SystemExit("Frozen GBK CSV -> JSON lost Chinese text!")
                    print("  - Frozen GBK CSV -> JSON Chinese text check OK")
                if target_fmt == "mat73":
                    import h5py  # type: ignore[import-untyped]

                    with h5py.File(out_file, "r") as hf:
                        z_ds = hf["z"][()]
                        z_back = (z_ds["real"] + 1j * z_ds["imag"]).T
                        t3_back = np.asarray(hf["t3"][()]).T
                        sp_back = np.asarray(hf["sp"][()]).T
                        if (
                            not np.array_equal(z_back, z_ref)
                            or not np.array_equal(t3_back, t3_ref)
                            or not np.array_equal(sp_back, sp_ref.toarray())
                        ):
                            raise SystemExit("Frozen MAT -> MAT73 numerical fidelity mismatch!")
                    print(
                        "  - Frozen MAT -> MAT73 zero-loss value check OK "
                        "(complex128 + 3D tensor + sparse)"
                    )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)


def promote_staged_dist() -> None:
    if not STAGE_EXE.is_file():
        raise SystemExit("Missing staged executable")
    DIST_DIR.parent.mkdir(parents=True, exist_ok=True)
    backup = DIST_DIR.with_name(f"EngiBridge-backup-{time.time_ns()}")
    if DIST_DIR.exists():
        DIST_DIR.rename(backup)
    try:
        STAGE_DIR.rename(DIST_DIR)
    except OSError:
        if backup.exists() and not DIST_DIR.exists():
            backup.rename(DIST_DIR)
        raise
    if backup.exists():
        print(f"Previous build retained at {backup}")
    print(f"BUILD & 5-DOMAIN FROZEN SMOKE TEST PASSED -> {DIST_EXE}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build slim EngiBridge Windows onedir package")
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Reuse existing frontend/dist without running npm build",
    )
    args = parser.parse_args()
    if not args.skip_frontend or not (ROOT / "frontend" / "dist" / "index.html").is_file():
        build_frontend()
    staged_exe = build_pyinstaller()
    smoke_test_frozen_exe(staged_exe)
    promote_staged_dist()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
