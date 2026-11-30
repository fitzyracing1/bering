"""Core types for ideas, evidence, claims, disputes, and provenance."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Provenance(str, Enum):
    """How Bering may collect an idea. Anything else is rejected."""

    BERING_GENERATED = "bering-generated"
    OPT_IN_ASSIGNED = "opt-in-assigned"


class PriorArtClass(str, Enum):
    """Result of the public prior-art check. Distinct from a Bering claim."""

    UNCLAIMED = "unclaimed"
    POSSIBLE_OVERLAP = "possible-overlap"
    CLAIMED = "claimed"


class IdeaStatus(str, Enum):
    COLLECTED = "collected"
    CHECKED = "checked"
    CLAIMED_BY_BERING = "claimed-by-bering"
    LISTED = "listed"
    SALE_PAUSED = "sale-paused"
    CLAIM_RELEASED = "claim-released"
    REVENUE_SHARE = "revenue-share"


class DisputeStatus(str, Enum):
    OPEN = "open"
    UPHELD = "upheld"
    REJECTED = "rejected"


class DisputeResolution(str, Enum):
    CLAIM_RELEASED = "claim-released"
    REVENUE_SHARE = "revenue-share"


ALLOWED_PROVENANCE = frozenset(item.value for item in Provenance)

# Ideas that may be sold (exported / listed for sale).
FOR_SALE_STATUSES = frozenset({IdeaStatus.LISTED, IdeaStatus.REVENUE_SHARE})

# Ideas Bering has an active claim on (sale may still be paused or pending the window).
ACTIVE_CLAIM_STATUSES = frozenset(
    {
        IdeaStatus.CLAIMED_BY_BERING,
        IdeaStatus.LISTED,
        IdeaStatus.SALE_PAUSED,
        IdeaStatus.REVENUE_SHARE,
    }
)


@dataclass(frozen=True)
class Idea:
    id: str
    title: str
    description: str
    keywords: list[str]
    provenance: Provenance
    created_at: datetime
    content_hash: str
    status: IdeaStatus
    provenance_detail: str = ""
    prior_art_class: PriorArtClass | None = None
    claim_window_days: int | None = None
    claim_window_started_at: datetime | None = None
    claim_window_ends_at: datetime | None = None
    checked_at: datetime | None = None
    claimant: str | None = None
    claimed_at: datetime | None = None
    work_package_path: str | None = None


@dataclass(frozen=True)
class Evidence:
    id: int
    idea_id: str
    source: str
    url: str
    fetched_at: datetime
    title: str = ""
    snippet: str = ""
    score: float = 0.0
    explanation: str = ""


@dataclass(frozen=True)
class Claim:
    """A recorded Bering claim. Rows are append-only; releases are separate records."""

    id: int
    idea_id: str
    claimant: str
    claimed_at: datetime
    content_hash: str
    evidence_snapshot: list[dict]
    work_package_path: str | None = None


@dataclass(frozen=True)
class ClaimRelease:
    id: int
    claim_id: int
    idea_id: str
    released_at: datetime
    reason: str = ""


@dataclass(frozen=True)
class Dispute:
    id: int
    idea_id: str
    url: str
    note: str
    status: DisputeStatus
    filed_at: datetime
    resolution: DisputeResolution | None = None
    resolved_at: datetime | None = None


@dataclass(frozen=True)
class AuditEntry:
    id: int
    ts: datetime
    action: str
    detail: str
    idea_id: str | None = None


@dataclass
class IncomingIdea:
    """An idea record about to be stored, after provenance checks."""

    title: str
    description: str
    keywords: list[str] = field(default_factory=list)
    provenance: Provenance = Provenance.BERING_GENERATED
    provenance_detail: str = ""
