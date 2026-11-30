"""Ingest ideas from files, the generator, or opt-in submissions."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from bering.models import Idea, IdeaStatus, IncomingIdea, Provenance
from bering.store import DuplicateIdeaError, Store

Clock = Callable[[], datetime]


class ProvenanceError(ValueError):
    """Raised when an idea is missing a valid provenance or assignment."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_keywords(keywords: Any) -> list[str]:
    if keywords is None:
        return []
    if isinstance(keywords, str):
        parts = [part.strip() for part in keywords.split(",")]
        return [part for part in parts if part]
    return [str(item).strip() for item in keywords if str(item).strip()]


def content_hash(title: str, description: str, keywords: list[str]) -> str:
    payload = {
        "title": title.strip(),
        "description": description.strip(),
        "keywords": [item.strip() for item in keywords],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def idea_id_for(hash_value: str) -> str:
    return f"b_{hash_value[:12]}"


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def parse_incoming(record: dict[str, Any]) -> IncomingIdea:
    title = str(record.get("title") or "").strip()
    description = str(record.get("description") or "").strip()
    if not title:
        raise ProvenanceError("idea is missing a title")
    if not description:
        raise ProvenanceError(f"idea {title!r} is missing a description")

    raw_provenance = record.get("provenance")
    if not raw_provenance:
        raise ProvenanceError(f"idea {title!r} is missing provenance")
    provenance_value = str(raw_provenance).strip()
    try:
        provenance = Provenance(provenance_value)
    except ValueError as exc:
        raise ProvenanceError(
            f"idea {title!r} has invalid provenance {provenance_value!r}; "
            "must be 'bering-generated' or 'opt-in-assigned'"
        ) from exc

    if provenance is Provenance.OPT_IN_ASSIGNED:
        consent = record.get("consent_assigned", record.get("consent"))
        if not _is_truthy(consent):
            raise ProvenanceError(
                f"idea {title!r} is opt-in-assigned but is missing a true consent_assigned field"
            )

    detail_parts: list[str] = []
    if record.get("submitter"):
        detail_parts.append(f"submitter={record['submitter']}")
    if record.get("generator"):
        detail_parts.append(f"generator={record['generator']}")
    if record.get("provenance_detail"):
        detail_parts.append(str(record["provenance_detail"]))
    if provenance is Provenance.OPT_IN_ASSIGNED:
        detail_parts.append("consent_assigned=true")

    return IncomingIdea(
        title=title,
        description=description,
        keywords=normalize_keywords(record.get("keywords")),
        provenance=provenance,
        provenance_detail="; ".join(detail_parts),
    )


def incoming_to_idea(incoming: IncomingIdea, created_at: datetime) -> Idea:
    digest = content_hash(incoming.title, incoming.description, incoming.keywords)
    return Idea(
        id=idea_id_for(digest),
        title=incoming.title,
        description=incoming.description,
        keywords=list(incoming.keywords),
        provenance=incoming.provenance,
        provenance_detail=incoming.provenance_detail,
        created_at=created_at,
        content_hash=digest,
        status=IdeaStatus.COLLECTED,
    )


def collect_idea(store: Store, incoming: IncomingIdea, clock: Clock = utcnow) -> Idea:
    idea = incoming_to_idea(incoming, clock())
    existing = store.find_by_hash(idea.content_hash)
    if existing is not None:
        raise DuplicateIdeaError(
            f"idea with content hash {idea.content_hash} already exists as {existing.id}"
        )
    stored = store.add_idea(idea)
    store.append_audit(
        "idea.collected",
        {
            "title": stored.title,
            "provenance": stored.provenance.value,
            "content_hash": stored.content_hash,
        },
        idea_id=stored.id,
        ts=stored.created_at,
    )
    return stored


def load_records(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8")
    suffix = file_path.suffix.lower()
    if suffix in {".yaml", ".yml"}:
        data = yaml.safe_load(text)
    elif suffix == ".json":
        data = json.loads(text)
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = yaml.safe_load(text)
    if data is None:
        return []
    if isinstance(data, dict):
        if "ideas" in data and isinstance(data["ideas"], list):
            return list(data["ideas"])
        return [data]
    if isinstance(data, list):
        return list(data)
    raise ProvenanceError(f"cannot parse ideas from {file_path}")


def ingest_file(store: Store, path: str | Path, clock: Clock = utcnow) -> list[Idea]:
    records = load_records(path)
    collected: list[Idea] = []
    for record in records:
        if not isinstance(record, dict):
            raise ProvenanceError("each idea must be a mapping with provenance")
        collected.append(collect_idea(store, parse_incoming(record), clock=clock))
    return collected
