"""Plugin registration decorator and lazy package discovery."""

from __future__ import annotations

import importlib
import pkgutil
import sys
from collections.abc import Sequence

from engibridge.converters.base import BaseConverter, Fidelity
from engibridge.core.formats import CATALOG

_REGISTERED_REAL: dict[str, type[BaseConverter]] = {}
_REGISTERED_MOCK: dict[str, type[BaseConverter]] = {}


def _validate_converter(cls: type[BaseConverter]) -> None:
    if not getattr(cls, "id", ""):
        raise ValueError(f"Converter {cls.__name__} must define non-empty id")
    if not CATALOG.contains(cls.source):
        raise ValueError(f"Converter {cls.id} has unknown source format: {cls.source}")
    if not CATALOG.contains(cls.target):
        raise ValueError(f"Converter {cls.id} has unknown target format: {cls.target}")
    if cls.fidelity == Fidelity.LOSSLESS and cls.loss_note.strip():
        raise ValueError(f"Lossless converter {cls.id} must have empty loss_note")
    if cls.fidelity != Fidelity.LOSSLESS and not cls.loss_note.strip():
        raise ValueError(
            f"Lossy converter {cls.id} ({cls.fidelity}) must provide Chinese loss_note"
        )


def register(cls: type[BaseConverter]) -> type[BaseConverter]:
    """Class decorator registering a BaseConverter subclass."""
    _validate_converter(cls)
    is_mock = ".converters.mock" in cls.__module__
    bucket = _REGISTERED_MOCK if is_mock else _REGISTERED_REAL
    existing = bucket.get(cls.id)
    if existing is not None and existing is not cls:
        raise ValueError(f"Duplicate converter id: {cls.id}")
    bucket[cls.id] = cls
    return cls


class ConverterRegistry:
    """Immutable view of discovered converter classes."""

    def __init__(self, converters: Sequence[type[BaseConverter]]) -> None:
        self._by_id: dict[str, type[BaseConverter]] = {c.id: c for c in converters}

    @classmethod
    def discover(
        cls,
        package: str = "engibridge.converters",
        *,
        mock: bool = False,
    ) -> ConverterRegistry:
        pkg = importlib.import_module(package)
        prefix = f"{package}."
        candidates: set[str] = set()

        pkg_paths = getattr(pkg, "__path__", None)
        if pkg_paths is not None:
            for mod_info in pkgutil.walk_packages(pkg_paths, prefix=prefix):
                candidates.add(mod_info.name)

        # PyInstaller frozen bundles store modules in PyiFrozenImporter.toc rather than filesystem
        if getattr(sys, "frozen", False):
            for finder in sys.meta_path:
                toc = getattr(finder, "toc", None)
                if isinstance(toc, (set, frozenset)):
                    for mod_name in toc:
                        if isinstance(mod_name, str) and mod_name.startswith(prefix):
                            candidates.add(mod_name)

        for name in sorted(candidates):
            is_mock_mod = name == f"{package}.mock" or name.startswith(f"{package}.mock.")
            if mock and not is_mock_mod:
                continue
            if not mock and is_mock_mod:
                continue
            importlib.import_module(name)
        bucket = _REGISTERED_MOCK if mock else _REGISTERED_REAL
        ordered = [bucket[k] for k in sorted(bucket)]
        return cls(ordered)

    def all(self) -> tuple[type[BaseConverter], ...]:
        return tuple(self._by_id.values())

    def get(self, converter_id: str) -> type[BaseConverter]:
        try:
            return self._by_id[converter_id]
        except KeyError as exc:
            raise KeyError(f"Unknown converter id: {converter_id}") from exc
