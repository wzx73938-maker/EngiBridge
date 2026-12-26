"""Thin mockable wrappers around Windows Registry and executable lookup."""

from __future__ import annotations

import glob
import os
import shutil
import sys
from pathlib import Path


def is_windows() -> bool:
    return sys.platform == "win32"


def read_reg_value(root_name: str, subkey: str, value_name: str = "") -> str | None:
    """Read a string value from Windows Registry; returns None on non-Windows or missing key."""
    if not is_windows():
        return None
    import winreg

    roots = {
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKCU": winreg.HKEY_CURRENT_USER,
    }
    hive = roots.get(root_name)
    if hive is None:
        return None
    try:
        with winreg.OpenKey(hive, subkey) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return str(val) if val is not None else None
    except OSError:
        return None


def list_reg_subkeys(root_name: str, subkey: str) -> list[str]:
    if not is_windows():
        return []
    import winreg

    roots = {
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKCU": winreg.HKEY_CURRENT_USER,
    }
    hive = roots.get(root_name)
    if hive is None:
        return []
    out: list[str] = []
    try:
        with winreg.OpenKey(hive, subkey) as key:
            idx = 0
            while True:
                try:
                    out.append(winreg.EnumKey(key, idx))
                    idx += 1
                except OSError:
                    break
    except OSError:
        return []
    return out


def which(executable: str) -> str | None:
    return shutil.which(executable)


def find_first_glob(patterns: tuple[str, ...]) -> Path | None:
    for pattern in patterns:
        expanded = os.path.expandvars(pattern)
        matches = sorted(glob.glob(expanded), reverse=True)
        for item in matches:
            p = Path(item)
            if p.is_file():
                return p
    return None


def iter_windows_drives() -> tuple[str, ...]:
    """Return existing fixed/data drive roots on Windows (C: first, then D..Z)."""
    if not is_windows():
        return ()
    drives: list[str] = []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if os.path.isdir(root):
            drives.append(f"{letter}:")
    return tuple(drives)


def find_uninstall_entries(name_substring: str) -> list[dict[str, str]]:
    """Scan Windows Uninstall registry keys for entries matching ``name_substring``."""
    if not is_windows():
        return []
    import winreg

    needle = name_substring.lower()
    results: list[dict[str, str]] = []
    locations = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, subkey in locations:
        try:
            with winreg.OpenKey(hive, subkey) as root_key:
                idx = 0
                while True:
                    try:
                        child_name = winreg.EnumKey(root_key, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(root_key, child_name) as item:
                            display_name, _ = winreg.QueryValueEx(item, "DisplayName")
                            name_str = str(display_name)
                            if needle not in name_str.lower():
                                continue
                            entry: dict[str, str] = {"DisplayName": name_str}
                            for field in (
                                "DisplayVersion",
                                "InstallLocation",
                                "DisplayIcon",
                                "UninstallString",
                            ):
                                try:
                                    val, _ = winreg.QueryValueEx(item, field)
                                    if val:
                                        entry[field] = str(val)
                                except OSError:
                                    pass
                            results.append(entry)
                    except OSError:
                        continue
        except OSError:
            continue
    return results
