"""Two-phase deterministic Dijkstra multi-hop conversion router."""

from __future__ import annotations

import hashlib
import heapq
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from engibridge.converters.base import FIDELITY_COST, FIDELITY_RANK, BaseConverter, Fidelity
from engibridge.core.formats import CATALOG, FormatCatalog
from engibridge.engines.base import EngineStatus

HOP_PENALTY: Final[float] = 0.2


@dataclass(frozen=True, slots=True)
class RouteHop:
    converter_id: str
    source: str
    target: str
    fidelity: Fidelity
    requires: tuple[str, ...]
    loss_note: str = ""


@dataclass(frozen=True, slots=True)
class Route:
    id: str
    source: str
    target: str
    hops: tuple[RouteHop, ...]
    cost: float
    fidelity: Fidelity
    available: bool
    missing_engines: tuple[str, ...]
    display_path: tuple[str, ...]
    loss_notes: tuple[str, ...]


def _route_id(source: str, hops: Sequence[RouteHop]) -> str:
    sig = "|".join([source, *(h.converter_id for h in hops)])
    return hashlib.sha1(sig.encode("utf-8")).hexdigest()[:12]


def _build_route(
    source: str,
    target: str,
    converters: Sequence[type[BaseConverter]],
    cost: float,
    available: bool,
    engines: Mapping[str, EngineStatus],
) -> Route:
    hops = tuple(
        RouteHop(
            converter_id=c.id,
            source=c.source,
            target=c.target,
            fidelity=c.fidelity,
            requires=c.requires,
            loss_note=c.loss_note,
        )
        for c in converters
    )
    worst = max(
        (h.fidelity for h in hops), key=lambda f: FIDELITY_RANK[f], default=Fidelity.LOSSLESS
    )
    missing_set: set[str] = set()
    if not available:
        for h in hops:
            for req in h.requires:
                st = engines.get(req)
                if st is None or not st.available:
                    missing_set.add(req)

    # Display path strips hidden "@" hub nodes while keeping source and visible waypoints
    visible: list[str] = [source]
    for h in hops:
        if not h.target.startswith("@") and (not visible or visible[-1] != h.target):
            visible.append(h.target)

    loss_notes: list[str] = []
    for h in hops:
        if h.loss_note and h.loss_note not in loss_notes:
            loss_notes.append(h.loss_note)

    return Route(
        id=_route_id(source, hops),
        source=source,
        target=target,
        hops=hops,
        cost=round(cost, 4),
        fidelity=worst,
        available=available,
        missing_engines=tuple(sorted(missing_set)),
        display_path=tuple(visible),
        loss_notes=tuple(loss_notes),
    )


class ConversionGraph:
    MAX_HOPS: Final[int] = 6

    def __init__(
        self,
        converters: Sequence[type[BaseConverter]],
        engines: Mapping[str, EngineStatus],
        *,
        catalog: FormatCatalog = CATALOG,
    ) -> None:
        self._engines = dict(engines)
        self._catalog = catalog
        # Sort deterministically by converter id regardless of input order
        ordered = sorted(converters, key=lambda c: c.id)
        self._all_edges: dict[str, list[type[BaseConverter]]] = {}
        self._avail_edges: dict[str, list[type[BaseConverter]]] = {}
        for conv in ordered:
            self._all_edges.setdefault(conv.source, []).append(conv)
            if self._is_edge_available(conv):
                self._avail_edges.setdefault(conv.source, []).append(conv)

    def _is_edge_available(self, conv: type[BaseConverter]) -> bool:
        for req in conv.requires:
            st = self._engines.get(req)
            if st is None or not st.available:
                return False
        return True

    def _dijkstra(
        self,
        source: str,
        adjacency: Mapping[str, Sequence[type[BaseConverter]]],
    ) -> dict[str, tuple[float, tuple[type[BaseConverter], ...]]]:
        # Key tuple: (cost, hop_count, lex_converter_ids, node, path)
        heap: list[tuple[float, int, tuple[str, ...], str, tuple[type[BaseConverter], ...]]] = [
            (0.0, 0, (), source, ())
        ]
        # Track best (cost, lex_ids) per (node, hop_count) so MAX_HOPS never hides valid routes
        best_state: dict[tuple[str, int], tuple[float, tuple[str, ...]]] = {(source, 0): (0.0, ())}
        best_node: dict[
            str, tuple[float, int, tuple[str, ...], tuple[type[BaseConverter], ...]]
        ] = {}

        while heap:
            cost, hop_cnt, lex_ids, node, path = heapq.heappop(heap)
            prev_best = best_state.get((node, hop_cnt))
            if prev_best is not None and (cost, lex_ids) > prev_best:
                continue

            if node != source:
                existing = best_node.get(node)
                if existing is None or (cost, hop_cnt, lex_ids) < (
                    existing[0],
                    existing[1],
                    existing[2],
                ):
                    best_node[node] = (cost, hop_cnt, lex_ids, path)

            if hop_cnt >= self.MAX_HOPS:
                continue

            for conv in adjacency.get(node, ()):
                nxt = conv.target
                # Only a complete PDF can bridge document conversions. A raster, a
                # textual extract or a drawing hub cannot represent the original pages.
                if (
                    path
                    and (conv.id.startswith("documents.") or path[0].id.startswith("documents."))
                    and not (
                        node == "pdf"
                        and len(path) == 1
                        and (
                            (source in {"docx", "txt"} and nxt in {"png", "jpg", "tiff"})
                            or (source in {"png", "jpg", "tiff"} and nxt == "docx")
                        )
                    )
                ):
                    continue
                # Never substitute thresholded silhouettes for full-colour document routes.
                if (conv.id.endswith("_trace") and path) or (
                    path
                    and path[0].id.endswith("_trace")
                    and (node != "@drawing" or nxt not in {"dxf", "svg"})
                ):
                    continue
                if source == "pdf" and node == "@drawing" and nxt == "png":
                    continue
                # The generic triangle bridge has no volume cells for a 3D SU2 domain.
                if nxt == "su2" and node == "@mesh" and any(h.source == "@trimesh" for h in path):
                    continue
                # Avoid cycles through already visited nodes
                if nxt == source or any(c.target == nxt for c in path):
                    continue
                edge_weight = FIDELITY_COST[conv.fidelity] + conv.cost_bias + HOP_PENALTY
                new_cost = cost + edge_weight
                new_hops = hop_cnt + 1
                new_lex = (*lex_ids, conv.id)
                cur = best_state.get((nxt, new_hops))
                if cur is None or (new_cost, new_lex) < cur:
                    best_state[(nxt, new_hops)] = (new_cost, new_lex)
                    heapq.heappush(heap, (new_cost, new_hops, new_lex, nxt, (*path, conv)))

        return {node: (v[0], v[3]) for node, v in best_node.items()}

    def routes_from(self, source: str) -> list[Route]:
        if not self._catalog.contains(source):
            return []

        avail_paths = self._dijkstra(source, self._avail_edges)
        all_paths = self._dijkstra(source, self._all_edges)

        routes: list[Route] = []
        for target, (cost, convs) in avail_paths.items():
            if target == source or target.startswith("@"):
                continue
            routes.append(_build_route(source, target, convs, cost, True, self._engines))

        for target, (cost, convs) in all_paths.items():
            if target == source or target.startswith("@") or target in avail_paths:
                continue
            routes.append(_build_route(source, target, convs, cost, False, self._engines))

        routes.sort(key=lambda r: (not r.available, r.cost, len(r.hops), r.target))
        return routes

    def find_route(self, source: str, target: str) -> Route | None:
        for route in self.routes_from(source):
            if route.target == target:
                return route
        return None

    def route_by_id(self, source: str, route_id: str) -> Route | None:
        for route in self.routes_from(source):
            if route.id == route_id:
                return route
        return None
