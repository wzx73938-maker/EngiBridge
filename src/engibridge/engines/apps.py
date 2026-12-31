"""Read-only probes for locally installed external CAD apps and CLI converters."""

from __future__ import annotations

import re
from pathlib import Path
from typing import ClassVar

from engibridge.engines import winreg_utils
from engibridge.engines.base import (
    EngineKind,
    EngineProbe,
    EngineStatus,
    InstallHint,
    _external_apps_disabled,
)

_SW_YEAR_RE = re.compile(r"^SOLIDWORKS\s+(\d{4})\b", re.IGNORECASE)


def _strip_quoted_exe(raw: str) -> Path | None:
    text = raw.strip()
    if not text:
        return None
    if text.startswith('"'):
        end = text.find('"', 1)
        if end > 1:
            text = text[1:end]
    else:
        # Strip trailing ",0" icon index if present
        if "," in text:
            text = text.split(",", 1)[0].strip()
    p = Path(text)
    return p if p.exists() else None


class SolidWorksProbe(EngineProbe):
    id: ClassVar[str] = "app:solidworks"
    name: ClassVar[str] = "SOLIDWORKS"
    kind: ClassVar[EngineKind] = EngineKind.DESKTOP_APP

    def probe(self) -> EngineStatus:
        hint = InstallHint(
            title="未检测到本机 SOLIDWORKS",
            url="https://www.solidworks.com/",
            free_alternative=(
                "闭源加密原生格式受商业内核限制，纯离线开源引擎无法直接解密；"
                "请导出为通用 .STEP/.IGES/.DXF 后拖入，即可实现免装软件的高精度转换"
            ),
        )
        if _external_apps_disabled() or not winreg_utils.is_windows():
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=False,
                detail=(
                    "纯离线无商业软件模式（未启用本机 SOLIDWORKS）"
                    if _external_apps_disabled()
                    else "仅 Windows 支持 SOLIDWORKS COM 桥接"
                ),
                install_hint=hint,
            )

        clsid = winreg_utils.read_reg_value("HKCR", r"SldWorks.Application\CLSID")
        cur_ver = winreg_utils.read_reg_value("HKCR", r"SldWorks.Application\CurVer")
        if not clsid and cur_ver:
            clsid = winreg_utils.read_reg_value("HKCR", rf"{cur_ver}\CLSID")
        year_keys: list[tuple[int, str, str]] = []
        for hive, base in (
            ("HKLM", r"SOFTWARE\SolidWorks"),
            ("HKCU", r"SOFTWARE\SolidWorks"),
            ("HKLM", r"SOFTWARE\WOW6432Node\SolidWorks"),
        ):
            for key_name in winreg_utils.list_reg_subkeys(hive, base):
                m = _SW_YEAR_RE.match(key_name)
                if m:
                    year_keys.append((int(m.group(1)), key_name, hive))
        year_keys.sort(key=lambda item: item[0], reverse=True)

        location = ""
        latest_ver = ""
        if year_keys:
            _, latest_ver, hive = year_keys[0]
            folder = (
                winreg_utils.read_reg_value(
                    hive, rf"SOFTWARE\SolidWorks\{latest_ver}\Setup", "SolidWorks Folder"
                )
                or ""
            )
            if folder:
                exe = Path(folder) / "SLDWORKS.exe"
                location = str(exe if exe.is_file() else Path(folder))

        if not location:
            for entry in winreg_utils.find_uninstall_entries("SOLIDWORKS"):
                inst = entry.get("InstallLocation", "").strip()
                if inst:
                    for cand in (
                        Path(inst) / "SLDWORKS.exe",
                        Path(inst) / "SOLIDWORKS" / "SLDWORKS.exe",
                    ):
                        if cand.is_file():
                            location = str(cand)
                            if not latest_ver:
                                latest_ver = entry.get("DisplayName", "")
                            break
                if location:
                    break

        searched_patterns = tuple(
            rf"{drv}\Program Files\SOLIDWORKS Corp\SOLIDWORKS*\SLDWORKS.exe"
            for drv in winreg_utils.iter_windows_drives()
        )
        if not location and searched_patterns:
            disk_exe = winreg_utils.find_first_glob(searched_patterns)
            if disk_exe is not None:
                location = str(disk_exe)

        if clsid or cur_ver or year_keys or location:
            ver_label = latest_ver or cur_ver or "SOLIDWORKS"
            detail = (
                "已检测到本机 SOLIDWORKS COM 组件"
                "（支持 SLDPRT/SLDASM/SLDDRW 直出 STL/STEP/IGES/DXF/PDF）"
                if clsid
                else "发现 SOLIDWORKS 安装记录，但未检测到有效的 COM 注册，无法调用原生转换。"
            )
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=bool(clsid),
                install_hint=None if clsid else hint,
                version=ver_label,
                location=location,
                detail=detail,
            )

        probed_summary = (
            "HKCR\\SldWorks.Application、HKLM/HKCU\\SOFTWARE\\SolidWorks 及 "
            + " / ".join(f"{d}\\Program Files\\SOLIDWORKS Corp" for d in ("C:", "D:", "E:"))
        )
        return EngineStatus(
            id=self.id,
            name=self.name,
            kind=self.kind,
            available=False,
            detail=f"本机未检测到 SOLIDWORKS（已探测：{probed_summary}）",
            install_hint=hint,
        )


class CatiaProbe(EngineProbe):
    id: ClassVar[str] = "app:catia"
    name: ClassVar[str] = "CATIA V5"
    kind: ClassVar[EngineKind] = EngineKind.DESKTOP_APP

    def probe(self) -> EngineStatus:
        hint = InstallHint(
            title="未检测到本机 CATIA V5",
            url="https://www.3ds.com/products/catia",
            free_alternative=(
                "闭源加密原生格式受商业内核限制，纯离线开源引擎无法直接解密；"
                "请导出为通用 .STEP/.IGES 后拖入，即可实现免装软件的高精度转换"
            ),
        )
        if _external_apps_disabled() or not winreg_utils.is_windows():
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=False,
                detail=(
                    "纯离线无商业软件模式（未启用本机 CATIA V5）"
                    if _external_apps_disabled()
                    else "仅 Windows 支持 CATIA COM 桥接"
                ),
                install_hint=hint,
            )
        clsid = winreg_utils.read_reg_value("HKCR", r"CATIA.Application\CLSID")
        if clsid:
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=True,
                version="V5",
                location=clsid,
                detail="已通过 Windows 注册表检测到 CATIA.Application COM 组件",
            )
        return EngineStatus(
            id=self.id,
            name=self.name,
            kind=self.kind,
            available=False,
            detail="本机未检测到 CATIA V5（已探测：HKCR\\CATIA.Application\\CLSID）",
            install_hint=hint,
        )


class FreeCadProbe(EngineProbe):
    id: ClassVar[str] = "app:freecad"
    name: ClassVar[str] = "FreeCAD Headless"
    kind: ClassVar[EngineKind] = EngineKind.DESKTOP_APP

    def probe(self) -> EngineStatus:
        hint = InstallHint(
            title="安装免费开源 FreeCAD",
            url="https://www.freecad.org/downloads.php",
            free_alternative=(
                "已内置开源 OpenCASCADE 内核，无需安装 FreeCAD 即可离线转换 "
                "STEP/IGES/BREP 与含 B-Rep 实体的 FCStd 文件"
            ),
        )
        if _external_apps_disabled():
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=False,
                detail="纯离线无外部软件模式（已由内置 OpenCASCADE 替代处理 STEP/IGES/BREP/FCStd）",
                install_hint=hint,
            )
        exe = winreg_utils.which("FreeCADCmd.exe") or winreg_utils.which("freecadcmd")
        if exe:
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=True,
                location=exe,
                detail="已从 PATH 检测到 FreeCADCmd 命令行引擎",
            )

        # Check Windows Uninstall registry (covers custom drives such as D:\ or E:\)
        for entry in winreg_utils.find_uninstall_entries("FreeCAD"):
            ver = entry.get("DisplayVersion", "")
            roots: list[Path] = []
            inst = entry.get("InstallLocation", "").strip()
            if inst:
                roots.append(Path(inst))
            for field in ("DisplayIcon", "UninstallString"):
                p = _strip_quoted_exe(entry.get(field, ""))
                if p is not None:
                    roots.append(p.parent)
                    roots.append(p.parent.parent)
            for root in roots:
                for cand in (
                    root / "bin" / "freecadcmd.exe",
                    root / "bin" / "FreeCADCmd.exe",
                    root / "freecadcmd.exe",
                    root / "FreeCADCmd.exe",
                ):
                    if cand.is_file():
                        return EngineStatus(
                            id=self.id,
                            name=self.name,
                            kind=self.kind,
                            available=True,
                            version=ver,
                            location=str(cand),
                            detail="已通过安装目录检测到 FreeCADCmd 命令行引擎",
                        )

        patterns: list[str] = [
            r"%LOCALAPPDATA%\Programs\FreeCAD*\bin\FreeCADCmd.exe",
            r"%LOCALAPPDATA%\Programs\FreeCAD*\bin\freecadcmd.exe",
        ]
        for drv in winreg_utils.iter_windows_drives() or ("C:",):
            patterns.append(rf"{drv}\Program Files\FreeCAD*\bin\FreeCADCmd.exe")
            patterns.append(rf"{drv}\Program Files\FreeCAD*\bin\freecadcmd.exe")
        found = winreg_utils.find_first_glob(tuple(patterns))
        if found is not None:
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=True,
                location=str(found),
                detail="已在程序目录检测到 FreeCADCmd",
            )
        return EngineStatus(
            id=self.id,
            name=self.name,
            kind=self.kind,
            available=False,
            detail="本机未检测到 FreeCADCmd.exe（已探测 PATH、卸载注册表及各盘符 Program Files）",
            install_hint=hint,
        )


class OdaProbe(EngineProbe):
    id: ClassVar[str] = "cli:oda"
    name: ClassVar[str] = "ODA File Converter"
    kind: ClassVar[EngineKind] = EngineKind.CLI_TOOL

    def probe(self) -> EngineStatus:
        hint = InstallHint(
            title="安装 ODA File Converter（免费）",
            url="https://www.opendesign.com/guestfiles/oda_file_converter",
            free_alternative=(
                "闭源 DWG 格式受商业规范限制；请导出为通用 .DXF 后拖入，"
                "即可实现免装软件的高精度转换"
            ),
        )
        if _external_apps_disabled():
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=False,
                detail="纯离线无外部软件模式（未启用 ODA File Converter）",
                install_hint=hint,
            )
        exe = winreg_utils.which("ODAFileConverter.exe") or winreg_utils.which("ODAFileConverter")
        if exe:
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=True,
                location=exe,
                detail="已从 PATH 检测到 ODAFileConverter",
            )
        patterns: list[str] = []
        for drv in winreg_utils.iter_windows_drives() or ("C:",):
            patterns.append(rf"{drv}\Program Files\ODA\ODAFileConverter*\ODAFileConverter.exe")
            patterns.append(
                rf"{drv}\Program Files (x86)\ODA\ODAFileConverter*\ODAFileConverter.exe"
            )
        found = winreg_utils.find_first_glob(tuple(patterns))
        if found is not None:
            return EngineStatus(
                id=self.id,
                name=self.name,
                kind=self.kind,
                available=True,
                location=str(found),
                detail="已在 ODA 安装目录检测到 ODAFileConverter.exe",
            )
        return EngineStatus(
            id=self.id,
            name=self.name,
            kind=self.kind,
            available=False,
            detail="本机未检测到 ODAFileConverter.exe（已探测 PATH 及各盘符 Program Files\\ODA）",
            install_hint=hint,
        )


class WordProbe(EngineProbe):
    id: ClassVar[str] = "app:word"
    name: ClassVar[str] = "Microsoft Word"
    kind: ClassVar[EngineKind] = EngineKind.DESKTOP_APP

    def probe(self) -> EngineStatus:
        available = (
            not _external_apps_disabled()
            and winreg_utils.is_windows()
            and bool(winreg_utils.read_reg_value("HKCR", r"Word.Application\CLSID"))
        )
        return EngineStatus(
            self.id,
            self.name,
            self.kind,
            available,
            detail="Word 原生排版导出 PDF" if available else "未启用 Word，使用内置文档排版",
        )


APP_PROBES: tuple[EngineProbe, ...] = (
    WordProbe(),
    SolidWorksProbe(),
    CatiaProbe(),
    FreeCadProbe(),
    OdaProbe(),
)
