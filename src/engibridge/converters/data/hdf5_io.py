"""HDF5 scientific container converters on the ``@table`` hub."""

from __future__ import annotations

from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.data.bundle import (
    DataBundle,
    decode_bytes_array,
    lazy_import,
    require_bundle,
    require_source_file,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


@register
class Hdf5ReadConverter(BaseConverter):
    id: ClassVar[str] = "data.hdf5_read"
    source: ClassVar[str] = "hdf5"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:h5py",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        h5py = lazy_import("h5py", "py:h5py")

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 HDF5 容器中")
        tables: dict[str, Any] = {}
        headers: dict[str, list[str]] = {}

        try:
            with h5py.File(src_path, "r") as hf:

                def _visit(name: str, obj: Any) -> None:
                    ctx.check_cancelled()
                    if not isinstance(obj, h5py.Dataset):
                        return
                    key = name.lstrip("/")
                    arr = decode_bytes_array(np.asarray(obj[()]))
                    tables[key] = arr
                    raw_headers = obj.attrs.get("headers")
                    if raw_headers is not None:
                        decoded = decode_bytes_array(np.asarray(raw_headers))
                        headers[key] = [str(item) for item in decoded.flat]

                hf.visititems(_visit)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 HDF5 文件，文件可能已损坏或不是有效的 HDF5 容器。",
                hint="请确认文件能在 HDFView 或 h5py 中正常打开。",
                details=str(exc),
            ) from exc

        if not tables:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "HDF5 文件中未找到任何数据集。",
                hint="请确认文件包含至少一个 HDF5 Dataset。",
            )

        bundle = DataBundle(tables=tables, headers=headers, meta={"source_format": self.source})
        ctx.report(1.0, "HDF5 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class Hdf5WriteConverter(BaseConverter):
    id: ClassVar[str] = "data.hdf5_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "hdf5"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:h5py",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        h5py = lazy_import("h5py", "py:h5py")

        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".h5")
        ctx.report(0.2, "正在写入 HDF5 文件")

        try:
            with h5py.File(out_path, "w") as hf:
                total = len(bundle.tables)
                for idx, (name, raw_arr) in enumerate(bundle.tables.items()):
                    ctx.check_cancelled()
                    key = name.strip("/") or f"table_{idx}"
                    arr = np.asarray(raw_arr)
                    if arr.dtype.kind in ("U", "O"):
                        ds = hf.create_dataset(
                            key,
                            data=arr.astype(str).astype(object),
                            dtype=h5py.string_dtype(encoding="utf-8"),
                        )
                    else:
                        ds = hf.create_dataset(key, data=arr)
                    col_headers = bundle.headers.get(name)
                    if col_headers:
                        ds.attrs["headers"] = [str(h) for h in col_headers]
                    ctx.report(0.2 + 0.75 * (idx + 1) / total, f"已写入数据集 {key}")
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 HDF5 文件失败。",
                hint="请检查数据集名称及数据类型是否受 HDF5 支持。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "HDF5 写入完成")
        return Artifact.file(self.target, out_path)
