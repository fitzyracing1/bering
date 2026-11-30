from __future__ import annotations

from pathlib import Path

import pytest
from tests.conftest import T0, make_idea

from bering.collector import (
    ProvenanceError,
    content_hash,
    ingest_file,
    parse_incoming,
)
from bering.generator import OfflineStubGenerator
from bering.models import IdeaStatus, Provenance
from bering.store import DuplicateIdeaError, Store


def test_parse_rejects_missing_provenance() -> None:
    with pytest.raises(ProvenanceError, match="missing provenance"):
        parse_incoming({"title": "A", "description": "B"})


def test_parse_rejects_unknown_provenance() -> None:
    with pytest.raises(ProvenanceError, match="invalid provenance"):
        parse_incoming({"title": "A", "description": "B", "provenance": "scraped"})


def test_parse_rejects_opt_in_without_consent() -> None:
    with pytest.raises(ProvenanceError, match="consent_assigned"):
        parse_incoming(
            {
                "title": "A",
                "description": "B",
                "provenance": "opt-in-assigned",
                "consent_assigned": False,
            }
        )


def test_parse_accepts_opt_in_with_consent() -> None:
    incoming = parse_incoming(
        {
            "title": "Assigned idea",
            "description": "Details.",
            "keywords": "alpha, beta",
            "provenance": "opt-in-assigned",
            "consent_assigned": True,
            "submitter": "Ada",
        }
    )
    assert incoming.provenance is Provenance.OPT_IN_ASSIGNED
    assert incoming.keywords == ["alpha", "beta"]
    assert "consent_assigned=true" in incoming.provenance_detail
    assert "submitter=Ada" in incoming.provenance_detail


def test_collect_stores_hash_and_rejects_duplicates(store: Store) -> None:
    idea = make_idea(store)
    assert idea.status is IdeaStatus.COLLECTED
    assert idea.id.startswith("b_")
    assert idea.content_hash == content_hash(idea.title, idea.description, idea.keywords)
    with pytest.raises(DuplicateIdeaError):
        make_idea(store)
    assert len(store.list_ideas()) == 1
    assert store.list_audit(idea.id)[0].action == "idea.collected"


def test_ingest_json_and_yaml(store: Store, tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    json_ideas = ingest_file(store, root / "examples" / "ideas.json", clock=lambda: T0)
    assert len(json_ideas) == 2
    assert {i.provenance for i in json_ideas} == {
        Provenance.BERING_GENERATED,
        Provenance.OPT_IN_ASSIGNED,
    }
    yaml_ideas = ingest_file(store, root / "examples" / "ideas.yaml", clock=lambda: T0)
    assert len(yaml_ideas) == 2


def test_ingest_rejects_file_without_provenance(store: Store, tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text('[{"title": "X", "description": "Y"}]', encoding="utf-8")
    with pytest.raises(ProvenanceError):
        ingest_file(store, path, clock=lambda: T0)


def test_generator_is_deterministic() -> None:
    first = OfflineStubGenerator(seed=7).generate(8)
    second = OfflineStubGenerator(seed=7).generate(8)
    assert [i.title for i in first] == [i.title for i in second]
    assert all(i.provenance is Provenance.BERING_GENERATED for i in first)
    other = OfflineStubGenerator(seed=8).generate(8)
    assert [i.title for i in first] != [i.title for i in other]
    assert len(first) == 8
