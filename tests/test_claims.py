from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from bering.claims import ClaimError, claim_idea, is_eligible_for_sale, list_for_sale
from bering.models import IdeaStatus, PriorArtClass
from bering.prior_art import PriorArtChecker
from bering.store import Store
from tests.conftest import T0, make_idea
from tests.test_prior_art import ScriptedHttpClient, _empty_sources


def _mark_unclaimed(store: Store, idea_id: str) -> None:
    PriorArtChecker(store, ScriptedHttpClient(_empty_sources()), clock=lambda: T0).check(idea_id)


def _mark_class(store: Store, idea_id: str, classification: PriorArtClass) -> None:
    idea = store.get_idea(idea_id)
    from dataclasses import replace

    store.update_idea(
        replace(idea, status=IdeaStatus.CHECKED, prior_art_class=classification, checked_at=T0)
    )


def test_cannot_claim_before_check(store: Store) -> None:
    idea = make_idea(store)
    with pytest.raises(ClaimError, match="prior-art"):
        claim_idea(store, idea.id, clock=lambda: T0)


def test_cannot_claim_if_not_unclaimed(store: Store) -> None:
    idea = make_idea(store)
    _mark_class(store, idea.id, PriorArtClass.POSSIBLE_OVERLAP)
    with pytest.raises(ClaimError, match="possible-overlap"):
        claim_idea(store, idea.id, clock=lambda: T0)
    _mark_class(store, idea.id, PriorArtClass.CLAIMED)
    with pytest.raises(ClaimError, match="claimed"):
        claim_idea(store, idea.id, clock=lambda: T0)


def test_claim_records_snapshot_and_audit(store: Store, tmp_path: Path) -> None:
    idea = make_idea(store)
    _mark_unclaimed(store, idea.id)
    work = tmp_path / "spec.md"
    work.write_text("# spec\n", encoding="utf-8")
    updated, claim = claim_idea(
        store, idea.id, work_package_path=str(work), claim_window_days=14, clock=lambda: T0
    )
    assert updated.status is IdeaStatus.CLAIMED_BY_BERING
    assert updated.claimant == "Bering"
    assert updated.claimed_at == T0
    assert updated.claim_window_ends_at == T0 + timedelta(days=14)
    assert claim.claimant == "Bering"
    assert claim.content_hash == idea.content_hash
    assert claim.work_package_path == str(work)
    assert store.active_claim(idea.id) is not None
    audit = [e for e in store.list_audit(idea.id) if e.action == "idea.claimed"]
    assert audit
    assert "Bering" in audit[0].detail
    assert idea.content_hash in audit[0].detail
    with pytest.raises(ClaimError, match="already has an active"):
        claim_idea(store, idea.id, clock=lambda: T0)


def test_claim_rejects_missing_work_package(store: Store, tmp_path: Path) -> None:
    idea = make_idea(store)
    _mark_unclaimed(store, idea.id)
    missing = tmp_path / "nope.md"
    with pytest.raises(ClaimError, match="does not exist"):
        claim_idea(store, idea.id, work_package_path=str(missing), clock=lambda: T0)


def test_list_for_sale_requires_claim_and_window(store: Store) -> None:
    idea = make_idea(store)
    _mark_unclaimed(store, idea.id)
    assert list_for_sale(store, clock=lambda: T0) == []
    claim_idea(store, idea.id, clock=lambda: T0)
    # Still inside the 14-day window.
    assert list_for_sale(store, clock=lambda: T0 + timedelta(days=13)) == []
    assert store.get_idea(idea.id).status is IdeaStatus.CLAIMED_BY_BERING
    listed = list_for_sale(store, clock=lambda: T0 + timedelta(days=14))
    assert len(listed) == 1
    assert listed[0].status is IdeaStatus.LISTED
    assert listed[0].id == idea.id


def test_unclaimed_but_not_claimed_by_bering_is_not_for_sale(store: Store) -> None:
    idea = make_idea(store)
    _mark_unclaimed(store, idea.id)
    later = T0 + timedelta(days=30)
    assert not is_eligible_for_sale(store, store.get_idea(idea.id), later)
    assert list_for_sale(store, clock=lambda: later) == []
