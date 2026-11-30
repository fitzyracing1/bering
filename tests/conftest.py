"""Shared fixtures. Network access is blocked for the whole test suite."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

import pytest

from bering.collector import collect_idea, parse_incoming
from bering.models import Idea
from bering.store import Store

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("tests must not open a network connection")

    monkeypatch.setattr("urllib.request.urlopen", fail)
    monkeypatch.setattr("http.client.HTTPConnection.connect", fail)
    monkeypatch.setattr("http.client.HTTPSConnection.connect", fail)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    db = Store(tmp_path / "bering.sqlite")
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def clock() -> callable:
    return lambda: T0


def make_idea(
    store: Store,
    title: str = "Tide-aware garden watering planner",
    description: str = "A planner that times garden watering from published tide tables.",
    keywords: list[str] | None = None,
    provenance: str = "bering-generated",
    consent_assigned: bool | None = None,
    created_at: datetime = T0,
) -> Idea:
    record = {
        "title": title,
        "description": description,
        "keywords": keywords or ["gardening", "irrigation", "scheduling"],
        "provenance": provenance,
    }
    if consent_assigned is not None:
        record["consent_assigned"] = consent_assigned
    if provenance == "opt-in-assigned" and consent_assigned is None:
        record["consent_assigned"] = True
    incoming = parse_incoming(record)
    return collect_idea(store, incoming, clock=lambda: created_at)
