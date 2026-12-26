"""Tabular data converters (CSV, JSON, XLSX, Parquet) on the ``@table`` hub."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from pathlib import Path
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.data.bundle import (
    DataBundle,
    lazy_import,
    primary_table_entry,
    require_bundle,
    require_source_file,
    sanitize_filename_component,
    sanitize_json_value,
    sanitize_sheet_name,
    scalar_to_python,
    to_2d_array,
    try_parse_float,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

_TEXT_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "utf-8", "gb18030")


def _decode_text_bytes(raw_bytes: bytes) -> str:
    """Decode text bytes using UTF-8 (with/without BOM) and GB18030 fallback for Windows Chinese."""
    last_exc: Exception | None = None
    for enc in _TEXT_ENCODINGS:
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError as exc:
            last_exc = exc
    raise ValueError(f"无法使用 UTF-8 或 GB18030 解码文本内容：{last_exc}")


def _is_numeric_scalar(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _rows_to_table_and_headers(
    rows: list[list[Any]],
) -> tuple[Any, list[str] | None]:
    """Infer optional header row and build a typed 2D NumPy array from tabular rows."""
    import numpy as np

    if not rows:
        raise ValueError("表格数据为空。")

    first_row = rows[0]
    has_header = False
    if len(rows) >= 2:
        first_all_numeric = all(
            (cell is None)
            or _is_numeric_scalar(cell)
            or (isinstance(cell, str) and try_parse_float(cell)[0])
            for cell in first_row
        )
        if not first_all_numeric:
            has_header = True

    headers: list[str] | None = None
    data_rows = rows
    if has_header:
        headers = [
            str(cell).strip() if cell is not None and str(cell).strip() else f"col_{idx}"
            for idx, cell in enumerate(first_row)
        ]
        data_rows = rows[1:]

    if not data_rows:
        raise ValueError("表格缺少数据行。")

    width = len(data_rows[0])
    if width == 0:
        raise ValueError("表格列数为 0。")
    if len(first_row) != width or any(len(r) != width for r in data_rows):
        raise ValueError("表格每行列数不一致。")

    numeric_rows: list[list[float]] = []
    int_rows: list[list[int]] = []
    all_numeric = True
    all_integers = True
    unsafe_float = False
    for row in data_rows:
        parsed_row: list[float] = []
        parsed_ints: list[int] = []
        for cell in row:
            if cell is None:
                parsed_row.append(math.nan)
                all_integers = False
            elif isinstance(cell, int) and not isinstance(cell, bool):
                parsed_row.append(float(cell))
                unsafe_float |= abs(cell) > 2**53
                parsed_ints.append(cell)
            elif isinstance(cell, float):
                parsed_row.append(cell)
                all_integers = False
            elif isinstance(cell, str):
                stripped = cell.strip()
                ok, num = try_parse_float(stripped)
                if not ok:
                    all_numeric = False
                    break
                parsed_row.append(num)
                if stripped and stripped.lstrip("+-").isdigit():
                    if len(stripped) > 1 and stripped.startswith("0"):
                        all_numeric = False
                        break
                    integer = int(stripped)
                    unsafe_float |= abs(integer) > 2**53
                    parsed_ints.append(integer)
                else:
                    all_integers = False
            else:
                all_numeric = False
                break
        if not all_numeric:
            break
        numeric_rows.append(parsed_row)
        if all_integers:
            int_rows.append(parsed_ints)

    if all_numeric:
        if all_integers:
            try:
                return np.asarray(int_rows, dtype=np.int64), headers
            except OverflowError:
                pass
        if not unsafe_float:
            return np.asarray(numeric_rows, dtype=np.float64), headers

    str_rows = [["" if cell is None else str(cell) for cell in row] for row in data_rows]
    return np.asarray(str_rows, dtype=str), headers


def _json_value_to_array(value: Any) -> Any:
    """Convert a JSON list/nested-list/scalar into a clean NumPy array preserving int64."""
    import numpy as np

    arr = np.asarray(value)
    if arr.dtype == object:
        # Handle JSON arrays containing null (mapped to NaN in float64) if otherwise numeric
        flat = list(arr.flat)
        if all(v is None or _is_numeric_scalar(v) for v in flat):
            floats = [math.nan if v is None else float(v) for v in flat]
            return np.asarray(floats, dtype=np.float64).reshape(arr.shape)
        raise ValueError("JSON 数组包含不规则嵌套或不支持的对象类型。")
    return arr


_FAST_CSV_THRESHOLD_BYTES = 65_536
_CSV_WRITE_CHUNK_ROWS = 50_000


def _try_fast_numeric_delimited(
    text: str,
    delimiter: str = ",",
) -> tuple[Any, list[str] | None] | None:
    """Fast C-level NumPy parser for large clean numeric delimited tables (>= 64 KB).

    Returns ``(ndarray, headers)`` on success or ``None`` to fall back to general ``csv.reader``.
    """
    import numpy as np

    if '"' in text:
        return None

    stripped = text.strip("\r\n")
    if not stripped:
        return None

    first_nl = stripped.find("\n")
    if first_nl < 0:
        return None
    first_line = stripped[:first_nl].rstrip("\r")
    first_cells = first_line.split(delimiter)
    ncols = len(first_cells)
    if ncols == 0:
        return None

    first_all_numeric = all(try_parse_float(cell)[0] for cell in first_cells)
    if first_all_numeric:
        headers: list[str] | None = None
        body = stripped
    else:
        headers = [cell.strip() or f"col_{idx}" for idx, cell in enumerate(first_cells)]
        body = stripped[first_nl + 1 :].strip("\r\n")
        if not body:
            return None

    # Reject empty interior lines or missing cells (e.g. "1,,3") so fallback handles NaN/blanks
    double_delim = delimiter + delimiter
    if double_delim in body or "\n\n" in body or "\r\n\r\n" in body:
        return None

    nrows = body.count("\n") + 1
    # A short row and a long row can otherwise cancel out and shift all readings.
    if any(line.count(delimiter) != ncols - 1 for line in io.StringIO(body)):
        return None
    # Preserve identifiers and avoid saturating int64 in NumPy's fast parser.
    if re.search(r"(?:^|[,\t\n]) *[+-]?(?:0\d+|\d{16,}) *(?=[,\t\r\n]|$)", body):
        return None

    flat_str = body.replace("\r\n", delimiter).replace("\n", delimiter)
    # Check if purely integer (no decimal point, exponent, nan, inf)
    lower_sample = flat_str[:4096].lower()
    maybe_int = (
        "." not in flat_str
        and "e" not in flat_str
        and "E" not in flat_str
        and "nan" not in lower_sample
        and "inf" not in lower_sample
    )
    try:
        if maybe_int:
            arr_i = np.fromstring(flat_str, dtype=np.int64, sep=delimiter)
            if arr_i.size == nrows * ncols:
                return arr_i.reshape((nrows, ncols)), headers
        arr_f = np.fromstring(flat_str, dtype=np.float64, sep=delimiter)
        if arr_f.size == nrows * ncols:
            return arr_f.reshape((nrows, ncols)), headers
    except ValueError:
        return None
    return None


def _write_single_delimited_file(
    out_path: Path,
    raw_arr: Any,
    col_headers: list[str] | None,
    *,
    delimiter: str,
    ctx: ConversionContext,
    encoding: str = "utf-8-sig",
) -> None:
    """Write one 2D table to a delimited text file using a fast NumPy path for numeric arrays."""
    import numpy as np

    arr2d = to_2d_array(raw_arr)
    nrows, ncols = int(arr2d.shape[0]), int(arr2d.shape[1])

    with out_path.open("w", encoding=encoding, newline="") as fh:
        writer = csv.writer(fh, delimiter=delimiter)
        if col_headers is not None and len(col_headers) == ncols:
            writer.writerow(col_headers)

        if arr2d.dtype.kind in ("i", "u", "f") and nrows > 0:
            fmt = "%d" if arr2d.dtype.kind in ("i", "u") else "%.17g"
            for start in range(0, nrows, _CSV_WRITE_CHUNK_ROWS):
                ctx.check_cancelled()
                end = min(start + _CSV_WRITE_CHUNK_ROWS, nrows)
                np.savetxt(fh, arr2d[start:end], delimiter=delimiter, fmt=fmt)
        else:
            for idx, row in enumerate(arr2d):
                if idx % 10_000 == 0:
                    ctx.check_cancelled()
                writer.writerow([scalar_to_python(cell) for cell in row])


@register
class CsvReadConverter(BaseConverter):
    id: ClassVar[str] = "data.csv_read"
    source: ClassVar[str] = "csv"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 CSV 表格中")

        try:
            raw_bytes = src_path.read_bytes()
            if b"\x00" in raw_bytes:
                raise ValueError("CSV 文件包含非法二进制 NUL 字节。")
            text = _decode_text_bytes(raw_bytes)
            fast_res = (
                _try_fast_numeric_delimited(text, delimiter=",")
                if len(raw_bytes) >= _FAST_CSV_THRESHOLD_BYTES
                else None
            )
            if fast_res is not None:
                arr, col_headers = fast_res
            else:
                reader = csv.reader(io.StringIO(text))
                rows = [row for row in reader if any(cell.strip() != "" for cell in row)]
                if not rows:
                    raise ValueError("CSV 文件不包含有效数据。")
                if len(rows) == 1:
                    # Reject single-row non-numeric garbage (e.g., plain text corruption)
                    all_ok = all(try_parse_float(cell)[0] for cell in rows[0])
                    if not all_ok:
                        raise ValueError("CSV 文件仅包含单行非数值文本，缺少数据行。")
                arr, col_headers = _rows_to_table_and_headers(rows)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 CSV 文件，请检查编码（UTF-8）与列格式。",
                hint="请确认文件为标准逗号分隔的 UTF-8 文本表格且每行列数一致。",
                details=str(exc),
            ) from exc

        table_name = src_path.stem or "data"
        headers_map = {table_name: col_headers} if col_headers is not None else {}
        bundle = DataBundle(
            tables={table_name: arr},
            headers=headers_map,
            meta={"source_format": self.source},
        )
        ctx.report(1.0, "CSV 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class CsvWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.csv_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "csv"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = (
        "多表数据按表拆分为多个 UTF-8 CSV 文件，高维数组展平为二维表格且文本序列化不保留二进制类型"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        bundle = require_bundle(src)
        ctx.check_cancelled()
        ctx.report(0.2, "正在写入 CSV 表格")

        try:
            if len(bundle.tables) == 1:
                out_path = ctx.output_path(".csv")
                _, raw_arr, col_headers = primary_table_entry(bundle)
                _write_single_delimited_file(
                    out_path,
                    raw_arr,
                    col_headers,
                    delimiter=",",
                    ctx=ctx,
                )
                ctx.report(1.0, "CSV 写入完成")
                return Artifact.file(self.target, out_path)

            ctx.work_dir.mkdir(parents=True, exist_ok=True)
            used_lower: set[str] = set()
            written_paths: list[Path] = []
            total = len(bundle.tables)
            for idx, (name, raw_arr) in enumerate(bundle.tables.items()):
                ctx.check_cancelled()
                safe_stem = sanitize_filename_component(name, used_lower)
                file_path = ctx.work_dir / f"{safe_stem}.csv"
                _write_single_delimited_file(
                    file_path,
                    raw_arr,
                    bundle.headers.get(name),
                    delimiter=",",
                    ctx=ctx,
                )
                written_paths.append(file_path)
                ctx.report(0.2 + 0.75 * (idx + 1) / total, f"已写入 CSV 分表 {file_path.name}")
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 CSV 文件失败。",
                hint="请检查数据维度和内容是否可导出为二维表格。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "CSV 写入完成")
        return Artifact.file(
            self.target,
            written_paths[0],
            extra_files=tuple(written_paths[1:]),
        )


@register
class JsonReadConverter(BaseConverter):
    id: ClassVar[str] = "data.json_read"
    source: ClassVar[str] = "json"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 JSON 数据中")

        try:
            text = _decode_text_bytes(src_path.read_bytes())
            parsed = json.loads(text)
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 JSON 文件，文件可能存在语法错误或编码损坏。",
                hint="请确认文件为合法 UTF-8 JSON 格式。",
                details=str(exc),
            ) from exc

        tables: dict[str, Any] = {}
        headers: dict[str, list[str]] = {}
        meta: dict[str, Any] = {"source_format": self.source}
        default_name = src_path.stem or "data"

        try:
            if (
                isinstance(parsed, dict)
                and "tables" in parsed
                and isinstance(parsed["tables"], dict)
            ):
                for key, val in parsed["tables"].items():
                    tables[str(key)] = _json_value_to_array(val)
                raw_headers = parsed.get("headers")
                if isinstance(raw_headers, dict):
                    for key, hlist in raw_headers.items():
                        if isinstance(hlist, list):
                            headers[str(key)] = [str(item) for item in hlist]
                raw_meta = parsed.get("meta")
                if isinstance(raw_meta, dict):
                    meta.update(raw_meta)
            elif isinstance(parsed, dict):
                for key, val in parsed.items():
                    if isinstance(val, list):
                        tables[str(key)] = _json_value_to_array(val)
                    elif _is_numeric_scalar(val):
                        tables[str(key)] = np.asarray([val])
            elif isinstance(parsed, list):
                if not parsed:
                    raise ValueError("JSON 数组为空。")
                if all(isinstance(item, dict) for item in parsed):
                    col_names: list[str] = []
                    seen: set[str] = set()
                    for rec in parsed:
                        for key in rec:
                            skey = str(key)
                            if skey not in seen:
                                seen.add(skey)
                                col_names.append(skey)
                    rows: list[list[Any]] = [[rec.get(col) for col in col_names] for rec in parsed]
                    arr, _ = _rows_to_table_and_headers([col_names, *rows])
                    tables[default_name] = arr
                    headers[default_name] = col_names
                else:
                    tables[default_name] = _json_value_to_array(parsed)
            else:
                raise ValueError("JSON 顶层结构必须为对象或数组。")
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "JSON 数据结构无法映射为工程数值表格。",
                hint="请确认 JSON 包含数组、矩阵或对象列表。",
                details=str(exc),
            ) from exc

        if not tables:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "JSON 文件中未提取到有效数据表。",
            )

        bundle = DataBundle(tables=tables, headers=headers, meta=meta)
        ctx.report(1.0, "JSON 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class JsonWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.json_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "json"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = "浮点矩阵序列化为十进制文本数组"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".json")
        ctx.report(0.2, "正在写入 JSON 文件")

        payload = {
            "tables": {name: sanitize_json_value(arr) for name, arr in bundle.tables.items()},
            "headers": {name: [str(col) for col in cols] for name, cols in bundle.headers.items()},
            "meta": sanitize_json_value(bundle.meta),
        }
        try:
            text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
            out_path.write_text(text, encoding="utf-8")
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 JSON 文件失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "JSON 写入完成")
        return Artifact.file(self.target, out_path)


@register
class XlsxReadConverter(BaseConverter):
    id: ClassVar[str] = "data.xlsx_read"
    source: ClassVar[str] = "xlsx"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:openpyxl",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        openpyxl = lazy_import("openpyxl", "py:openpyxl")

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 Excel 工作簿中")

        tables: dict[str, Any] = {}
        headers: dict[str, list[str]] = {}
        wb: Any = None
        try:
            wb = openpyxl.load_workbook(src_path, read_only=True, data_only=True)
            sheet_names = list(wb.sheetnames)
            for idx, sheet_name in enumerate(sheet_names):
                ctx.check_cancelled()
                ws = wb[sheet_name]
                raw_rows = [
                    list(row)
                    for row in ws.iter_rows(values_only=True)
                    if any(cell is not None and str(cell).strip() != "" for cell in row)
                ]
                if not raw_rows:
                    continue
                max_col = 0
                for row in raw_rows:
                    for col_idx in range(len(row) - 1, -1, -1):
                        if row[col_idx] is not None and str(row[col_idx]).strip() != "":
                            max_col = max(max_col, col_idx + 1)
                            break
                if max_col == 0:
                    continue
                trimmed = [row[:max_col] + [None] * max(0, max_col - len(row)) for row in raw_rows]
                arr, col_headers = _rows_to_table_and_headers(trimmed)
                tables[str(sheet_name)] = arr
                if col_headers is not None:
                    headers[str(sheet_name)] = col_headers
                ctx.report(
                    0.1 + 0.85 * (idx + 1) / max(1, len(sheet_names)),
                    f"已读取工作表 {sheet_name}",
                )
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 XLSX 文件，文件可能已损坏或受密码保护。",
                hint="请确认文件为未加密的标准 Excel (.xlsx) 工作簿。",
                details=str(exc),
            ) from exc
        finally:
            if wb is not None:
                wb.close()

        if not tables:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "XLSX 工作簿不包含有效数据表。",
            )

        bundle = DataBundle(tables=tables, headers=headers, meta={"source_format": self.source})
        ctx.report(1.0, "XLSX 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


def _excel_cell(ws: Any, value: Any) -> Any:
    # Excel retains only 15 decimal digits and interprets leading "=" as a formula.
    if isinstance(value, int) and abs(value) >= 10**15:
        return str(value)
    if isinstance(value, str) and value.startswith("="):
        cell = lazy_import("openpyxl.cell", "py:openpyxl").Cell(ws, value=value)
        cell.data_type = "s"
        return cell
    return value


@register
class XlsxWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.xlsx_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "xlsx"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:openpyxl",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        openpyxl = lazy_import("openpyxl", "py:openpyxl")

        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".xlsx")
        ctx.report(0.2, "正在写入 Excel 工作簿")

        try:
            wb = openpyxl.Workbook()
            default_ws = wb.active
            if default_ws is not None:
                wb.remove(default_ws)

            used_lower: set[str] = set()
            total = len(bundle.tables)
            for idx, (name, raw_arr) in enumerate(bundle.tables.items()):
                ctx.check_cancelled()
                sheet_title = sanitize_sheet_name(name, used_lower)
                ws = wb.create_sheet(title=sheet_title)
                arr2d = to_2d_array(raw_arr)
                col_headers = bundle.headers.get(name)
                if col_headers is not None and len(col_headers) == arr2d.shape[1]:
                    ws.append([_excel_cell(ws, str(h)) for h in col_headers])
                for row in arr2d:
                    cleaned_row: list[Any] = []
                    for cell in row:
                        val = scalar_to_python(cell)
                        if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
                            cleaned_row.append(None)
                        else:
                            cleaned_row.append(_excel_cell(ws, val))
                    ws.append(cleaned_row)
                ctx.report(0.2 + 0.7 * (idx + 1) / total, f"已写入工作表 {sheet_title}")

            wb.save(out_path)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 XLSX 工作簿失败。",
                hint="请检查数据维度是否超出 Excel 单表行列上限。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "XLSX 写入完成")
        return Artifact.file(self.target, out_path)


@register
class ParquetReadConverter(BaseConverter):
    id: ClassVar[str] = "data.parquet_read"
    source: ClassVar[str] = "parquet"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:pyarrow",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        import numpy as np

        pq = lazy_import("pyarrow.parquet", "py:pyarrow")

        src_path = require_source_file(src)
        ctx.check_cancelled()
        ctx.report(0.1, "读取 Parquet 数据表中")

        try:
            table = pq.read_table(src_path)
            if table.num_columns == 0 or table.num_rows == 0:
                raise ValueError("Parquet 文件不包含有效行列数据。")
            col_names = [str(c) for c in table.column_names]
            cols = [
                np.asarray(table.column(i).to_numpy(zero_copy_only=False))
                for i in range(table.num_columns)
            ]
            if all(col.dtype.kind in ("i", "u", "f", "b") for col in cols):
                arr = np.column_stack([col.astype(np.float64) for col in cols])
            else:
                arr = np.column_stack([col.astype(str) for col in cols])
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 Parquet 文件，文件可能已损坏或结构不支持。",
                hint="请确认文件为标准 Apache Parquet 列式数据文件。",
                details=str(exc),
            ) from exc

        table_name = src_path.stem or "data"
        bundle = DataBundle(
            tables={table_name: arr},
            headers={table_name: col_names},
            meta={"source_format": self.source},
        )
        ctx.report(1.0, "Parquet 读取完成")
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class ParquetWriteConverter(BaseConverter):
    id: ClassVar[str] = "data.parquet_write"
    source: ClassVar[str] = "@table"
    target: ClassVar[str] = "parquet"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:pyarrow",)
    loss_note: ClassVar[str] = "Parquet 仅保存主二维数据表"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        pa = lazy_import("pyarrow", "py:pyarrow")
        pq = lazy_import("pyarrow.parquet", "py:pyarrow")

        bundle = require_bundle(src)
        ctx.check_cancelled()
        out_path = ctx.output_path(".parquet")
        ctx.report(0.2, "正在写入 Parquet 文件")

        name, raw_arr, col_headers = primary_table_entry(bundle)
        if len(bundle.tables) > 1:
            ctx.log("warning", f"Parquet 仅导出主表 {name}")

        try:
            arr2d = to_2d_array(raw_arr)
            ncols = arr2d.shape[1]
            if col_headers is not None and len(col_headers) == ncols:
                raw_names = [str(c) for c in col_headers]
            else:
                raw_names = [f"col_{i}" for i in range(ncols)]

            used: set[str] = set()
            col_names: list[str] = []
            for raw_col in raw_names:
                cand = raw_col or "col"
                suffix = 1
                while cand in used:
                    cand = f"{raw_col}_{suffix}"
                    suffix += 1
                used.add(cand)
                col_names.append(cand)

            pa_arrays = [pa.array(arr2d[:, i]) for i in range(ncols)]
            pa_table = pa.table(pa_arrays, names=col_names)
            pq.write_table(pa_table, out_path)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 Parquet 文件失败。",
                hint="请检查主数据表维度与列数据类型。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "Parquet 写入完成")
        return Artifact.file(self.target, out_path)
