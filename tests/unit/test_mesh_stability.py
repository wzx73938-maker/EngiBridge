"""Test transformed AMF assemblies and invalid references."""

from pathlib import Path

import numpy as np
import pytest
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.mesh.extra_formats import AmfReadConverter
from engibridge.core.errors import EngiBridgeError


def read(tmp_path: Path, other: str):
    src = tmp_path / "部件.amf"
    verts = "".join(
        f"<vertex><coordinates><x>{x}</x><y>{y}</y><z>0</z></coordinates></vertex>"
        for x, y in [(0, 0), (2, 0), (0, 1)]
    )
    src.write_text(
        f'<amf unit="millimeter"><object id="1"><mesh><vertices>{verts}</vertices>'
        "<volume><triangle><v1>0</v1><v2>1</v2><v3>2</v3></triangle></volume></mesh></object>"
        '<constellation id="2"><instance objectid="1"><deltax>5</deltax></instance></constellation>'
        f"{other}</amf>",
        encoding="utf8",
    )
    return AmfReadConverter().convert(Artifact.file("amf", src), _TestCtx(tmp_path, "装配")).payload


def test_nested_transforms(tmp_path: Path) -> None:
    scene = read(
        tmp_path,
        '<constellation id="3"><instance objectid="2"><rz>90</rz><deltax>10</deltax></instance>'
        '<instance objectid="2"><deltay>21</deltay></instance></constellation>',
    )
    assert len(scene.to_geometry().faces) == 2
    np.testing.assert_allclose(scene.bounds, [[5, 5, 0], [10, 22, 0]], atol=1e-12)


@pytest.mark.parametrize("ref", ["bad", "3"])
def test_missing_or_cyclic_assembly(tmp_path: Path, ref: str) -> None:
    with pytest.raises(EngiBridgeError, match="AMF"):
        read(tmp_path, f'<constellation id="3"><instance objectid="{ref}"/></constellation>')
