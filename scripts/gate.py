#!/usr/bin/env python
"""EngiBridge quality gate (PROTECTED FILE - do not edit without user approval).

Usage:
    python scripts/gate.py            # full gate: python + frontend
    python scripts/gate.py --py       # python only
    python scripts/gate.py --fe       # frontend only
    python scripts/gate.py --e2e      # full gate + backend e2e + playwright
    python scripts/gate.py --status   # show last result and whether code changed since
    python scripts/gate.py --quick FILE [FILE ...]   # fast per-file lint (used by hooks)

Only the standard library is used so the gate works before any env exists.
The result is recorded in .agents/state/gate.json together with a fingerprint of
all source files; any later source change makes the recorded result "stale".
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
STATE_DIR = ROOT / ".agents" / "state"
GATE_STATE = STATE_DIR / "gate.json"
IS_WIN = os.name == "nt"
NPM = "npm.cmd" if IS_WIN else "npm"
NPX = "npx.cmd" if IS_WIN else "npx"
STAGE_TIMEOUT_S = 900
TAIL_CHARS = 4000

FINGERPRINT_DIRS = ("src", "tests", "scripts", "frontend/src", "frontend/e2e")
FINGERPRINT_FILES = (
    "pyproject.toml",
    "uv.lock",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/index.html",
    "frontend/tsconfig.json",
    "frontend/tsconfig.app.json",
    "frontend/tsconfig.node.json",
    "frontend/vite.config.ts",
    "frontend/vitest.config.ts",
    "frontend/eslint.config.js",
    "frontend/playwright.config.ts",
)
SKIP_DIRS = {
    "node_modules",
    "__pycache__",
    ".venv",
    "dist",
    "build",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "test-results",
    "playwright-report",
}
REQUIRED_FE_SCRIPTS = ("typecheck", "lint", "test")


# --------------------------------------------------------------------------- state


def compute_fingerprint() -> str:
    """Hash (relative path, size, mtime) of every tracked source file."""
    entries: list[str] = []
    for rel in FINGERPRINT_DIRS:
        base = ROOT / rel
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                p = Path(dirpath) / name
                try:
                    st = p.stat()
                except OSError:
                    continue
                entries.append(f"{p.relative_to(ROOT).as_posix()}|{st.st_size}|{st.st_mtime_ns}")
    for rel in FINGERPRINT_FILES:
        p = ROOT / rel
        if p.is_file():
            st = p.stat()
            entries.append(f"{rel}|{st.st_size}|{st.st_mtime_ns}")
    return hashlib.sha1("\n".join(entries).encode("utf-8")).hexdigest()


def load_state() -> dict:
    try:
        return json.loads(GATE_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = GATE_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(GATE_STATE)


def gate_is_green() -> tuple[bool, str]:
    """True only if the last FULL gate passed and no source changed since."""
    state = load_state()
    if not state:
        return False, "门禁从未运行过"
    if state.get("status") != "pass":
        return False, f"上次门禁失败（{state.get('summary', '')}）"
    if state.get("mode") not in ("full", "e2e"):
        return False, "上次只运行了部分门禁（--py/--fe），需运行全量 `python scripts/gate.py`"
    if state.get("fingerprint") != compute_fingerprint():
        return False, "门禁通过后代码又被修改（状态 stale）"
    return True, "门禁为绿"


def is_scaffolded() -> bool:
    return (ROOT / "pyproject.toml").is_file() or (FRONTEND / "package.json").is_file()


# --------------------------------------------------------------------------- runners


@dataclass
class Stage:
    name: str
    ok: bool
    seconds: float = 0.0
    skipped: str = ""
    tail: str = ""


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "CI": "1",
            "FORCE_COLOR": "0",
            "NO_COLOR": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )
    return env


def _run(name: str, cmd: list[str], cwd: Path, ok_codes: tuple[int, ...] = (0,)) -> Stage:
    start = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=STAGE_TIMEOUT_S,
            check=False,
        )
        out = proc.stdout.decode("utf-8", errors="replace")
        ok = proc.returncode in ok_codes
        if not ok:
            out += f"\n[exit code {proc.returncode}]"
    except FileNotFoundError as exc:
        out, ok = f"命令不存在：{cmd[0]} ({exc})", False
    except subprocess.TimeoutExpired:
        out, ok = f"超时（>{STAGE_TIMEOUT_S}s）", False
    return Stage(name=name, ok=ok, seconds=round(time.monotonic() - start, 1), tail=out[-TAIL_CHARS:])


def python_cmd() -> list[str] | None:
    venv_py = ROOT / ".venv" / ("Scripts/python.exe" if IS_WIN else "bin/python")
    if venv_py.is_file():
        return [str(venv_py)]
    if shutil.which("uv"):
        return ["uv", "run", "python"]
    return None


def python_stages(e2e: bool) -> list[Stage]:
    if not (ROOT / "pyproject.toml").is_file():
        return [Stage("python", ok=True, skipped="尚无 pyproject.toml（脚手架前）")]
    py = python_cmd()
    if py is None:
        return [Stage("python-env", ok=False, tail="未找到 .venv 且未安装 uv。请先运行：pip install uv; uv sync --all-extras")]
    stages = [
        _run("ruff check", [*py, "-m", "ruff", "check", "."], ROOT),
        _run("ruff format", [*py, "-m", "ruff", "format", "--check", "."], ROOT),
    ]
    if (ROOT / "src" / "engibridge").is_dir():
        stages.append(_run("mypy", [*py, "-m", "mypy"], ROOT))
    stages.append(
        _run("pytest", [*py, "-m", "pytest", "-q", "-m", "not engine and not slow and not e2e"], ROOT)
    )
    if e2e:
        # exit code 5 = no tests collected (acceptable before e2e tests exist)
        stages.append(_run("pytest e2e", [*py, "-m", "pytest", "-q", "-m", "e2e"], ROOT, ok_codes=(0, 5)))
    return stages


def frontend_stages(e2e: bool) -> list[Stage]:
    pkg = FRONTEND / "package.json"
    if not pkg.is_file():
        return [Stage("frontend", ok=True, skipped="尚无 frontend/package.json（脚手架前）")]
    if not (FRONTEND / "node_modules").is_dir():
        return [Stage("frontend-deps", ok=False, tail="缺少 node_modules。请运行：npm.cmd --prefix frontend install")]
    try:
        scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
    except ValueError as exc:
        return [Stage("package.json", ok=False, tail=f"package.json 解析失败：{exc}")]
    required = [*REQUIRED_FE_SCRIPTS, *(("e2e",) if e2e else ())]
    missing = [s for s in required if s not in scripts]
    if missing:
        return [Stage("frontend-scripts", ok=False, tail=f"package.json 缺少必备脚本：{', '.join(missing)}")]
    stages = [_run(f"npm run {s}", [NPM, "run", s], FRONTEND) for s in REQUIRED_FE_SCRIPTS]
    if e2e:
        stages.append(_run("npm run e2e", [NPM, "run", "e2e"], FRONTEND))
    return stages


# --------------------------------------------------------------------------- quick lint


def quick_lint(files: list[str]) -> tuple[bool, str]:
    """Fast per-file checks. Never raises. Returns (ok, report)."""
    reports: list[str] = []
    ok = True
    py_files = [f for f in files if f.endswith(".py")]
    fe_files = [f for f in files if f.endswith((".ts", ".tsx", ".js", ".jsx"))]
    if py_files:
        py = python_cmd()
        if py is not None and (ROOT / "pyproject.toml").is_file():
            st = _run("ruff", [*py, "-m", "ruff", "check", "--output-format", "concise", *py_files], ROOT)
        else:
            st = _run("py_compile", [sys.executable, "-m", "py_compile", *py_files], ROOT)
        if not st.ok:
            ok = False
            reports.append(f"[{st.name}]\n{st.tail[-2000:]}")
    if fe_files and (FRONTEND / "node_modules" / ".bin").is_dir():
        rel = [str(Path(f).resolve().relative_to(FRONTEND.resolve())) for f in fe_files if _inside(f, FRONTEND)]
        if rel:
            st = _run("eslint", [NPX, "--no-install", "eslint", "--max-warnings=0", *rel], FRONTEND)
            if not st.ok:
                ok = False
                reports.append(f"[eslint]\n{st.tail[-2000:]}")
    return ok, "\n".join(reports)


def _inside(path: str, base: Path) -> bool:
    try:
        Path(path).resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


# --------------------------------------------------------------------------- main


def run_gate(mode: str) -> int:
    fingerprint = compute_fingerprint()
    e2e = mode == "e2e"
    stages: list[Stage] = []
    if mode in ("full", "e2e", "py"):
        stages += python_stages(e2e)
    if mode in ("full", "e2e", "fe"):
        stages += frontend_stages(e2e)
    passed = all(s.ok for s in stages)
    summary = ", ".join(
        f"{s.name}:{'SKIP' if s.skipped else ('OK' if s.ok else 'FAIL')}" for s in stages
    )
    save_state(
        {
            "status": "pass" if passed else "fail",
            "mode": mode,
            "fingerprint": fingerprint,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "summary": summary,
            "stages": [asdict(s) for s in stages],
        }
    )
    print(f"== EngiBridge gate [{mode}] ==")
    for s in stages:
        flag = "SKIP" if s.skipped else ("PASS" if s.ok else "FAIL")
        extra = f" ({s.skipped})" if s.skipped else f" {s.seconds}s"
        print(f"  {flag:4}  {s.name}{extra}")
    for s in stages:
        if not s.ok:
            print(f"\n---- {s.name} output (tail) ----\n{s.tail}")
    print(f"\nRESULT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="EngiBridge quality gate")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--py", action="store_true")
    group.add_argument("--fe", action="store_true")
    group.add_argument("--e2e", action="store_true")
    group.add_argument("--status", action="store_true")
    group.add_argument("--quick", nargs="+", metavar="FILE")
    args = parser.parse_args(argv)

    if args.status:
        green, reason = gate_is_green()
        state = load_state()
        print(f"green={green} reason={reason}")
        if state:
            print(f"last: {state.get('timestamp')} mode={state.get('mode')} {state.get('summary')}")
        return 0 if green else 1
    if args.quick:
        ok, report = quick_lint(args.quick)
        print(report or "quick lint OK")
        return 0 if ok else 1
    mode = "py" if args.py else "fe" if args.fe else "e2e" if args.e2e else "full"
    return run_gate(mode)


if __name__ == "__main__":
    sys.exit(main())
