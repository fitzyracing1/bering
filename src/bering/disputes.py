"""Dispute filing and resolution against claimed ideas."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone

from bering.claims import release_claim
from bering.models import (
    ACTIVE_CLAIM_STATUSES,
    Dispute,
    DisputeResolution,
    DisputeStatus,
    Idea,
    IdeaStatus,
)
from bering.store import Store

Clock = Callable[[], datetime]


class DisputeError(ValueError):
    """Raised when a dispute cannot be filed or resolved."""


def file_dispute(
    store: Store,
    idea_id: str,
    url: str,
    note: str = "",
    clock: Clock | None = None,
) -> tuple[Idea, Dispute]:
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    idea = store.get_idea(idea_id)
    if idea.status not in ACTIVE_CLAIM_STATUSES:
        raise DisputeError(
            f"{idea_id} is not under an active Bering claim (status is {idea.status.value})"
        )
    if not (url or "").strip():
        raise DisputeError("a dispute requires --url pointing at the earlier work")
    dispute = store.add_dispute(
        Dispute(
            id=0,
            idea_id=idea.id,
            url=url.strip(),
            note=note,
            status=DisputeStatus.OPEN,
            filed_at=now,
        )
    )
    updated = idea
    if idea.status is not IdeaStatus.SALE_PAUSED:
        updated = replace(idea, status=IdeaStatus.SALE_PAUSED)
        store.update_idea(updated)
    store.append_audit(
        "dispute.filed",
        {
            "dispute_id": dispute.id,
            "url": url.strip(),
            "note": note,
            "paused_from": idea.status.value,
        },
        idea_id=idea.id,
        ts=now,
    )
    return updated, dispute


def resolve_disputes(
    store: Store,
    idea_id: str,
    verdict: str,
    *,
    revenue_share: bool = False,
    clock: Clock | None = None,
) -> tuple[Idea, list[Dispute]]:
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    idea = store.get_idea(idea_id)
    open_rows = store.open_disputes(idea_id)
    if not open_rows:
        raise DisputeError(f"{idea_id} has no open disputes")
    verdict_key = verdict.strip().lower()
    if verdict_key not in {"upheld", "rejected"}:
        raise DisputeError("verdict must be 'upheld' or 'rejected'")

    resolved: list[Dispute] = []
    if verdict_key == "rejected":
        for dispute in open_rows:
            updated_dispute = replace(
                dispute,
                status=DisputeStatus.REJECTED,
                resolved_at=now,
            )
            store.update_dispute(updated_dispute)
            resolved.append(updated_dispute)
        # Return to claimed-by-bering so list-for-sale can promote once the window has elapsed.
        updated = replace(idea, status=IdeaStatus.CLAIMED_BY_BERING)
        store.update_idea(updated)
        store.append_audit(
            "dispute.resolved",
            {
                "verdict": "rejected",
                "dispute_ids": [d.id for d in resolved],
            },
            idea_id=idea.id,
            ts=now,
        )
        return updated, resolved

    resolution = (
        DisputeResolution.REVENUE_SHARE if revenue_share else DisputeResolution.CLAIM_RELEASED
    )
    for dispute in open_rows:
        updated_dispute = replace(
            dispute,
            status=DisputeStatus.UPHELD,
            resolution=resolution,
            resolved_at=now,
        )
        store.update_dispute(updated_dispute)
        resolved.append(updated_dispute)

    if revenue_share:
        updated = replace(idea, status=IdeaStatus.REVENUE_SHARE)
        store.update_idea(updated)
        store.append_audit(
            "dispute.resolved",
            {
                "verdict": "upheld",
                "resolution": resolution.value,
                "dispute_ids": [d.id for d in resolved],
            },
            idea_id=idea.id,
            ts=now,
        )
        return updated, resolved

    updated, _release = release_claim(
        store,
        idea_id,
        reason="dispute upheld",
        clock=lambda: now,
    )
    store.append_audit(
        "dispute.resolved",
        {
            "verdict": "upheld",
            "resolution": resolution.value,
            "dispute_ids": [d.id for d in resolved],
        },
        idea_id=idea.id,
        ts=now,
    )
    return updated, resolved
