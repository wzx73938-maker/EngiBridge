"""MATLAB MAT (v4~v7.2 via SciPy) and MAT v7.3 (HDF5 via h5py) converters."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.data.bundle import (
    DataBundle,
    decode_bytes_array,
    lazy_import,
    require_bundle,
    require_source_file,
    sanitize_matlab_identifier,
    to_safe_numpy_array,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

_MAT73_USERBLOCK_SIZE = 512
_MAT_META_KEYS = frozenset({"__header__", "__version__", "__globals__"})


def _build_mat73_userblock() -> bytes:
    """Construct a valid 512-byte MATLAB v7.3 MAT-file header block."""
    timestamp = datetime.now(UTC).strftime("%a %b %d %H:%M:%S %Y")
    text = f"MATLAB 7.3 MAT-file, Platform: EngiBridge, Created on: {timestamp}"
    header_text = text.encode("ascii", errors="ignore")[:116].ljust(116, b" ")
    subsys_offset = b"\x00" * 8
    version_and_endian = b"\x00\x02IM"  # Version 0x0200 + little-endian 'IM'
    padding = b"\x00" * (_MAT73_USERBLOCK_SIZE - 128)
    return header_text + subsys_offset + version_and_endian + padding


def _matlab_class_name(arr: Any) -> bytes:
    """Return the MATLAB_class attribute bytes corresponding to a NumPy dtype."""
    mapping = {
        "float64": b"double",
        "float32": b"single",
        "int8": b"int8",
        "int16": b"int16",
        "int32": b"int32",
        "int64": b"int64",
        "uint8": b"uint8",
        "uint16": b"uint16",
        "uint32": b"uint32",
        "uint64": b"uint64",
        "bool": b"logical",
    }
    return mapping.get(str(arr.dtype), b"double")


def _unique_table_key(base: str, tables: dict[str, Any]) -> str:
    candidate = base
    suffix = 1
    while candidate in tables:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def _flatten_matlab_value(prefix: str, value: Any, tables: dict[str, Any]) -> None:
    """Recursively flatten MATLAB structs and heterogeneous cell arrays into clean ndarrays."""
    import numpy as np

    if hasattr(value, "toarray") and callable(value.toarray):
        value = value.toarray()

    arr = np.asarray(value)

    # 1. Structured NumPy array -> MATLAB struct or struct array
    if arr.dtype.names is not None:
        field_names = list(arr.dtype.names)
        if arr.size == 0 or not field_names:
            return
        if arr.size == 1:
            elem = arr.flat[0]
            for fname in field_names:
                _flatten_matlab_value(f"{prefix}__{fname}", elem[fname], tables)
            return
        for idx, elem in enumerate(arr.flat):
            for fname in field_names:
                _flatten_matlab_value(f"{prefix}__{idx}__{fname}", elem[fname], tables)
        return

    # 2. Try clean decoding for byte-string / uniform string or scalar MATLAB cell arrays
    decoded = decode_bytes_array(arr)
    if decoded.dtype != object:
        tables[_unique_table_key(prefix, tables)] = decoded
        return

    # 3. Heterogeneous MATLAB cell array (contains nested matrices, structs, or mixed types)
    if decoded.size == 0:
        tables[_unique_table_key(prefix, tables)] = np.empty(decoded.shape, dtype=str)
        return

    for idx, cell_val in enumerate(decoded.flat):
        _flatten_matlab_value(f"{prefix}__cell{idx}", cell_val, tables)


def _decode_mat73_dataset(hf: Any, obj: Any) -> Any:
    """Decode a single HDF5 dataset inside a MATLAB v7.3 file (char, complex, refs, numeric)."""
    import numpy as np

    h5py = lazy_import("h5py", "py:h5py")

    arr = np.asarray(obj[()])
    matlab_cls = obj.attrs.get("MATLAB_class")
    if isinstance(matlab_cls, (bytes, bytearray)):
        cls_str = matlab_cls.decode("ascii", errors="ignore")
    else:
        cls_str = str(matlab_cls) if matlab_cls is not None else ""

    if cls_str == "char" and arr.dtype == np.uint16:
        if arr.ndim <= 1:
            chars = "".join(chr(int(c)) for c in arr.ravel())
            return np.asarray([chars], dtype=str)
        # MATLAB stores 2D char arrays column-major in HDF5: shape (ncols, nrows)
        transposed = arr.T
        rows = ["".join(chr(int(c)) for c in row) for row in transposed]
        return np.asarray(rows, dtype=str)

    if arr.dtype.names is not None and "real" in arr.dtype.names and "imag" in arr.dtype.names:
        arr = arr["real"].astype(np.float64) + 1j * arr["imag"].astype(np.float64)
        if arr.ndim >= 2:
            arr = np.ascontiguousarray(arr.T)
        return arr

    # Handle MATLAB v7.3 cell arrays storing HDF5 object references into #refs#
    if arr.dtype == object and arr.size > 0 and isinstance(arr.flat[0], h5py.Reference):
        resolved = np.empty(arr.shape, dtype=object)
        for idx, ref in enumerate(arr.flat):
            if ref:
                target = hf[ref]
                resolved.flat[idx] = (
                    _decode_mat73_dataset(hf, target) if isinstance(target, h5py.Dataset) else None
                )
            else:
                resolved.flat[idx] = ""
        if resolved.ndim >= 2:
            resolved = np.ascontiguousarray(resolved.T)
        return resolved

    arr = decode_bytes_array(arr)
    if arr.ndim >= 2 and arr.dtype.kind in ("i", "u", "f", "c", "b"):
        arr = np.ascontiguousarray(arr.T)
    return arr


@register
class MatReadConverter(BaseConverter):
    id: ClassVar[str] = "data.mat_read"
    source: ClassVar[str] = "mat"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:scipy",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        scipy_io = lazy_import("scipy.io.matlab", "py:scipy")

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 MATLAB MAT 文件中")
        try:
            raw: dict[str, Any] = scipy_io.loadmat(src_path, squeeze_me=False)
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 MATLAB MAT (v4~v7.2) 文件，文件可能已损坏或为 v7.3 格式。",
                hint="如果是 MATLAB v7.3 (HDF5) 文件，请使用 mat73 读取或检查文件完整性。",
                details=str(exc),
            ) from exc

        tables: dict[str, Any] = {}
        meta: dict[str, Any] = {"source_format": self.source}
        for key, value in raw.items():
            if key in _MAT_META_KEYS or (key.startswith("__") and key.endswith("__")):
                if key == "__header__":
                    meta["mat_header"] = (
                        value.decode("utf-8", errors="replace")
                        if isinstance(value, (bytes, bytearray))
                        else str(value)
                    )
                elif key == "__version__":
                    meta["mat_version"] = str(value)
                continue
            _flatten_matlab_value(str(key), value, tables)

        if not tables:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "MATLAB MAT 文件中未包含任何有效变量。",
            )

        bundle = DataBundle(tables=tables, meta=meta)
        ctx.report(1.0, "MAT 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class MatWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.mat_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "mat"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:scipy",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        scipy_io = lazy_import("scipy.io.matlab", "py:scipy")

        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".mat")
        ctx.report(0.2, "正在写入 MATLAB MAT (v5) 文件")

        used_names: set[str] = set()
        mdict: dict[str, Any] = {}
        for name, raw_arr in bundle.tables.items():
            ctx.check_cancelled()
            safe_key = sanitize_matlab_identifier(name, used_names)
            mdict[safe_key] = to_safe_numpy_array(raw_arr)

        try:
            scipy_io.savemat(out_path, mdict, do_compression=True)
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 MATLAB MAT 文件失败。",
                hint="请检查数组大小（超过 2GB 建议使用 MATLAB v7.3 格式）及数据类型。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "MAT 写入完成")
        return Artifact.file(self.target, out_path)


@register
class Mat73ReadConverter(BaseConverter):
    id: ClassVar[str] = "data.mat73_read"
    source: ClassVar[str] = "mat73"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:h5py",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        h5py = lazy_import("h5py", "py:h5py")

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 MATLAB v7.3 (HDF5) 文件中")
        tables: dict[str, Any] = {}
        headers: dict[str, list[str]] = {}

        try:
            with h5py.File(src_path, "r") as hf:

                def _visit(name: str, obj: Any) -> None:
                    ctx.check_cancelled()
                    clean = name.lstrip("/")
                    if clean.startswith("#") or "/#" in f"/{clean}":
                        return
                    if not isinstance(obj, h5py.Dataset):
                        return
                    orig_attr = obj.attrs.get("engibridge_orig_name")
                    if isinstance(orig_attr, (bytes, bytearray)):
                        orig_name = orig_attr.decode("utf-8", errors="replace")
                    elif isinstance(orig_attr, str) and orig_attr:
                        orig_name = orig_attr
                    else:
                        orig_name = clean

                    decoded = _decode_mat73_dataset(hf, obj)
                    before_keys = set(tables.keys())
                    _flatten_matlab_value(orig_name, decoded, tables)

                    raw_headers = obj.attrs.get("headers")
                    if raw_headers is not None:
                        dec_h = decode_bytes_array(np.asarray(raw_headers))
                        h_list = [str(item) for item in dec_h.flat]
                        new_keys = [k for k in tables if k not in before_keys]
                        if len(new_keys) == 1:
                            headers[new_keys[0]] = h_list

                hf.visititems(_visit)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 MATLAB v7.3 文件，文件可能已损坏或非 HDF5 格式。",
                hint="请确认文件是 MATLAB -v7.3 格式保存的有效数据文件。",
                details=str(exc),
            ) from exc

        if not tables:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "MATLAB v7.3 文件中未找到有效数据变量。",
            )

        bundle = DataBundle(tables=tables, headers=headers, meta={"source_format": self.source})
        ctx.report(1.0, "MAT v7.3 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class Mat73WriteConverter(BaseConverter):
    id: ClassVar[str] = "data.mat73_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "mat73"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:h5py",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        h5py = lazy_import("h5py", "py:h5py")

        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".mat")
        ctx.report(0.2, "正在写入 MATLAB v7.3 (HDF5) 文件")

        used_names: set[str] = set()
        try:
            with h5py.File(out_path, "w", userblock_size=_MAT73_USERBLOCK_SIZE) as hf:
                total = len(bundle.tables)
                for idx, (name, raw_arr) in enumerate(bundle.tables.items()):
                    ctx.check_cancelled()
                    safe_key = sanitize_matlab_identifier(name, used_names)
                    arr = np.asarray(raw_arr)
                    if arr.ndim >= 2 and arr.dtype.kind in ("i", "u", "f", "c", "b"):
                        stored = np.ascontiguousarray(arr.T)
                    else:
                        stored = arr

                    if stored.dtype.kind in ("U", "O"):
                        ds = hf.create_dataset(
                            safe_key,
                            data=stored.astype(str).astype(object),
                            dtype=h5py.string_dtype(encoding="utf-8"),
                        )
                        ds.attrs["MATLAB_class"] = b"string"
                    elif stored.dtype.kind == "c":
                        real_dtype = np.float32 if stored.dtype == np.complex64 else np.float64
                        comp_dt = np.dtype([("real", real_dtype), ("imag", real_dtype)])
                        comp_arr = np.empty(stored.shape, dtype=comp_dt)
                        comp_arr["real"] = stored.real.astype(real_dtype)
                        comp_arr["imag"] = stored.imag.astype(real_dtype)
                        ds = hf.create_dataset(safe_key, data=comp_arr)
                        ds.attrs["MATLAB_class"] = (
                            b"single" if real_dtype == np.float32 else b"double"
                        )
                    else:
                        ds = hf.create_dataset(safe_key, data=stored)
                        ds.attrs["MATLAB_class"] = _matlab_class_name(arr)

                    if safe_key != name:
                        ds.attrs["engibridge_orig_name"] = name
                    col_headers = bundle.headers.get(name)
                    if col_headers:
                        ds.attrs["headers"] = [str(h) for h in col_headers]

                    ctx.report(0.2 + 0.7 * (idx + 1) / total, f"已写入变量 {safe_key}")

            with out_path.open("r+b") as fh:
                fh.seek(0)
                fh.write(_build_mat73_userblock())
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 MATLAB v7.3 文件失败。",
                hint="请检查数据内容及目标路径写权限。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "MAT v7.3 写入完成")
        return Artifact.file(self.target, out_path)
