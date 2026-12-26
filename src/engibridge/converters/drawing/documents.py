"""Local page rendering and document conversions. No vector hub on these routes."""

from __future__ import annotations

import importlib
import math
from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import Any, ClassVar

from engibridge.converters.base import (
    Artifact,
    BaseConverter,
    ConversionContext,
    Fidelity,
    Isolation,
)
from engibridge.converters.drawing import word
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _source(src: Artifact) -> Path:
    if not src.path or not src.path.is_file():
        raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "找不到源文档。")
    return src.path


@contextmanager
def _open_pdf(src: Artifact) -> Iterator[Any]:
    pdf = importlib.import_module("pymupdf")
    path = _source(src)
    try:
        with pdf.open(path) as doc:
            if doc.needs_pass:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, "文档已加密，请先提供已解锁的副本。"
                )
            if not doc.is_pdf or not len(doc):
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "文件没有有效的 PDF 页面。")
            yield doc
    except EngiBridgeError:
        raise
    except Exception as exc:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "无法读取或导出 PDF，请检查文件和磁盘空间。",
            details=str(exc),
        ) from exc


def _render(page: Any, dpi: int) -> Any:
    w, h = page.rect.width, page.rect.height
    if math.ceil(w * dpi / 72) * math.ceil(h * dpi / 72) > 55_000_000:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"第 {page.number + 1} 页在 {dpi} DPI 下超过 5500 万像素，请降低分辨率或缩小页面。",
        )
    return page.get_pixmap(dpi=dpi, alpha=False)


class _PdfImage(BaseConverter):
    source: ClassVar[str] = "pdf"
    requires: ClassVar[tuple[str, ...]] = ("py:fitz",)
    fidelity: ClassVar[Fidelity] = Fidelity.RASTERIZE
    loss_note: ClassVar[str] = "每页输出一张图片，文字和矢量图形将栅格化。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        dpi = ctx.options.get("dpi", 300)
        if not isinstance(dpi, int) or dpi not in (150, 300, 600):
            raise EngiBridgeError(ErrorCode.INVALID_REQUEST, "分辨率须为 150、300 或 600 DPI。")
        paths = []
        base = ctx.output_path(f".{self.target}")
        with _open_pdf(src) as doc:
            for i, page in enumerate(doc, 1):
                ctx.check_cancelled()
                ctx.report((i - 1) / len(doc), f"渲染第 {i}/{len(doc)} 页 · {dpi} DPI")
                dest = (
                    base if len(doc) == 1 else base.with_name(f"{base.stem}_{i:04d}{base.suffix}")
                )
                pix = _render(page, dpi)
                if self.target == "tiff":
                    pix.pil_save(
                        str(dest), format="TIFF", compression="tiff_deflate", dpi=(dpi, dpi)
                    )
                else:
                    pix.save(str(dest), jpg_quality=95)
                paths.append(dest)
                del pix
        return Artifact.file(self.target, paths[0], extra_files=tuple(paths[1:]))


@register
class PdfPng(_PdfImage):
    id: ClassVar[str] = "documents.pdf_png"
    target: ClassVar[str] = "png"


@register
class PdfJpeg(_PdfImage):
    id: ClassVar[str] = "documents.pdf_jpg"
    target: ClassVar[str] = "jpg"
    loss_note: ClassVar[str] = "逐页栅格化为 JPEG，细线和文字边缘可能受压缩影响。"


@register
class PdfTiff(_PdfImage):
    id: ClassVar[str] = "documents.pdf_tiff"
    target: ClassVar[str] = "tiff"


def _display_frame(frame: Any) -> Any:
    """Reduce 16-bit gray only for 8-bit targets. Test transparency before rounding."""
    if not frame.mode.startswith("I;16"):
        return frame
    from PIL import Image

    np = importlib.import_module("numpy")
    samples = np.asarray(frame)
    gray = Image.fromarray(((samples.astype(np.uint32) + 128) // 257).astype(np.uint8))
    if "transparency" in frame.info:
        gray.putalpha(
            Image.fromarray(
                np.where(samples == frame.info["transparency"], 0, 255).astype(np.uint8)
            )
        )
    return gray


class _ImagePdf(BaseConverter):
    target: ClassVar[str] = "pdf"
    requires: ClassVar[tuple[str, ...]] = ("py:fitz",)
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "按图片分辨率分页，转换为 RGB，部分相机与色彩元数据不保留。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        from PIL import Image, ImageOps

        pdf = importlib.import_module("pymupdf")
        out = ctx.output_path(".pdf")
        path = _source(src)
        try:
            with pdf.open() as doc, Image.open(path) as image:
                frames = getattr(image, "n_frames", 1)
                for i in range(frames):
                    ctx.check_cancelled()
                    image.seek(i)
                    if image.width * image.height > 55_000_000:
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED, "单张图片超过 5500 万像素。"
                        )
                    dx, dy = image.info.get("dpi", (96, 96))
                    if image.getexif().get(274, 1) in (5, 6, 7, 8):
                        dx, dy = dy, dx
                    frame = _display_frame(ImageOps.exif_transpose(image))
                    w, h = (
                        n * 72 / float(d) if 10 <= d <= 9600 else n * 72 / 96
                        for n, d in zip(frame.size, (dx, dy), strict=True)
                    )
                    page = doc.new_page(width=w, height=h)
                    buf = BytesIO()
                    alpha = "A" in frame.getbands() or "transparency" in frame.info
                    frame.convert("RGBA" if alpha else "RGB").save(buf, "PNG")
                    page.insert_image(page.rect, stream=buf.getvalue(), keep_proportion=False)
                    ctx.report((i + 1) / frames, f"已嵌入第 {i + 1}/{frames} 页")
                doc.save(out, deflate=True)
        except EngiBridgeError:
            raise
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "图片损坏或无法写入 PDF。", details=str(exc)
            ) from exc
        return Artifact.file(self.target, out)


@register
class PngPdf(_ImagePdf):
    id: ClassVar[str] = "documents.png_pdf"
    source: ClassVar[str] = "png"


@register
class JpegPdf(_ImagePdf):
    id: ClassVar[str] = "documents.jpg_pdf"
    source: ClassVar[str] = "jpg"


@register
class TiffPdf(_ImagePdf):
    id: ClassVar[str] = "documents.tiff_pdf"
    source: ClassVar[str] = "tiff"


@register
class PdfWord(BaseConverter):
    id: ClassVar[str] = "documents.pdf_docx"
    source: ClassVar[str] = "pdf"
    target: ClassVar[str] = "docx"
    requires: ClassVar[tuple[str, ...]] = ("py:fitz",)
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    loss_note: ClassVar[str] = "正文排版可能变化，保版页为整页图片，无法直接编辑文字。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        mode = ctx.options.get("docx_mode", "smart")
        if mode not in ("smart", "layout"):
            raise EngiBridgeError(ErrorCode.INVALID_REQUEST, "未知的 Word 转换模式。")
        out = ctx.output_path(".docx")
        with _open_pdf(src) as doc, word.writer(out) as writer:
            for i, page in enumerate(doc, 1):
                ctx.check_cancelled()
                ctx.report((i - 1) / len(doc), f"转换 Word 第 {i}/{len(doc)} 页")
                lines = word.editable_lines(page) if mode == "smart" else []
                image = None if lines else _render(page, 300).tobytes("png")
                writer.add_page(page.rect.width, page.rect.height, lines, image, i == len(doc))
                if image:
                    ctx.log("info", f"第 {i} 页以整页图片保版。")
        return Artifact.file(self.target, out)


@register
class PdfText(BaseConverter):
    id: ClassVar[str] = "documents.pdf_txt"
    source: ClassVar[str] = "pdf"
    target: ClassVar[str] = "txt"
    requires: ClassVar[tuple[str, ...]] = ("py:fitz",)
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    cost_bias: ClassVar[float] = 1
    loss_note: ClassVar[str] = "仅保留文字层，图片、批注、表格布局和字体不保留。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        out = ctx.output_path(".txt")
        with _open_pdf(src) as doc, out.open("w", encoding="utf-8-sig") as stream:
            for i, page in enumerate(doc, 1):
                ctx.check_cancelled()
                text = word.pdf_text(page)
                if not text.strip() or not word.valid_text(text):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        f"第 {i} 页没有可靠文字层，请改用 Word 保版或 PNG。",
                    )
                stream.write(("\f" if i > 1 else "") + text)
        return Artifact.file(self.target, out)


@register
class TextWord(BaseConverter):
    id: ClassVar[str] = "documents.txt_docx"
    source: ClassVar[str] = "txt"
    target: ClassVar[str] = "docx"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        text = word.read_text(_source(src))
        out = ctx.output_path(".docx")
        with word.writer(out) as writer:
            writer.add_text(text)
        return Artifact.file(self.target, out)


@register
class TextPdf(BaseConverter):
    id: ClassVar[str] = "documents.txt_pdf"
    source: ClassVar[str] = "txt"
    target: ClassVar[str] = "pdf"
    requires: ClassVar[tuple[str, ...]] = ("py:fitz",)
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "以 A4 分页，换行位置可能改变。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        docx = TextWord().convert(src, ctx)
        return WordPdf().convert(docx, ctx)


@register
class WordText(BaseConverter):
    id: ClassVar[str] = "documents.docx_txt"
    source: ClassVar[str] = "docx"
    target: ClassVar[str] = "txt"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    loss_note: ClassVar[str] = "提取正文和表格文字，不含图像、页眉及页脚。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        out = ctx.output_path(".txt")
        word.export(_source(src), out, ctx)
        return Artifact.file(self.target, out)


@register
class WordPdf(BaseConverter):
    id: ClassVar[str] = "documents.docx_pdf"
    source: ClassVar[str] = "docx"
    target: ClassVar[str] = "pdf"
    requires: ClassVar[tuple[str, ...]] = ("py:fitz",)
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = (
        "内置引擎重排正文、表格和图片，复杂排版、页眉页脚及域可能变化或缺失。"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        out = ctx.output_path(".pdf")
        word.export(_source(src), out, ctx)
        return Artifact.file(self.target, out)


@register
class NativeWordPdf(WordPdf):
    id: ClassVar[str] = "documents.word_pdf"
    requires: ClassVar[tuple[str, ...]] = ("app:word",)
    isolation: ClassVar[Isolation] = Isolation.COM
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "使用本机 Word 排版，PDF 不保留文档编辑结构。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        path = _source(src)
        out = ctx.output_path(".pdf")
        ctx.check_cancelled()
        try:
            word.native_export(path, out)
        except Exception as exc:
            raise EngiBridgeError(
                ErrorCode.ENGINE_FAILED, "Word 原生导出不可用。", details=str(exc)
            ) from exc
        return Artifact.file(self.target, out)


class _ImageConvert(BaseConverter):
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "逐帧导出，保留像素尺寸，部分元数据和色彩信息可能变化。"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        from PIL import Image, ImageOps

        paths = []
        base = ctx.output_path(f".{self.target}")
        try:
            with Image.open(_source(src)) as image:
                count = getattr(image, "n_frames", 1)
                for i in range(count):
                    ctx.check_cancelled()
                    image.seek(i)
                    if image.width * image.height > 55_000_000:
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED, "单张图片超过 5500 万像素。"
                        )
                    dest = (
                        base
                        if count == 1
                        else base.with_name(f"{base.stem}_{i + 1:04d}{base.suffix}")
                    )
                    frame = ImageOps.exif_transpose(image)
                    opts: dict[str, Any] = {}
                    if "dpi" in frame.info:
                        opts["dpi"] = tuple(map(float, frame.info["dpi"]))
                    if self.target == "jpg":
                        rgba = _display_frame(frame).convert("RGBA")
                        frame = Image.new("RGB", frame.size, "white")
                        frame.paste(rgba, mask=rgba.getchannel("A"))
                        opts.update(quality=95, subsampling=0)
                    elif self.target == "tiff":
                        if "transparency" in frame.info:
                            frame = _display_frame(frame).convert("RGBA")
                        opts["compression"] = "tiff_deflate"
                    elif frame.mode == "CMYK":
                        frame = frame.convert("RGB")
                    frame.save(dest, **opts)
                    paths.append(dest)
                    ctx.report((i + 1) / count, f"导出图片 {i + 1}/{count}")
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "图片损坏或当前色彩模式不支持导出。", details=str(exc)
            ) from exc
        return Artifact.file(self.target, paths[0], extra_files=tuple(paths[1:]))


@register
class PngJpg(_ImageConvert):
    id: ClassVar[str] = "documents.png_jpg"
    source: ClassVar[str] = "png"
    target: ClassVar[str] = "jpg"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = "JPEG 使用有损压缩，透明区域将合成白色背景。"


@register
class PngTiff(_ImageConvert):
    id: ClassVar[str] = "documents.png_tiff"
    source: ClassVar[str] = "png"
    target: ClassVar[str] = "tiff"


@register
class JpgPng(_ImageConvert):
    id: ClassVar[str] = "documents.jpg_png"
    source: ClassVar[str] = "jpg"
    target: ClassVar[str] = "png"


@register
class JpgTiff(_ImageConvert):
    id: ClassVar[str] = "documents.jpg_tiff"
    source: ClassVar[str] = "jpg"
    target: ClassVar[str] = "tiff"


@register
class TiffPng(_ImageConvert):
    id: ClassVar[str] = "documents.tiff_png"
    source: ClassVar[str] = "tiff"
    target: ClassVar[str] = "png"


@register
class TiffJpg(_ImageConvert):
    id: ClassVar[str] = "documents.tiff_jpg"
    source: ClassVar[str] = "tiff"
    target: ClassVar[str] = "jpg"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = "JPEG 使用有损压缩，透明区域将合成白色背景。"
