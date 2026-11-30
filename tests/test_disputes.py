from __future__ import annotations

from datetime import timedelta

import pytest
from tests.conftest import T0, make_idea
from tests.test_prior_art import ScriptedHttpClient, _empty_sources

from bering.claims import claim_idea, list_for_sale
from bering.disputes import DisputeError, file_dispute, resolve_disputes
from bering.export import ideas_for_export
from bering.models import DisputeResolution, DisputeStatus, IdeaStatus
from bering.prior_art import PriorArtChecker
from bering.store import Store


def _claimed(store: Store, title: str = "Disputed idea one") -> str:
    idea = make_idea(store, title=title, description=f"Description for {title}.")
    PriorArtChecker(store, ScriptedHttpClient(_empty_sources()), clock=lambda: T0).check(idea.id)
    claim_idea(store, idea.id, clock=lambda: T0)
    return idea.id


def test_cannot_dispute_before_claim(store: Store) -> None:
    idea = make_idea(store)
    with pytest.raises(DisputeError, match="not under an active Bering claim"):
        file_dispute(store, idea.id, url="https://example.com/work", clock=lambda: T0)


def test_dispute_pauses_sale(store: Store) -> None:
    idea_id = _claimed(store)
    list_for_sale(store, clock=lambda: T0 + timedelta(days=14))
    assert store.get_idea(idea_id).status is IdeaStatus.LISTED
    idea, dispute = file_dispute(
        store,
        idea_id,
        url="https://example.com/earlier",
        note="Started first",
        clock=lambda: T0 + timedelta(days=15),
    )
    assert idea.status is IdeaStatus.SALE_PAUSED
    assert dispute.status is DisputeStatus.OPEN
    assert ideas_for_export(store) == []
    assert list_for_sale(store, clock=lambda: T0 + timedelta(days=16)) == []


def test_rejected_dispute_can_return_to_sale(store: Store) -> None:
    idea_id = _claimed(store, title="Rejected dispute idea")
    later = T0 + timedelta(days=14)
    list_for_sale(store, clock=lambda: later)
    file_dispute(store, idea_id, url="https://example.com/a", clock=lambda: later)
    idea, resolved = resolve_disputes(store, idea_id, "rejected", clock=lambda: later)
    assert idea.status is IdeaStatus.CLAIMED_BY_BERING
    assert resolved[0].status is DisputeStatus.REJECTED
    listed = list_for_sale(store, clock=lambda: later)
    assert listed and listed[0].id == idea_id
    assert listed[0].status is IdeaStatus.LISTED


def test_upheld_releases_claim(store: Store) -> None:
    idea_id = _claimed(store, title="Released claim idea")
    list_for_sale(store, clock=lambda: T0 + timedelta(days=14))
    file_dispute(store, idea_id, url="https://example.com/b", clock=lambda: T0)
    idea, resolved = resolve_disputes(store, idea_id, "upheld", clock=lambda: T0)
    assert idea.status is IdeaStatus.CLAIM_RELEASED
    assert resolved[0].resolution is DisputeResolution.CLAIM_RELEASED
    assert store.active_claim(idea_id) is None
    assert store.list_claim_releases(idea_id)
    assert store.list_claims(idea_id)  # original claim row remains
    assert ideas_for_export(store) == []
    actions = [e.action for e in store.list_audit(idea_id)]
    assert "claim.released" in actions
    assert "dispute.resolved" in actions


def test_upheld_revenue_share_stays_for_sale(store: Store) -> None:
    idea_id = _claimed(store, title="Share idea")
    list_for_sale(store, clock=lambda: T0 + timedelta(days=14))
    file_dispute(store, idea_id, url="https://example.com/c", clock=lambda: T0)
    idea, resolved = resolve_disputes(
        store, idea_id, "upheld", revenue_share=True, clock=lambda: T0
    )
    assert idea.status is IdeaStatus.REVENUE_SHARE
    assert resolved[0].resolution is DisputeResolution.REVENUE_SHARE
    assert store.active_claim(idea_id) is not None
    for_sale = list_for_sale(store, clock=lambda: T0 + timedelta(days=14))
    assert for_sale and for_sale[0].status is IdeaStatus.REVENUE_SHARE


def test_resolve_without_open_dispute_fails(store: Store) -> None:
    idea_id = _claimed(store, title="No dispute idea")
    with pytest.raises(DisputeError, match="no open disputes"):
        resolve_disputes(store, idea_id, "upheld", clock=lambda: T0)
