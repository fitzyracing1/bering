from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from tests.conftest import T0, make_idea
from tests.test_prior_art import ScriptedHttpClient, _empty_sources

from bering.claims import claim_idea, list_for_sale
from bering.export import export_json, export_markdown, ideas_for_export, write_export
from bering.prior_art import PriorArtChecker
from bering.store import Store


def _listed(store: Store) -> str:
    idea = make_idea(store)
    PriorArtChecker(store, ScriptedHttpClient(_empty_sources()), clock=lambda: T0).check(idea.id)
    claim_idea(store, idea.id, clock=lambda: T0)
    list_for_sale(store, clock=lambda: T0 + timedelta(days=14))
    return idea.id


def test_export_excludes_unclaimed_ideas(store: Store) -> None:
    make_idea(store)
    assert ideas_for_export(store) == []
    payload = export_json(store)
    assert payload.strip() == '{\n  "listings": []\n}'
    markdown = export_markdown(store)
    assert "No ideas are currently for sale." in markdown


def test_export_json_and_markdown_include_evidence(store: Store, tmp_path: Path) -> None:
    idea_id = _listed(store)
    payload = export_json(store)
    assert idea_id in payload
    assert "content_hash" in payload
    assert "evidence" in payload
    assert "Bering" in payload
    markdown = export_markdown(store)
    assert "Prior art" in markdown
    assert "Claimant: Bering" in markdown
    out = tmp_path / "listings.md"
    write_export(store, out, fmt="markdown")
    assert out.read_text(encoding="utf-8") == markdown


def test_export_single_unlisted_idea_fails(store: Store) -> None:
    idea = make_idea(store, title="Not listed")
    with pytest.raises(ValueError, match="not for sale"):
        export_json(store, idea_id=idea.id)
    # Review export is allowed with include_all.
    payload = export_json(store, idea_id=idea.id, include_all=True)
    assert idea.id in payload
