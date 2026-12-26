"""High-depth grayscale conversion tests using actual embedded and rendered pixels."""

from pathlib import Path

import numpy as np
import pymupdf as pdf
import pytest
from PIL import Image
from test_documents import convert


def _bands() -> np.ndarray:
    return np.tile(
        np.repeat(np.array([0, 16384, 32768, 49152, 65535], dtype=np.uint16), 16), (16, 1)
    )


@pytest.mark.parametrize("ext", ["png", "tiff"])
@pytest.mark.parametrize("target", ["jpg", "pdf"])
def test_gray16_intensity_range(tmp_path: Path, ext: str, target: str) -> None:
    src = tmp_path / f"灰阶.{ext}"
    Image.fromarray(_bands()).save(src, dpi=(72, 72))
    out = convert(src, target)
    if target == "jpg":
        with Image.open(out) as jpg:
            values = np.asarray(jpg.convert("L"))
    else:
        with pdf.open(out) as doc:
            pix = doc[0].get_pixmap()
            values = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)[:, :, 0]
    np.testing.assert_allclose(values[8, 8::16], [0, 64, 128, 191, 255], atol=1)


def test_gray16_transparency_compared_before_reduction(tmp_path: Path) -> None:
    src = tmp_path / "透明灰阶.png"
    raw = _bands()
    raw[:, :16] = 16383
    Image.fromarray(raw).save(src, transparency=16384)
    with Image.open(convert(src, "tiff")) as tif:
        assert tif.convert("RGBA").getpixel((8, 8)) == (64, 64, 64, 255)
        assert tif.convert("RGBA").getpixel((24, 8))[3] == 0


def test_opaque_gray16_tiff_png_preserves_all_samples(tmp_path: Path) -> None:
    src = tmp_path / "无损.tiff"
    raw = np.arange(65536, dtype=np.uint16).reshape(256, 256)
    Image.fromarray(raw).save(src)
    with Image.open(convert(convert(src, "png"), "tiff")) as result:
        np.testing.assert_array_equal(np.asarray(result), raw)
