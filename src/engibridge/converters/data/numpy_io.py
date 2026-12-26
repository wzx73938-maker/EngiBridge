"""NumPy NPY and NPZ converters on the ``@table`` hub."""

from __future__ import annotations

from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.data.bundle import (
    DataBundle,
    primary_table_entry,
    require_bundle,
    require_source_file,
    to_safe_numpy_array,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


@register
class NpyReadConverter(BaseConverter):
    id: ClassVar[str] = "data.npy_read"
    source: ClassVar[str] = "npy"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:numpy",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 NPY 数组中")
        try:
            loaded: Any = np.load(src_path, allow_pickle=False)
            if not isinstance(loaded, np.ndarray):
                raise ValueError("输入文件不是单个 NPY 数组文件。")
            arr = np.array(loaded, copy=True)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 NPY 文件，文件可能已损坏或包含不安全的 Pickle 对象。",
                hint="请确认文件为标准数值 NPY 格式且未包含 Python 对象数组。",
                details=str(exc),
            ) from exc

        table_name = src_path.stem or "data"
        bundle = DataBundle(tables={table_name: arr}, meta={"source_format": self.source})
        ctx.report(1.0, "NPY 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class NpyWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.npy_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "npy"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:numpy",)
    loss_note: ClassVar[str] = "NPY 仅保存主数组，多变量表格不保留其余表"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".npy")
        ctx.report(0.2, "正在写入 NPY 文件")
        name, raw_arr, _ = primary_table_entry(bundle)
        if len(bundle.tables) > 1:
            ctx.log("warning", f"NPY 仅支持单数组，仅导出主表 {name}")
        try:
            arr = to_safe_numpy_array(raw_arr)
            with out_path.open("wb") as fh:
                np.save(fh, arr, allow_pickle=False)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 NPY 文件失败。",
                hint="请检查数组数据类型是否为标准数值或字符串类型。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "NPY 写入完成")
        return Artifact.file(self.target, out_path)


@register
class NpzReadConverter(BaseConverter):
    id: ClassVar[str] = "data.npz_read"
    source: ClassVar[str] = "npz"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:numpy",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 NPZ 归档中")
        tables: dict[str, Any] = {}
        try:
            loaded: Any = np.load(src_path, allow_pickle=False)
            if not hasattr(loaded, "files"):
                raise ValueError("输入文件不是有效的 NPZ 归档。")
            with loaded as archive:
                keys = list(archive.files)
                if not keys:
                    raise ValueError("NPZ 归档不包含任何数组。")
                for idx, key in enumerate(keys):
                    ctx.check_cancelled()
                    tables[str(key)] = np.array(archive[key], copy=True)
                    ctx.report(0.1 + 0.85 * (idx + 1) / len(keys), f"已读取数组 {key}")
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 NPZ 文件，文件可能已损坏或包含不安全的 Pickle 对象。",
                hint="请确认文件为标准 NumPy NPZ 压缩归档。",
                details=str(exc),
            ) from exc

        bundle = DataBundle(tables=tables, meta={"source_format": self.source})
        ctx.report(1.0, "NPZ 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class NpzWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.npz_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "npz"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:numpy",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".npz")
        ctx.report(0.2, "正在写入 NPZ 归档")
        try:
            arrays = {name: to_safe_numpy_array(val) for name, val in bundle.tables.items()}
            with out_path.open("wb") as fh:
                np.savez_compressed(fh, **arrays)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 NPZ 文件失败。",
                hint="请检查数据内容是否可序列化为 NumPy 数组。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "NPZ 写入完成")
        return Artifact.file(self.target, out_path)
