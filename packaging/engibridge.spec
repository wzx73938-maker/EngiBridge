# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller single slim onedir spec for EngiBridge (Windows, console=False)."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
DIST_FRONTEND = ROOT / "frontend" / "dist"
EXE_ICON = ROOT / "packaging" / "engibridge.ico"
if not (DIST_FRONTEND / "index.html").is_file():
    raise SystemExit("Missing frontend/dist/index.html. Run `npm.cmd --prefix frontend run build` first.")

# Only collect the exact submodules needed by runtime converters (no dead scientific subpackages)
hiddenimports = sorted(
    set(
        collect_submodules("engibridge.converters")
        + collect_submodules("engibridge.engines")
        + collect_submodules("engibridge.core")
        + collect_submodules("engibridge.api")
        + collect_submodules("meshio", filter=lambda name: "._cli" not in name)
        + collect_submodules("trimesh", filter=lambda name: ".viewer" not in name)
        + collect_submodules(
            "ezdxf",
            filter=lambda name: not any(
                skip in name
                for skip in (
                    ".addons.browser",
                    ".addons.geo",
                    ".addons.openscad",
                    ".addons.hpgl2",
                    ".addons.pycsg",
                    ".addons.meshex",
                    ".addons.iterdxf",
                )
            ),
        )
        + collect_submodules("scipy.io")
        + collect_submodules("h5py")
        + ["shapely", "pymupdf", "pymupdf._mupdf", "pymupdf._extra", "PIL.ImageOps"]
        + collect_submodules("openpyxl")
        + collect_submodules("pystray")
        + collect_submodules("webview", filter=lambda name: ".platforms.android" not in name)
        + [
            "uvicorn.logging",
            "uvicorn.loops",
            "uvicorn.loops.auto",
            "uvicorn.protocols",
            "uvicorn.protocols.http",
            "uvicorn.protocols.http.auto",
            "uvicorn.protocols.websockets",
            "uvicorn.protocols.websockets.auto",
            "uvicorn.lifespan",
            "uvicorn.lifespan.on",
            "win32com",
            "win32com.client",
            "win32com.client.dynamic",
            "win32com.client.build",
            "win32com.client.gencache",
            "win32api",
            "pythoncom",
            "pywintypes",
            "gmsh",
        ]
    )
)

datas = [
    (str(DIST_FRONTEND), "frontend/dist"),
    *collect_data_files("webview"),
    *collect_data_files("clr_loader"),
    *collect_data_files("pythonnet"),
    *collect_data_files("ezdxf"),
]

# Locate Gmsh's OpenCASCADE shared library (gmsh-*.dll) while excluding link-time .lib (~36 MB)
_gmsh_binaries: list[tuple[str, str]] = []
try:
    import importlib.util

    _gmsh_spec = importlib.util.find_spec("gmsh")
    if _gmsh_spec and _gmsh_spec.origin:
        _sp_dir = Path(_gmsh_spec.origin).resolve().parent
        for _cand_dir in (_sp_dir, _sp_dir.parent, _sp_dir.parent / "Lib"):
            if _cand_dir.is_dir():
                for _dll in sorted(_cand_dir.glob("gmsh*.dll")):
                    _gmsh_binaries.append((str(_dll), "."))
                    break
            if _gmsh_binaries:
                break
except Exception:
    pass

binaries = [
    *collect_dynamic_libs("pymupdf"),
    *collect_dynamic_libs("h5py"),
    *_gmsh_binaries,
]

excludes = [
    # Use platform.py native Windows fallback if WMI is stalled during worker imports.
    "_wmi",
    # Dev & test tooling
    "pytest",
    "_pytest",
    "ruff",
    "mypy",
    "playwright",
    "tkinter",
    "_tkinter",
    "IPython",
    "jupyter",
    "notebook",
    "matplotlib.tests",
    "numpy.tests",
    "scipy.tests",
    # Unused CLI / reload / heavy optional modules
    "watchfiles",
    "lxml.html",
    "lxml.objectify",
    "lxml.isoschematron",
    # Unused Pillow codecs (~10 MB, especially _avif 7.5 MB)
    "PIL._avif",
    "PIL.AvifImagePlugin",
    "PIL._webp",
    "PIL.WebPImagePlugin",
    "PIL._imagingcms",
    "PIL._imagingmorph",
    "PIL._imagingtk",
    "PIL.ImageTk",
    # Unused SciPy subpackages (~50+ MB; only scipy.io.matlab + scipy.sparse are needed)
    "scipy.optimize",
    "scipy.stats",
    "scipy.signal",
    "scipy.spatial",
    "scipy.interpolate",
    "scipy.integrate",
    "scipy.ndimage",
    "scipy.fft",
    "scipy.fftpack",
    "scipy.special",
    "scipy.linalg",
    "scipy.cluster",
    "scipy.odr",
    "scipy.datasets",
    "scipy.differentiate",
    "scipy.misc",
    "scipy.sparse.linalg",
    "scipy.sparse.csgraph",
]

a = Analysis(
    [str(ROOT / "src" / "engibridge" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={"matplotlib": {"backends": ["Agg", "pdf"]}},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# Post-filter dead binaries & non-essential matplotlib sample data / extra fonts
_DROP_BIN_SUBSTRINGS = (
    "pil\\_avif",
    "pil/_avif",
    "pil\\_webp",
    "pil/_webp",
    "pil\\_imagingcms",
    "pil/_imagingcms",
    "pil\\_imagingmorph",
    "pil/_imagingmorph",
    "scipy\\optimize",
    "scipy/optimize",
    "scipy\\stats",
    "scipy/stats",
    "scipy\\signal",
    "scipy/signal",
    "scipy\\spatial",
    "scipy/spatial",
    "scipy\\interpolate",
    "scipy/interpolate",
    "scipy\\integrate",
    "scipy/integrate",
    "scipy\\ndimage",
    "scipy/ndimage",
    "scipy\\fft",
    "scipy/fft",
    "scipy\\special",
    "scipy/special",
    "scipy\\linalg",
    "scipy/linalg",
    "scipy\\sparse\\linalg",
    "scipy/sparse/linalg",
    "scipy\\sparse\\csgraph",
    "scipy/sparse/csgraph",
    "scipy.libs\\",
    "scipy.libs/",
)

_KEEP_MPL_FONTS = {
    "dejavusans.ttf",
    "dejavusans-bold.ttf",
    "dejavusansmono.ttf",
    "stixgeneral.ttf",
}


def _keep_binary(dest: str) -> bool:
    low = dest.lower()
    return not any(tok in low for tok in _DROP_BIN_SUBSTRINGS)


def _keep_data(dest: str) -> bool:
    low = dest.lower().replace("\\", "/")
    if "matplotlib/mpl-data/sample_data/" in low:
        return False
    if "matplotlib/mpl-data/fonts/" in low:
        fname = low.rsplit("/", 1)[-1]
        if fname.endswith((".afm", ".ttf")) and fname not in _KEEP_MPL_FONTS:
            return False
    return True


a.binaries = [item for item in a.binaries if _keep_binary(item[0])]
a.datas = [item for item in a.datas if _keep_data(item[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EngiBridge",
    icon=str(EXE_ICON) if EXE_ICON.is_file() else None,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="EngiBridge",
)
