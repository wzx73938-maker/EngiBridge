"""Extra text-table data formats (TSV, numeric TXT, numeric DAT) on the ``@table`` hub.

Provides content-based sniffers (including Tecplot ``.dat`` disambiguation) and
``EXTRA_DATA_FORMAT_SPECS`` ready for Step 3 ``formats.py`` integration.
Converters register conditionally only when their format IDs are present in ``CATALOG``.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.data.bundle import (
    DataBundle,
    primary_table_entry,
    require_bundle,
    require_source_file,
    sanitize_filename_component,
    try_parse_float,
)
from engibridge.converters.data.tabular import (
    _FAST_CSV_THRESHOLD_BYTES,
    _decode_text_bytes,
    _rows_to_table_and_headers,
    _try_fast_numeric_delimited,
    _write_single_delimited_file,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG, Category, FormatSpec

_COMMENT_PREFIXES: tuple[str, ...] = ("#", "%", "//", "!")
_TECPLOT_VARS_RE = re.compile(r"\bVARIABLES\s*=", re.IGNORECASE)
_TECPLOT_ZONE_RE = re.compile(
    r"\bZONE\b[^\n\r]*\b(?:NODES|N|ELEMENTS|E|ZONETYPE|DATAPACKING|F|I|T)\s*=",
    re.IGNORECASE,
)


def _looks_like_tecplot(text: str) -> bool:
    """Return True if header text looks like a Tecplot ASCII mesh/field .dat file."""
    return bool(_TECPLOT_VARS_RE.search(text) or _TECPLOT_ZONE_RE.search(text))


def _split_text_table_line(line: str, delimiter: str | None) -> list[str]:
    if delimiter is None:
        return line.split()
    return [cell.strip() for cell in line.split(delimiter)]


def _detect_line_delimiter(sample_lines: list[str]) -> str | None:
    """Detect whether sample lines use tab, comma, semicolon, or whitespace separation."""
    for cand in ("\t", ",", ";"):
        counts = [line.count(cand) for line in sample_lines if line]
        if counts and counts[0] >= 1 and all(c == counts[0] for c in counts):
            return cand
    return None


def _parse_numeric_text_table(text: str) -> tuple[Any, list[str] | None]:
    """Parse an engineering whitespace/delimited numeric text table (.txt / .dat)."""
    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not raw_lines:
        raise ValueError("文本数据表为空。")

    comment_headers: list[str] | None = None
    data_lines: list[str] = []
    for line in raw_lines:
        if line.startswith(_COMMENT_PREFIXES):
            cleaned = line.lstrip("#%/!").strip()
            if cleaned and not data_lines:
                # Candidate header inside leading comment block
                comment_headers = re.split(r"[\t,;]+|\s+", cleaned)
            continue
        data_lines.append(line)

    if not data_lines:
        raise ValueError("文本数据表仅包含注释，无有效数据行。")

    sample = data_lines[1:6] if len(data_lines) >= 2 else data_lines[:5]
    delimiter = _detect_line_delimiter(sample)

    if delimiter is not None:
        reader = csv.reader(io.StringIO("\n".join(data_lines)), delimiter=delimiter)
        rows: list[list[Any]] = [
            [c.strip() for c in row] for row in reader if any(c.strip() for c in row)
        ]
    else:
        rows = [_split_text_table_line(ln, None) for ln in data_lines]

    if not rows:
        raise ValueError("未解析到有效数据行。")

    if len(rows) == 1 and not all(try_parse_float(cell)[0] for cell in rows[0]):
        raise ValueError("仅包含单行非数值文本，不是有效的工程数据表。")

    arr, headers = _rows_to_table_and_headers(rows)
    if arr.dtype.kind not in ("i", "u", "f"):
        raise ValueError("文本数据表需包含标准数值列。")

    if headers is None and comment_headers is not None and len(comment_headers) == arr.shape[1]:
        headers = [h.strip() or f"col_{idx}" for idx, h in enumerate(comment_headers)]

    return arr, headers


# --------------------------------------------------------------------------- sniffers


def sniff_tsv(head: bytes, _path: Path) -> float:
    """Content sniffer for tab-separated engineering tables (.tsv)."""
    if not head or b"\x00" in head:
        return 0.0
    try:
        text = _decode_text_bytes(head)
    except ValueError:
        return 0.0
    lines = [ln for ln in text.splitlines() if ln.strip()][:8]
    if len(lines) < 2:
        return 0.0
    tab_counts = [ln.count("\t") for ln in lines]
    if tab_counts[0] >= 1 and all(c == tab_counts[0] for c in tab_counts[1:]):
        return 0.92
    return 0.0


def _sniff_numeric_text(head: bytes, *, reject_tecplot: bool) -> float:
    if not head or b"\x00" in head:
        return 0.0
    try:
        text = _decode_text_bytes(head)
    except ValueError:
        return 0.0
    if reject_tecplot and _looks_like_tecplot(text):
        return 0.0

    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith(_COMMENT_PREFIXES)
    ]
    if len(lines) < 2:
        return 0.0
    # Drop final potentially truncated line from 4 KB head slice when > 2 lines exist
    if len(head) >= 4096 and len(lines) > 2:
        lines = lines[:-1]

    sample = lines[1:8] if len(lines) >= 3 else lines[:8]
    delimiter = _detect_line_delimiter(sample)
    numeric_rows: list[list[str]] = []
    for ln in lines[:10]:
        parts = _split_text_table_line(ln, delimiter)
        if parts and all(try_parse_float(tok)[0] for tok in parts):
            numeric_rows.append(parts)
    if len(numeric_rows) < 2:
        return 0.0
    width = len(numeric_rows[0])
    if width >= 1 and all(len(r) == width for r in numeric_rows):
        return 0.90 if reject_tecplot else 0.88
    return 0.0


def sniff_txt_table(head: bytes, _path: Path) -> float:
    """Content sniffer for pure numeric whitespace/delimited .txt tables."""
    return _sniff_numeric_text(head, reject_tecplot=False)


def sniff_dat_table(head: bytes, _path: Path) -> float:
    """Content sniffer for numeric .dat tables (explicitly yields to Tecplot ASCII .dat)."""
    return _sniff_numeric_text(head, reject_tecplot=True)


# --------------------------------------------------------------------------- format specs

EXTRA_DATA_FORMAT_SPECS: tuple[FormatSpec, ...] = (
    FormatSpec(
        "tsv",
        "TSV 制表符表格",
        (".tsv",),
        Category.DATA,
        ("Excel", "通用"),
        "制表符分隔纯文本工程数据表",
        sniff=sniff_tsv,
    ),
    FormatSpec(
        "txt_table",
        "TXT 数值数据表",
        (".txt",),
        Category.DATA,
        ("MATLAB", "Origin", "通用"),
        "空格或分隔符排版的纯文本工程数值矩阵",
        sniff=sniff_txt_table,
    ),
    FormatSpec(
        "dat_table",
        "DAT 数值数据表",
        (".dat",),
        Category.DATA,
        ("Origin", "COMSOL", "通用"),
        "通用科研实验纯文本数值表格（自动区分 Tecplot 网格）",
        sniff=sniff_dat_table,
    ),
)


def _register_if_known(cls: type[BaseConverter]) -> type[BaseConverter]:
    """Register converter only when its format IDs exist in CATALOG."""
    if CATALOG.contains(cls.source) and CATALOG.contains(cls.target):
        register(cls)
    return cls


def _write_multi_delimited(
    bundle: DataBundle,
    ctx: ConversionContext,
    *,
    target_format: str,
    suffix: str,
    delimiter: str,
    encoding: str,
) -> Artifact:
    if len(bundle.tables) == 1:
        out_path = ctx.output_path(suffix)
        _, raw_arr, col_headers = primary_table_entry(bundle)
        _write_single_delimited_file(
            out_path,
            raw_arr,
            col_headers,
            delimiter=delimiter,
            ctx=ctx,
            encoding=encoding,
        )
        return Artifact.file(target_format, out_path)

    ctx.work_dir.mkdir(parents=True, exist_ok=True)
    used_lower: set[str] = set()
    written_paths: list[Path] = []
    total = len(bundle.tables)
    for idx, (name, raw_arr) in enumerate(bundle.tables.items()):
        ctx.check_cancelled()
        safe_stem = sanitize_filename_component(name, used_lower)
        file_path = ctx.work_dir / f"{safe_stem}{suffix}"
        _write_single_delimited_file(
            file_path,
            raw_arr,
            bundle.headers.get(name),
            delimiter=delimiter,
            ctx=ctx,
            encoding=encoding,
        )
        written_paths.append(file_path)
        ctx.report(0.2 + 0.75 * (idx + 1) / total, f"已写入分表 {file_path.name}")
    return Artifact.file(target_format, written_paths[0], extra_files=tuple(written_paths[1:]))


# --------------------------------------------------------------------------- converters


@_register_if_known
class TsvReadConverter(BaseConverter):
    id: ClassVar[str] = "data.tsv_read"
    source: ClassVar[str] = "tsv"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 TSV 表格中")
        try:
            raw_bytes = src_path.read_bytes()
            if b"\x00" in raw_bytes:
                raise ValueError("TSV 文件包含非法二进制 NUL 字节。")
            text = _decode_text_bytes(raw_bytes)
            fast_res = (
                _try_fast_numeric_delimited(text, delimiter="\t")
                if len(raw_bytes) >= _FAST_CSV_THRESHOLD_BYTES
                else None
            )
            if fast_res is not None:
                arr, col_headers = fast_res
            else:
                reader = csv.reader(io.StringIO(text), delimiter="\t")
                rows = [row for row in reader if any(cell.strip() != "" for cell in row)]
                if not rows:
                    raise ValueError("TSV 文件不包含有效数据。")
                if len(rows) == 1 and not all(try_parse_float(c)[0] for c in rows[0]):
                    raise ValueError("TSV 文件仅包含单行非数值文本，缺少数据行。")
                arr, col_headers = _rows_to_table_and_headers(rows)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 TSV 文件，请检查编码与制表符列格式。",
                hint="请确认文件为 UTF-8 或 GB18030 编码的标准制表符分隔表格。",
                details=str(exc),
            ) from exc

        table_name = src_path.stem or "data"
        headers_map = {table_name: col_headers} if col_headers is not None else {}
        bundle = DataBundle(
            tables={table_name: arr},
            headers=headers_map,
            meta={"source_format": self.source},
        )
        ctx.report(1.0, "TSV 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@_register_if_known
class TsvWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.tsv_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "tsv"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = (
        "多表数据按表拆分为多个 UTF-8 TSV 文件，高维数组展平为二维表格且文本序列化不保留二进制类型"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        bundle = require_bundle(src)
        ctx.check_cancelled()
        ctx.report(0.2, "正在写入 TSV 表格")
        try:
            art = _write_multi_delimited(
                bundle,
                ctx,
                target_format=self.target,
                suffix=".tsv",
                delimiter="\t",
                encoding="utf-8-sig",
            )
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 TSV 文件失败。",
                details=str(exc),
            ) from exc
        ctx.report(1.0, "TSV 写入完成")
        return art


@_register_if_known
class TxtTableReadConverter(BaseConverter):
    id: ClassVar[str] = "data.txt_table_read"
    source: ClassVar[str] = "txt_table"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 TXT 数值数据表中")
        try:
            raw_bytes = src_path.read_bytes()
            if b"\x00" in raw_bytes:
                raise ValueError("TXT 文件包含非法二进制 NUL 字节。")
            text = _decode_text_bytes(raw_bytes)
            arr, col_headers = _parse_numeric_text_table(text)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 TXT 数值数据表，请确认文件为规整的纯文本数值列。",
                hint="请确认文件仅包含可选注释/表头与一致列数的数值行。",
                details=str(exc),
            ) from exc

        table_name = src_path.stem or "data"
        headers_map = {table_name: col_headers} if col_headers is not None else {}
        bundle = DataBundle(
            tables={table_name: arr},
            headers=headers_map,
            meta={"source_format": self.source},
        )
        ctx.report(1.0, "TXT 数值表读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@_register_if_known
class TxtTableWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.txt_table_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "txt_table"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = (
        "多表数据按表拆分为多个纯文本数值表文件，高维数组展平为二维表格且不保留二进制类型"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        bundle = require_bundle(src)
        ctx.check_cancelled()
        ctx.report(0.2, "正在写入 TXT 数值数据表")
        try:
            art = _write_multi_delimited(
                bundle,
                ctx,
                target_format=self.target,
                suffix=".txt",
                delimiter="\t",
                encoding="utf-8",
            )
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 TXT 数值数据表失败。",
                details=str(exc),
            ) from exc
        ctx.report(1.0, "TXT 数值表写入完成")
        return art


@_register_if_known
class DatTableReadConverter(BaseConverter):
    id: ClassVar[str] = "data.dat_table_read"
    source: ClassVar[str] = "dat_table"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 DAT 数值数据表中")
        try:
            raw_bytes = src_path.read_bytes()
            if b"\x00" in raw_bytes:
                raise ValueError("DAT 文件包含非法二进制 NUL 字节。")
            text = _decode_text_bytes(raw_bytes)
            if _looks_like_tecplot(text[:4096]):
                raise ValueError("输入文件为 Tecplot 网格文件而非纯数值表格。")
            arr, col_headers = _parse_numeric_text_table(text)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 DAT 数值数据表，请确认文件为纯文本数值表格而非二进制/Tecplot 网格。",
                details=str(exc),
            ) from exc

        table_name = src_path.stem or "data"
        headers_map = {table_name: col_headers} if col_headers is not None else {}
        bundle = DataBundle(
            tables={table_name: arr},
            headers=headers_map,
            meta={"source_format": self.source},
        )
        ctx.report(1.0, "DAT 数值表读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@_register_if_known
class DatTableWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.dat_table_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "dat_table"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = (
        "多表数据按表拆分为多个 DAT 数值表文件，高维数组展平为二维表格且不保留二进制类型"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        bundle = require_bundle(src)
        ctx.check_cancelled()
        ctx.report(0.2, "正在写入 DAT 数值数据表")
        try:
            art = _write_multi_delimited(
                bundle,
                ctx,
                target_format=self.target,
                suffix=".dat",
                delimiter="\t",
                encoding="utf-8",
            )
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 DAT 数值数据表失败。",
                details=str(exc),
            ) from exc
        ctx.report(1.0, "DAT 数值表写入完成")
        return art
