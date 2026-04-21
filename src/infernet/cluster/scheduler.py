from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass

from infernet.cluster.registry import NodeEntry, NodeRegistry

log = logging.getLogger("infernet.scheduler")


class NoCandidateError(RuntimeError):
    """Raised when no registered node can serve the requested model."""


@dataclass(frozen=True, slots=True)
class Placement:
    entry: NodeEntry


class Scheduler:
    """Picks which worker serves a given request.

    M3 policy: pick any node whose `last_status.loaded_model` matches the request
    model. Tie-break by fewest active requests, then by most available RAM. No
    auto-loading, no eviction, no topology awareness yet.
    """

    def __init__(self, registry: NodeRegistry) -> None:
        self._registry = registry

    def candidates_for(self, model_id: str) -> list[NodeEntry]:
        return [
            n
            for n in self._registry.nodes
            if n.last_status is not None and n.last_status.loaded_model == model_id
        ]

    def available_models(self) -> list[str]:
        seen: dict[str, None] = {}
        for n in self._registry.nodes:
            if n.last_status is not None and n.last_status.loaded_model:
                seen.setdefault(n.last_status.loaded_model)
        return list(seen)

    def pick(self, model_id: str) -> Placement:
        candidates = self.candidates_for(model_id)
        if not candidates:
            raise NoCandidateError(
                f"no node is serving {model_id!r}; available: {self.available_models()}"
            )
        candidates.sort(
            key=lambda n: (
                n.active_requests,
                -(n.last_status.available_ram_gb if n.last_status else 0.0),
            )
        )
        pick = candidates[0]
        log.debug(
            "picked node_id=%s for %s (active=%d, ram=%.1f)",
            pick.node_id,
            model_id,
            pick.active_requests,
            pick.last_status.available_ram_gb if pick.last_status else -1,
        )
        return Placement(entry=pick)

    @contextmanager
    def lease(self, placement: Placement):
        """Increments active_requests for the chosen node for the duration of a request."""
        entry = placement.entry
        entry.active_requests += 1
        try:
            yield entry
        finally:
            entry.active_requests = max(0, entry.active_requests - 1)
