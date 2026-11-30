from __future__ import annotations

from typing import Any

import pytest

from bering.http_client import HttpError
from bering.models import IdeaStatus, PriorArtClass
from bering.prior_art import (
    CLAIMED_THRESHOLD,
    OVERLAP_THRESHOLD,
    PriorArtChecker,
    classify_score,
    similarity_score,
)
from bering.store import Store
from tests.conftest import T0, make_idea

GITHUB_URL = "https://api.github.com/search/repositories?"
NPM_URL = "https://registry.npmjs.org/-/v1/search?"
PYPI_PREFIX = "https://pypi.org/pypi/"
ARXIV_URL = "https://export.arxiv.org/api/query?"

ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>https://arxiv.org/abs/0000.00001</id>
    <title>Completely Unrelated Cosmology Paper</title>
    <summary>A paper about distant galaxies and redshift surveys.</summary>
  </entry>
</feed>
"""

EMPTY_ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"></feed>
"""


class ScriptedHttpClient:
    def __init__(self, json_handlers: dict[str, Any] | None = None, text: str = ARXIV_XML) -> None:
        self.json_handlers = json_handlers or {}
        self.text = text
        self.calls: list[tuple[str, str]] = []

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        del headers
        self.calls.append(("json", url))
        for prefix, payload in self.json_handlers.items():
            if url.startswith(prefix):
                if isinstance(payload, Exception):
                    raise payload
                return payload
        raise AssertionError(f"unexpected JSON url: {url}")

    def get_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        del headers
        self.calls.append(("text", url))
        if url.startswith(ARXIV_URL):
            return self.text
        raise AssertionError(f"unexpected text url: {url}")


def _empty_sources() -> dict[str, Any]:
    return {
        GITHUB_URL: {"items": []},
        NPM_URL: {"objects": []},
        PYPI_PREFIX: HttpError("https://pypi.org/pypi/x/json", 404, ""),
    }


def test_classify_thresholds() -> None:
    assert classify_score(0.0) is PriorArtClass.UNCLAIMED
    assert classify_score(OVERLAP_THRESHOLD - 0.001) is PriorArtClass.UNCLAIMED
    assert classify_score(OVERLAP_THRESHOLD) is PriorArtClass.POSSIBLE_OVERLAP
    assert classify_score(CLAIMED_THRESHOLD) is PriorArtClass.CLAIMED


def test_similarity_explanation_mentions_parts() -> None:
    from bering.collector import incoming_to_idea, parse_incoming

    incoming = parse_incoming(
        {
            "title": "Garden watering planner",
            "description": "Times watering from tide tables.",
            "keywords": ["gardening", "irrigation"],
            "provenance": "bering-generated",
        }
    )
    idea = incoming_to_idea(incoming, T0)
    score, explanation = similarity_score(
        idea,
        "Garden watering planner",
        "A garden watering planner that uses irrigation notes.",
    )
    assert 0 < score <= 1
    assert "title overlap" in explanation
    assert "keywords" in explanation
    assert "weighted score" in explanation


def test_check_with_no_hits_is_unclaimed(store: Store) -> None:
    idea = make_idea(store)
    client = ScriptedHttpClient(_empty_sources(), text=EMPTY_ARXIV_XML)
    # PyPI 404s are per-name; handler prefix will catch all pypi urls.
    checker = PriorArtChecker(store, client, clock=lambda: T0)
    updated, classification, evidence = checker.check(idea.id)
    assert classification is PriorArtClass.UNCLAIMED
    assert updated.status is IdeaStatus.CHECKED
    assert updated.checked_at == T0
    assert evidence == []
    assert any(kind == "text" and url.startswith(ARXIV_URL) for kind, url in client.calls)
    assert any(url.startswith(GITHUB_URL) for _, url in client.calls)
    assert store.list_audit(idea.id)[-1].action == "idea.checked"


def test_check_saves_hits_and_can_classify_claimed(store: Store) -> None:
    idea = make_idea(
        store,
        title="Garden watering planner",
        description="Times watering from tide tables.",
        keywords=["gardening", "irrigation"],
    )
    handlers: dict[str, Any] = {
        GITHUB_URL: {
            "items": [
                {
                    "full_name": "example/garden-watering-planner",
                    "html_url": "https://github.com/example/garden-watering-planner",
                    "description": "Garden watering planner using irrigation and tide tables.",
                }
            ]
        },
        NPM_URL: {"objects": []},
        PYPI_PREFIX: HttpError("https://pypi.org/pypi/x/json", 404, ""),
    }
    client = ScriptedHttpClient(handlers)
    updated, classification, evidence = PriorArtChecker(store, client, clock=lambda: T0).check(
        idea.id
    )
    assert evidence
    assert all(row.url for row in evidence)
    assert all(row.fetched_at == T0 for row in evidence)
    stored = store.list_evidence(idea.id)
    assert stored
    assert classification in PriorArtClass
    assert updated.prior_art_class is classification


def test_pypi_hit_and_source_error_do_not_abort(store: Store) -> None:
    idea = make_idea(
        store,
        title="Unique Zzqx Idea",
        description="Something obscure.",
        keywords=["zzqx"],
    )
    handlers: dict[str, Any] = {
        GITHUB_URL: RuntimeError("github down"),
        NPM_URL: {"objects": []},
        PYPI_PREFIX: {
            "info": {
                "name": "zzqx",
                "summary": "Unrelated package",
                "package_url": "https://pypi.org/project/zzqx/",
            }
        },
    }
    client = ScriptedHttpClient(handlers)
    updated, classification, evidence = PriorArtChecker(store, client, clock=lambda: T0).check(
        idea.id
    )
    assert updated.id == idea.id
    assert classification is not None
    assert any(row.source == "pypi" for row in evidence)
    audit = store.list_audit(idea.id)[-1]
    assert "github" in audit.detail


def test_checker_never_uses_urllib(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    idea = make_idea(store)

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("urllib should not be used")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    client = ScriptedHttpClient(_empty_sources())
    PriorArtChecker(store, client, clock=lambda: T0).check(idea.id)
