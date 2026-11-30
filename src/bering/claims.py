"""Bering claim step and promotion of claimed ideas onto the sale list."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bering import BERING_CLAIMANT, DEFAULT_CLAIM_WINDOW_DAYS
from bering.models import (
    ACTIVE_CLAIM_STATUSES,
    FOR_SALE_STATUSES,
    Claim,
    ClaimRelease,
    Idea,
    IdeaStatus,
    PriorArtClass,
)
from bering.store import Store

Clock = Callable[[], datetime]


class ClaimError(ValueError):
    """Raised when a claim or list-for-sale step is not allowed."""


def _evidence_snapshot(store: Store, idea_id: str) -> list[dict]:
    snapshot = []
    for row in store.list_evidence(idea_id):
        snapshot.append(
            {
                "source": row.source,
                "url": row.url,
                "title": row.title,
                "score": row.score,
                "explanation": row.explanation,
                "fetched_at": row.fetched_at.isoformat(),
            }
        )
    return snapshot


def claim_idea(
    store: Store,
    idea_id: str,
    *,
    work_package_path: str | None = None,
    claim_window_days: int = DEFAULT_CLAIM_WINDOW_DAYS,
    claimant: str = BERING_CLAIMANT,
    clock: Clock | None = None,
) -> tuple[Idea, Claim]:
    """Record a Bering claim for an idea classified as unclaimed by prior art."""
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    idea = store.get_idea(idea_id)

    if idea.prior_art_class is None:
        raise ClaimError(f"{idea_id} has not been through a prior-art check")
    if idea.prior_art_class is not PriorArtClass.UNCLAIMED:
        raise ClaimError(
            f"{idea_id} cannot be claimed; prior-art class is {idea.prior_art_class.value}"
        )
    if idea.status in ACTIVE_CLAIM_STATUSES and store.active_claim(idea_id) is not None:
        raise ClaimError(f"{idea_id} already has an active {claimant} claim")
    if store.has_open_dispute(idea_id):
        raise ClaimError(f"{idea_id} has an open dispute")
    if work_package_path:
        path = Path(work_package_path)
        if not path.exists():
            raise ClaimError(f"work package path does not exist: {work_package_path}")
        work_package_path = str(path)

    if claim_window_days < 0:
        raise ClaimError("claim window days must be >= 0")

    snapshot = _evidence_snapshot(store, idea_id)
    recorded = store.add_claim(
        Claim(
            id=0,
            idea_id=idea.id,
            claimant=claimant,
            claimed_at=now,
            content_hash=idea.content_hash,
            evidence_snapshot=snapshot,
            work_package_path=work_package_path,
        )
    )
    ends = now + timedelta(days=claim_window_days)
    updated = replace(
        idea,
        status=IdeaStatus.CLAIMED_BY_BERING,
        claimant=claimant,
        claimed_at=now,
        work_package_path=work_package_path,
        claim_window_days=claim_window_days,
        claim_window_started_at=now,
        claim_window_ends_at=ends,
    )
    store.update_idea(updated)
    store.append_audit(
        "idea.claimed",
        {
            "claimant": claimant,
            "content_hash": idea.content_hash,
            "claimed_at": now.isoformat(),
            "evidence_snapshot": snapshot,
            "work_package_path": work_package_path,
            "claim_id": recorded.id,
            "claim_window_days": claim_window_days,
            "claim_window_ends_at": ends.isoformat(),
        },
        idea_id=idea.id,
        ts=now,
    )
    return updated, recorded


def release_claim(
    store: Store,
    idea_id: str,
    *,
    reason: str = "",
    clock: Clock | None = None,
) -> tuple[Idea, ClaimRelease]:
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    idea = store.get_idea(idea_id)
    active = store.active_claim(idea_id)
    if active is None:
        raise ClaimError(f"{idea_id} has no active claim to release")
    release = store.add_claim_release(
        ClaimRelease(
            id=0,
            claim_id=active.id,
            idea_id=idea_id,
            released_at=now,
            reason=reason,
        )
    )
    updated = replace(
        idea,
        status=IdeaStatus.CLAIM_RELEASED,
        claimant=None,
        claimed_at=None,
        work_package_path=None,
        claim_window_started_at=None,
        claim_window_ends_at=None,
        claim_window_days=None,
    )
    store.update_idea(updated)
    store.append_audit(
        "claim.released",
        {"claim_id": active.id, "reason": reason, "release_id": release.id},
        idea_id=idea_id,
        ts=now,
    )
    return updated, release


def is_eligible_for_sale(store: Store, idea: Idea, now: datetime) -> bool:
    if idea.status is IdeaStatus.REVENUE_SHARE:
        return not store.has_open_dispute(idea.id)
    if idea.status is not IdeaStatus.CLAIMED_BY_BERING:
        return False
    if idea.prior_art_class is not PriorArtClass.UNCLAIMED:
        return False
    if store.active_claim(idea.id) is None:
        return False
    if store.has_open_dispute(idea.id):
        return False
    if idea.claim_window_ends_at is None or now < idea.claim_window_ends_at:
        return False
    return True


def list_for_sale(store: Store, clock: Clock | None = None) -> list[Idea]:
    """Promote eligible claimed ideas to listed, then return every idea for sale."""
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    for idea in store.list_ideas():
        if not is_eligible_for_sale(store, idea, now):
            continue
        if idea.status is IdeaStatus.REVENUE_SHARE:
            continue
        updated = replace(idea, status=IdeaStatus.LISTED)
        store.update_idea(updated)
        store.append_audit("idea.listed", {"promoted_at": now.isoformat()}, idea_id=idea.id, ts=now)
    return [idea for idea in store.list_ideas() if idea.status in FOR_SALE_STATUSES]
