"""Pluggable idea generators. Ships a deterministic offline stub."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from bering.models import IncomingIdea, Provenance

STUB_CATALOG: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "Tide-aware garden watering planner",
        "A planner that times garden watering from published tide and evapotranspiration tables.",
        ("gardening", "irrigation", "scheduling"),
    ),
    (
        "Neighborhood tool library booking ledger",
        "A shared ledger for booking and returning hand tools in a neighborhood tool library.",
        ("sharing", "inventory", "community"),
    ),
    (
        "Workshop offcut matching board",
        "A board that matches leftover lumber offcuts to nearby makers who need that size.",
        ("woodworking", "reuse", "materials"),
    ),
    (
        "Classroom leftover-lab kit tracker",
        "A tracker for leftover science-lab kits so teachers can reuse unopened consumables.",
        ("education", "inventory", "science"),
    ),
    (
        "Trail-head parking overflow text board",
        "A trail-head board that publishes overflow parking options from ranger notices.",
        ("outdoors", "parking", "notices"),
    ),
)


class IdeaGenerator(Protocol):
    def generate(self, n: int) -> list[IncomingIdea]:
        """Return n ideas with bering-generated provenance."""


@dataclass
class OfflineStubGenerator:
    """Deterministic generator that never calls a network or a live model."""

    seed: int = 0
    name: str = "offline-stub"

    def generate(self, n: int) -> list[IncomingIdea]:
        if n < 0:
            raise ValueError("n must be >= 0")
        ideas: list[IncomingIdea] = []
        for index in range(n):
            if index < len(STUB_CATALOG):
                title, description, keywords = STUB_CATALOG[index]
                if self.seed:
                    title = f"{title} (seed {self.seed})"
            else:
                title = f"Deterministic stub idea {index:04d} seed {self.seed}"
                description = (
                    f"Offline stub idea {index} produced by {self.name} with seed {self.seed}."
                )
                keywords = ("stub", "generated", f"seed-{self.seed}")
            ideas.append(
                IncomingIdea(
                    title=title,
                    description=description,
                    keywords=list(keywords),
                    provenance=Provenance.BERING_GENERATED,
                    provenance_detail=f"generator={self.name}; seed={self.seed}; index={index}",
                )
            )
        return ideas
