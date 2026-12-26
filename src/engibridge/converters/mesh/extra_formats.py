"""Zero-bloat extra 3D mesh format converters (ISO/ASTM 52915 AMF via trimesh + lxml)."""

from __future__ import annotations

import importlib
import math
import zipfile
from pathlib import Path
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.mesh.common import as_single_trimesh
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG, Category, FormatSpec

_AMF_UNIT_TO_MM: dict[str, float] = {
    "millimeter": 1.0,
    "millimeters": 1.0,
    "mm": 1.0,
    "meter": 1000.0,
    "meters": 1000.0,
    "m": 1000.0,
    "inch": 25.4,
    "inches": 25.4,
    "in": 25.4,
    "foot": 304.8,
    "feet": 304.8,
    "ft": 304.8,
    "micron": 0.001,
    "microns": 0.001,
}


def _sniff_amf(head: bytes, path: Path) -> float:
    """Sniff ISO/ASTM 52915 AMF (plain XML or ZIP-compressed XML)."""
    if b"<amf" in head[:1024].lower():
        return 0.97
    if head.startswith(b"PK\x03\x04") and path.suffix.lower() == ".amf":
        return 0.95
    return 0.0


AMF_FORMAT_SPEC = FormatSpec(
    "amf",
    "AMF 增材制造",
    (".amf",),
    Category.MESH,
    ("3D 打印", "通用"),
    "ISO/ASTM 52915 增材制造三维网格与色彩格式",
    sniff=_sniff_amf,
)

EXTRA_MESH_FORMAT_SPECS: tuple[FormatSpec, ...] = (AMF_FORMAT_SPEC,)


def _localname(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1].lower()
    return tag.lower()


def _child_by_name(elem: Any, name: str) -> Any:
    for child in elem:
        if _localname(child.tag) == name:
            return child
    return None


def _children_by_name(elem: Any, name: str) -> list[Any]:
    return [child for child in elem if _localname(child.tag) == name]


def _float_child(elem: Any, name: str, default: float | None = None) -> float:
    child = _child_by_name(elem, name)
    if child is None or child.text is None:
        if default is not None:
            return default
        raise ValueError(f"Missing required numeric element <{name}>")
    val = float(child.text.strip())
    if not math.isfinite(val):
        raise ValueError(f"Non-finite numeric value in <{name}>")
    return val


def _parse_color_rgba(elem: Any) -> tuple[int, int, int, int] | None:
    color_el = _child_by_name(elem, "color")
    if color_el is None:
        return None
    r = max(0.0, min(1.0, _float_child(color_el, "r", 0.5)))
    g = max(0.0, min(1.0, _float_child(color_el, "g", 0.5)))
    b = max(0.0, min(1.0, _float_child(color_el, "b", 0.5)))
    a = max(0.0, min(1.0, _float_child(color_el, "a", 1.0)))
    return (
        int(round(r * 255.0)),
        int(round(g * 255.0)),
        int(round(b * 255.0)),
        int(round(a * 255.0)),
    )


def _read_amf_xml_bytes(src_path: Path) -> bytes:
    raw = src_path.read_bytes()
    if not raw:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "源 AMF 文件为空，无法解析三维网格。",
        )
    if raw.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(src_path, "r") as zf:
                names = [n for n in zf.namelist() if not n.endswith("/")]
                xml_candidates = [n for n in names if n.lower().endswith((".amf", ".xml"))] or names
                if not xml_candidates:
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        "压缩 AMF 文件中未包含任何 XML 几何条目。",
                    )
                return zf.read(xml_candidates[0])
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解压读取 ZIP 压缩的 AMF 文件。",
                details=str(exc),
            ) from exc
    return raw


def _amf_instance_matrix(inst_el: Any, unit_scale: float, np: Any) -> Any:
    dx = _float_child(inst_el, "deltax", 0.0) * unit_scale
    dy = _float_child(inst_el, "deltay", 0.0) * unit_scale
    dz = _float_child(inst_el, "deltaz", 0.0) * unit_scale
    rx = math.radians(_float_child(inst_el, "rx", 0.0))
    ry = math.radians(_float_child(inst_el, "ry", 0.0))
    rz = math.radians(_float_child(inst_el, "rz", 0.0))

    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    mx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]], dtype=np.float64)
    my = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], dtype=np.float64)
    mz = np.array([[cz, -sz, 0, 0], [sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float64)
    mat = mz @ my @ mx
    mat[0, 3] = dx
    mat[1, 3] = dy
    mat[2, 3] = dz
    return mat


def _assemble(
    objects: dict[str, Any],
    groups: list[Any],
    scale: float,
    np: Any,
    trimesh: Any,
    ctx: ConversionContext,
) -> Any:
    children: dict[str, list[tuple[str, Any]]] = {}
    referenced: set[str] = set()
    for group in groups:
        key = group.get("id")
        if not key or key in objects or key in children:
            raise ValueError("Invalid AMF constellation id")
        children[key] = []
        for inst in _children_by_name(group, "instance"):
            ref = inst.get("objectid", "")
            referenced.add(ref)
            children[key].append((ref, _amf_instance_matrix(inst, scale, np)))
        if not children[key]:
            raise ValueError("Empty AMF constellation")
    scene = trimesh.Scene()
    visited: set[str] = set()
    count = 0

    def visit(name: str, transform: Any, parents: tuple[str, ...]) -> None:
        nonlocal count
        count += 1
        if count % 128 == 0:
            ctx.check_cancelled()
        if (
            name in parents
            or len(parents) > 64
            or count > 100000
            or not np.isfinite(transform).all()
        ):
            raise ValueError("Invalid or excessive AMF instance expansion")
        if name in objects:
            scene.add_geometry(
                objects[name],
                node_name=f"amf_inst_{count}",
                geom_name=f"amf_obj_{name}",
                transform=transform,
            )
        elif name in children:
            visited.add(name)
            for ref, local in children[name]:
                visit(ref, transform @ local, (*parents, name))
        else:
            raise ValueError("Unknown AMF object id")

    for key in children:
        if key not in referenced:
            visit(key, np.eye(4), ())
    if len(visited) != len(children):
        raise ValueError("Cyclic AMF constellation")
    return scene


class AmfReadConverter(BaseConverter):
    """ISO/ASTM 52915 AMF reader (plain XML and ZIP-compressed) into @trimesh."""

    id: ClassVar[str] = "mesh.amf_read"
    source: ClassVar[str] = "amf"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh", "py:lxml")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 AMF 文件不存在。")
        ctx.check_cancelled()

        etree: Any = importlib.import_module("lxml.etree")
        np: Any = importlib.import_module("numpy")
        trimesh: Any = importlib.import_module("trimesh")

        ctx.report(0.15, "正在读取 AMF 增材制造网格")
        xml_bytes = _read_amf_xml_bytes(src.path)

        try:
            parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
            root = etree.fromstring(xml_bytes, parser=parser)
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 AMF XML 文件，文件可能已损坏或语法无效。",
                hint="请确认文件符合 ISO/ASTM 52915 AMF 标准。",
                details=str(exc),
            ) from exc

        if _localname(root.tag) != "amf":
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"无效的 AMF 根元素：<{root.tag}>。",
                hint="合法 AMF 文件的根标签必须为 <amf>。",
            )

        unit_raw = str(root.attrib.get("unit", "millimeter")).strip().lower()
        if unit_raw not in _AMF_UNIT_TO_MM:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, f"不支持的 AMF 长度单位：{unit_raw}。"
            )
        unit_scale = _AMF_UNIT_TO_MM[unit_raw]

        objects: dict[str, Any] = {}
        try:
            for idx, obj_el in enumerate(_children_by_name(root, "object")):
                ctx.check_cancelled()
                obj_id = str(obj_el.attrib.get("id", str(idx)))
                if obj_id in objects:
                    raise ValueError("Duplicate AMF object id")
                obj_color = _parse_color_rgba(obj_el)
                mesh_el = _child_by_name(obj_el, "mesh")
                if mesh_el is None:
                    continue

                verts_el = _child_by_name(mesh_el, "vertices")
                if verts_el is None:
                    continue
                verts: list[tuple[float, float, float]] = []
                for v_el in _children_by_name(verts_el, "vertex"):
                    coords = _child_by_name(v_el, "coordinates")
                    if coords is None:
                        raise ValueError("AMF <vertex> missing <coordinates>")
                    verts.append(
                        (
                            _float_child(coords, "x") * unit_scale,
                            _float_child(coords, "y") * unit_scale,
                            _float_child(coords, "z") * unit_scale,
                        )
                    )

                faces: list[tuple[int, int, int]] = []
                face_colors: list[tuple[int, int, int, int]] = []
                has_color = False
                n_verts = len(verts)
                for vol_el in _children_by_name(mesh_el, "volume"):
                    vol_color = _parse_color_rgba(vol_el) or obj_color
                    for tri_el in _children_by_name(vol_el, "triangle"):
                        v1_el = _child_by_name(tri_el, "v1")
                        v2_el = _child_by_name(tri_el, "v2")
                        v3_el = _child_by_name(tri_el, "v3")
                        if (
                            v1_el is None
                            or v2_el is None
                            or v3_el is None
                            or v1_el.text is None
                            or v2_el.text is None
                            or v3_el.text is None
                        ):
                            raise ValueError("AMF <triangle> missing v1/v2/v3 index")
                        i1 = int(v1_el.text.strip())
                        i2 = int(v2_el.text.strip())
                        i3 = int(v3_el.text.strip())
                        if not (0 <= i1 < n_verts and 0 <= i2 < n_verts and 0 <= i3 < n_verts):
                            raise ValueError(
                                f"AMF triangle index ({i1}, {i2}, {i3}) out of range [0, {n_verts})"
                            )
                        faces.append((i1, i2, i3))
                        tri_color = _parse_color_rgba(tri_el) or vol_color
                        if tri_color is not None:
                            has_color = True
                            face_colors.append(tri_color)
                        else:
                            face_colors.append((200, 200, 200, 255))

                if not verts or not faces:
                    continue

                mesh = trimesh.Trimesh(
                    vertices=np.asarray(verts, dtype=np.float64),
                    faces=np.asarray(faces, dtype=np.int64),
                    face_colors=np.asarray(face_colors, dtype=np.uint8) if has_color else None,
                    process=False,
                )
                objects[obj_id] = mesh
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "解析 AMF 网格拓扑与坐标数据失败。",
                hint="请检查 AMF 文件中的顶点坐标与三角形索引是否完整。",
                details=str(exc),
            ) from exc

        if not objects:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "AMF 文件未包含任何有效三角网格几何。",
            )

        constellations = _children_by_name(root, "constellation")
        payload: Any
        if constellations:
            try:
                payload = _assemble(objects, constellations, unit_scale, np, trimesh, ctx)
            except (ValueError, OverflowError) as exc:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "AMF 装配的引用、层级或变换无效，无法完整导入。",
                    details=str(exc),
                ) from exc
        elif len(objects) == 1:
            payload = next(iter(objects.values()))
        else:
            scene = trimesh.Scene()
            for obj_id, mesh in objects.items():
                scene.add_geometry(
                    mesh,
                    node_name=f"amf_obj_{obj_id}",
                    geom_name=f"amf_obj_{obj_id}",
                )
            payload = scene

        ctx.report(1.0, "AMF 网格读取完成")
        return Artifact.memory("@trimesh", payload, source_format=self.source, source_unit=unit_raw)


def _extract_amf_submeshes(payload: Any, trimesh: Any) -> list[Any]:
    """Return a non-empty list of world-transformed Trimesh objects for AMF export."""
    if isinstance(payload, trimesh.Trimesh):
        if len(payload.vertices) == 0 or len(payload.faces) == 0:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "三维网格不包含有效三角面片。")
        return [payload]
    if isinstance(payload, trimesh.Scene):
        if not payload.geometry:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "三维场景不包含任何有效网格几何。")
        try:
            parts = [
                m
                for m in payload.dump(concatenate=False)
                if isinstance(m, trimesh.Trimesh) and len(m.vertices) > 0 and len(m.faces) > 0
            ]
        except Exception:  # noqa: BLE001
            parts = []
        if parts:
            return parts
    single = as_single_trimesh(payload, require_faces=True)
    return [single]


def _append_amf_color(parent: Any, rgba: Any, etree: Any) -> None:
    col = etree.SubElement(parent, "color")
    for ch, val in zip(("r", "g", "b", "a"), rgba, strict=True):
        el = etree.SubElement(col, ch)
        el.text = f"{float(val) / 255.0:.6g}"


class AmfWriteConverter(BaseConverter):
    """ISO/ASTM 52915 AMF writer from @trimesh."""

    id: ClassVar[str] = "mesh.amf_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "amf"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh", "py:lxml")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间三维网格数据对象。")
        ctx.check_cancelled()

        etree: Any = importlib.import_module("lxml.etree")
        np: Any = importlib.import_module("numpy")
        trimesh: Any = importlib.import_module("trimesh")

        ctx.report(0.2, "正在写出 AMF 增材制造网格")
        parts = _extract_amf_submeshes(src.payload, trimesh)
        out_path = ctx.output_path(".amf")

        try:
            root = etree.Element("amf", unit="millimeter", version="1.1")
            for obj_idx, mesh in enumerate(parts):
                ctx.check_cancelled()
                obj_el = etree.SubElement(root, "object", id=str(obj_idx))
                mesh_el = etree.SubElement(obj_el, "mesh")
                verts_el = etree.SubElement(mesh_el, "vertices")

                verts = np.asarray(mesh.vertices, dtype=np.float64)
                faces = np.asarray(mesh.faces, dtype=np.int64)
                for vx, vy, vz in verts:
                    v_el = etree.SubElement(verts_el, "vertex")
                    c_el = etree.SubElement(v_el, "coordinates")
                    x_el = etree.SubElement(c_el, "x")
                    x_el.text = f"{float(vx):.17g}"
                    y_el = etree.SubElement(c_el, "y")
                    y_el.text = f"{float(vy):.17g}"
                    z_el = etree.SubElement(c_el, "z")
                    z_el.text = f"{float(vz):.17g}"

                vol_el = etree.SubElement(mesh_el, "volume")
                face_colors: Any = None
                uniform_color: Any = None
                visual = getattr(mesh, "visual", None)
                if visual is not None and getattr(visual, "kind", None) == "face":
                    fc = np.asarray(visual.face_colors, dtype=np.uint8)
                    if fc.ndim == 2 and len(fc) == len(faces) and fc.shape[1] >= 4:
                        if bool(np.all(fc == fc[0])):
                            uniform_color = fc[0][:4]
                        else:
                            face_colors = fc[:, :4]

                if uniform_color is not None:
                    _append_amf_color(vol_el, uniform_color, etree)

                for f_idx, (i1, i2, i3) in enumerate(faces):
                    tri_el = etree.SubElement(vol_el, "triangle")
                    v1_el = etree.SubElement(tri_el, "v1")
                    v1_el.text = str(int(i1))
                    v2_el = etree.SubElement(tri_el, "v2")
                    v2_el.text = str(int(i2))
                    v3_el = etree.SubElement(tri_el, "v3")
                    v3_el.text = str(int(i3))
                    if face_colors is not None:
                        _append_amf_color(tri_el, face_colors[f_idx], etree)

            xml_bytes = etree.tostring(
                root,
                xml_declaration=True,
                encoding="UTF-8",
                pretty_print=True,
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(xml_bytes)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写出 AMF 增材制造文件失败。",
                details=str(exc),
            ) from exc

        if not out_path.is_file() or out_path.stat().st_size == 0:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "未能生成有效的 AMF 输出文件。")

        ctx.report(1.0, "AMF 写出完成")
        return Artifact.file(self.target, out_path)


EXTRA_MESH_CONVERTERS: tuple[type[BaseConverter], ...] = (
    AmfReadConverter,
    AmfWriteConverter,
)

for _conv_cls in EXTRA_MESH_CONVERTERS:
    if CATALOG.contains(_conv_cls.source) and CATALOG.contains(_conv_cls.target):
        register(_conv_cls)
