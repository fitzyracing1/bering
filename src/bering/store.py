"""SQLite persistence for ideas, evidence, claims, disputes, and an append-only audit log."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from bering.models import (
    AuditEntry,
    Claim,
    ClaimRelease,
    Dispute,
    DisputeResolution,
    DisputeStatus,
    Evidence,
    Idea,
    IdeaStatus,
    PriorArtClass,
    Provenance,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS ideas (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    keywords TEXT NOT NULL,
    provenance TEXT NOT NULL,
    provenance_detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    prior_art_class TEXT,
    claim_window_days INTEGER,
    claim_window_started_at TEXT,
    claim_window_ends_at TEXT,
    checked_at TEXT,
    claimant TEXT,
    claimed_at TEXT,
    work_package_path TEXT
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idea_id TEXT NOT NULL,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    snippet TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL DEFAULT 0,
    explanation TEXT NOT NULL DEFAULT '',
    fetched_at TEXT NOT NULL,
    FOREIGN KEY (idea_id) REFERENCES ideas(id)
);

CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idea_id TEXT NOT NULL,
    claimant TEXT NOT NULL,
    claimed_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    evidence_snapshot TEXT NOT NULL,
    work_package_path TEXT,
    FOREIGN KEY (idea_id) REFERENCES ideas(id)
);

CREATE TABLE IF NOT EXISTS claim_releases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id INTEGER NOT NULL,
    idea_id TEXT NOT NULL,
    released_at TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (claim_id) REFERENCES claims(id),
    FOREIGN KEY (idea_id) REFERENCES ideas(id)
);

CREATE TABLE IF NOT EXISTS disputes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idea_id TEXT NOT NULL,
    url TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    resolution TEXT,
    filed_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (idea_id) REFERENCES ideas(id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    action TEXT NOT NULL,
    idea_id TEXT,
    detail TEXT NOT NULL
);
"""


def _dt_to_text(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _text_to_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class DuplicateIdeaError(ValueError):
    """Raised when an incoming idea matches an existing content hash."""


class UnknownIdeaError(KeyError):
    """Raised when an idea id is not in the store."""


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def append_audit(
        self,
        action: str,
        detail: str | dict,
        idea_id: str | None = None,
        ts: datetime | None = None,
    ) -> int:
        """Append an audit row. There is no update or delete API for this table."""
        when = ts or datetime.now(timezone.utc)
        payload = detail if isinstance(detail, str) else json.dumps(detail, sort_keys=True)
        cur = self._conn.execute(
            "INSERT INTO audit_log (ts, action, idea_id, detail) VALUES (?, ?, ?, ?)",
            (_dt_to_text(when), action, idea_id, payload),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def list_audit(self, idea_id: str | None = None) -> list[AuditEntry]:
        if idea_id is None:
            rows = self._conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM audit_log WHERE idea_id = ? ORDER BY id ASC",
                (idea_id,),
            ).fetchall()
        return [
            AuditEntry(
                id=int(row["id"]),
                ts=_text_to_dt(row["ts"]) or datetime.now(timezone.utc),
                action=row["action"],
                idea_id=row["idea_id"],
                detail=row["detail"],
            )
            for row in rows
        ]

    def add_idea(self, idea: Idea) -> Idea:
        try:
            self._conn.execute(
                """
                INSERT INTO ideas (
                    id, title, description, keywords, provenance, provenance_detail,
                    created_at, content_hash, status, prior_art_class, claim_window_days,
                    claim_window_started_at, claim_window_ends_at, checked_at,
                    claimant, claimed_at, work_package_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    idea.id,
                    idea.title,
                    idea.description,
                    json.dumps(list(idea.keywords)),
                    idea.provenance.value,
                    idea.provenance_detail,
                    _dt_to_text(idea.created_at),
                    idea.content_hash,
                    idea.status.value,
                    idea.prior_art_class.value if idea.prior_art_class else None,
                    idea.claim_window_days,
                    _dt_to_text(idea.claim_window_started_at),
                    _dt_to_text(idea.claim_window_ends_at),
                    _dt_to_text(idea.checked_at),
                    idea.claimant,
                    _dt_to_text(idea.claimed_at),
                    idea.work_package_path,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateIdeaError(
                f"idea with content hash {idea.content_hash} already exists"
            ) from exc
        self._conn.commit()
        return idea

    def get_idea(self, idea_id: str) -> Idea:
        row = self._conn.execute("SELECT * FROM ideas WHERE id = ?", (idea_id,)).fetchone()
        if row is None:
            raise UnknownIdeaError(f"unknown idea: {idea_id}")
        return self._row_to_idea(row)

    def find_by_hash(self, content_hash: str) -> Idea | None:
        row = self._conn.execute(
            "SELECT * FROM ideas WHERE content_hash = ?", (content_hash,)
        ).fetchone()
        return self._row_to_idea(row) if row else None

    def list_ideas(self) -> list[Idea]:
        rows = self._conn.execute("SELECT * FROM ideas ORDER BY created_at ASC, id ASC").fetchall()
        return [self._row_to_idea(row) for row in rows]

    def update_idea(self, idea: Idea) -> Idea:
        cur = self._conn.execute(
            """
            UPDATE ideas SET
                title = ?, description = ?, keywords = ?, provenance = ?,
                provenance_detail = ?, created_at = ?, content_hash = ?, status = ?,
                prior_art_class = ?, claim_window_days = ?, claim_window_started_at = ?,
                claim_window_ends_at = ?, checked_at = ?, claimant = ?, claimed_at = ?,
                work_package_path = ?
            WHERE id = ?
            """,
            (
                idea.title,
                idea.description,
                json.dumps(list(idea.keywords)),
                idea.provenance.value,
                idea.provenance_detail,
                _dt_to_text(idea.created_at),
                idea.content_hash,
                idea.status.value,
                idea.prior_art_class.value if idea.prior_art_class else None,
                idea.claim_window_days,
                _dt_to_text(idea.claim_window_started_at),
                _dt_to_text(idea.claim_window_ends_at),
                _dt_to_text(idea.checked_at),
                idea.claimant,
                _dt_to_text(idea.claimed_at),
                idea.work_package_path,
                idea.id,
            ),
        )
        if cur.rowcount == 0:
            raise UnknownIdeaError(f"unknown idea: {idea.id}")
        self._conn.commit()
        return idea

    def add_evidence(self, evidence: Evidence) -> Evidence:
        cur = self._conn.execute(
            """
            INSERT INTO evidence (
                idea_id, source, url, title, snippet, score, explanation, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evidence.idea_id,
                evidence.source,
                evidence.url,
                evidence.title,
                evidence.snippet,
                evidence.score,
                evidence.explanation,
                _dt_to_text(evidence.fetched_at),
            ),
        )
        self._conn.commit()
        return Evidence(
            id=int(cur.lastrowid),
            idea_id=evidence.idea_id,
            source=evidence.source,
            url=evidence.url,
            title=evidence.title,
            snippet=evidence.snippet,
            score=evidence.score,
            explanation=evidence.explanation,
            fetched_at=evidence.fetched_at,
        )

    def list_evidence(self, idea_id: str) -> list[Evidence]:
        rows = self._conn.execute(
            "SELECT * FROM evidence WHERE idea_id = ? ORDER BY score DESC, id ASC",
            (idea_id,),
        ).fetchall()
        return [
            Evidence(
                id=int(row["id"]),
                idea_id=row["idea_id"],
                source=row["source"],
                url=row["url"],
                title=row["title"],
                snippet=row["snippet"],
                score=float(row["score"]),
                explanation=row["explanation"],
                fetched_at=_text_to_dt(row["fetched_at"]) or datetime.now(timezone.utc),
            )
            for row in rows
        ]

    def clear_evidence(self, idea_id: str) -> None:
        self._conn.execute("DELETE FROM evidence WHERE idea_id = ?", (idea_id,))
        self._conn.commit()

    def add_claim(self, claim: Claim) -> Claim:
        """Insert a claim. Claims are append-only; use add_claim_release to release one."""
        cur = self._conn.execute(
            """
            INSERT INTO claims (
                idea_id, claimant, claimed_at, content_hash, evidence_snapshot, work_package_path
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                claim.idea_id,
                claim.claimant,
                _dt_to_text(claim.claimed_at),
                claim.content_hash,
                json.dumps(claim.evidence_snapshot),
                claim.work_package_path,
            ),
        )
        self._conn.commit()
        return Claim(
            id=int(cur.lastrowid),
            idea_id=claim.idea_id,
            claimant=claim.claimant,
            claimed_at=claim.claimed_at,
            content_hash=claim.content_hash,
            evidence_snapshot=list(claim.evidence_snapshot),
            work_package_path=claim.work_package_path,
        )

    def list_claims(self, idea_id: str) -> list[Claim]:
        rows = self._conn.execute(
            "SELECT * FROM claims WHERE idea_id = ? ORDER BY id ASC",
            (idea_id,),
        ).fetchall()
        return [self._row_to_claim(row) for row in rows]

    def add_claim_release(self, release: ClaimRelease) -> ClaimRelease:
        """Insert a release. Claim rows themselves are never updated or deleted."""
        cur = self._conn.execute(
            """
            INSERT INTO claim_releases (claim_id, idea_id, released_at, reason)
            VALUES (?, ?, ?, ?)
            """,
            (
                release.claim_id,
                release.idea_id,
                _dt_to_text(release.released_at),
                release.reason,
            ),
        )
        self._conn.commit()
        return ClaimRelease(
            id=int(cur.lastrowid),
            claim_id=release.claim_id,
            idea_id=release.idea_id,
            released_at=release.released_at,
            reason=release.reason,
        )

    def list_claim_releases(self, idea_id: str) -> list[ClaimRelease]:
        rows = self._conn.execute(
            "SELECT * FROM claim_releases WHERE idea_id = ? ORDER BY id ASC",
            (idea_id,),
        ).fetchall()
        return [
            ClaimRelease(
                id=int(row["id"]),
                claim_id=int(row["claim_id"]),
                idea_id=row["idea_id"],
                released_at=_text_to_dt(row["released_at"]) or datetime.now(timezone.utc),
                reason=row["reason"] or "",
            )
            for row in rows
        ]

    def active_claim(self, idea_id: str) -> Claim | None:
        released = {r.claim_id for r in self.list_claim_releases(idea_id)}
        claims = self.list_claims(idea_id)
        for claim in reversed(claims):
            if claim.id not in released:
                return claim
        return None

    def add_dispute(self, dispute: Dispute) -> Dispute:
        cur = self._conn.execute(
            """
            INSERT INTO disputes (
                idea_id, url, note, status, resolution, filed_at, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dispute.idea_id,
                dispute.url,
                dispute.note,
                dispute.status.value,
                dispute.resolution.value if dispute.resolution else None,
                _dt_to_text(dispute.filed_at),
                _dt_to_text(dispute.resolved_at),
            ),
        )
        self._conn.commit()
        return Dispute(
            id=int(cur.lastrowid),
            idea_id=dispute.idea_id,
            url=dispute.url,
            note=dispute.note,
            status=dispute.status,
            resolution=dispute.resolution,
            filed_at=dispute.filed_at,
            resolved_at=dispute.resolved_at,
        )

    def list_disputes(self, idea_id: str) -> list[Dispute]:
        rows = self._conn.execute(
            "SELECT * FROM disputes WHERE idea_id = ? ORDER BY id ASC",
            (idea_id,),
        ).fetchall()
        return [self._row_to_dispute(row) for row in rows]

    def update_dispute(self, dispute: Dispute) -> Dispute:
        cur = self._conn.execute(
            """
            UPDATE disputes SET url = ?, note = ?, status = ?, resolution = ?,
                filed_at = ?, resolved_at = ?
            WHERE id = ?
            """,
            (
                dispute.url,
                dispute.note,
                dispute.status.value,
                dispute.resolution.value if dispute.resolution else None,
                _dt_to_text(dispute.filed_at),
                _dt_to_text(dispute.resolved_at),
                dispute.id,
            ),
        )
        if cur.rowcount == 0:
            raise KeyError(f"unknown dispute: {dispute.id}")
        self._conn.commit()
        return dispute

    def open_disputes(self, idea_id: str) -> list[Dispute]:
        return [d for d in self.list_disputes(idea_id) if d.status == DisputeStatus.OPEN]

    def has_upheld_dispute(self, idea_id: str) -> bool:
        return any(d.status == DisputeStatus.UPHELD for d in self.list_disputes(idea_id))

    def has_open_dispute(self, idea_id: str) -> bool:
        return bool(self.open_disputes(idea_id))

    @staticmethod
    def _row_to_idea(row: sqlite3.Row) -> Idea:
        prior = row["prior_art_class"]
        return Idea(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            keywords=json.loads(row["keywords"]),
            provenance=Provenance(row["provenance"]),
            provenance_detail=row["provenance_detail"] or "",
            created_at=_text_to_dt(row["created_at"]) or datetime.now(timezone.utc),
            content_hash=row["content_hash"],
            status=IdeaStatus(row["status"]),
            prior_art_class=PriorArtClass(prior) if prior else None,
            claim_window_days=row["claim_window_days"],
            claim_window_started_at=_text_to_dt(row["claim_window_started_at"]),
            claim_window_ends_at=_text_to_dt(row["claim_window_ends_at"]),
            checked_at=_text_to_dt(row["checked_at"]),
            claimant=row["claimant"],
            claimed_at=_text_to_dt(row["claimed_at"]),
            work_package_path=row["work_package_path"],
        )

    @staticmethod
    def _row_to_claim(row: sqlite3.Row) -> Claim:
        snapshot = json.loads(row["evidence_snapshot"] or "[]")
        return Claim(
            id=int(row["id"]),
            idea_id=row["idea_id"],
            claimant=row["claimant"],
            claimed_at=_text_to_dt(row["claimed_at"]) or datetime.now(timezone.utc),
            content_hash=row["content_hash"],
            evidence_snapshot=snapshot,
            work_package_path=row["work_package_path"],
        )

    @staticmethod
    def _row_to_dispute(row: sqlite3.Row) -> Dispute:
        resolution = row["resolution"]
        return Dispute(
            id=int(row["id"]),
            idea_id=row["idea_id"],
            url=row["url"],
            note=row["note"] or "",
            status=DisputeStatus(row["status"]),
            resolution=DisputeResolution(resolution) if resolution else None,
            filed_at=_text_to_dt(row["filed_at"]) or datetime.now(timezone.utc),
            resolved_at=_text_to_dt(row["resolved_at"]),
        )
