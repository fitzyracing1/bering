"""Export listings of ideas that are for sale."""

from __future__ import annotations

import json
from pathlib import Path

from bering.models import FOR_SALE_STATUSES, Idea, IdeaStatus
from bering.store import Store


def _idea_record(store: Store, idea: Idea) -> dict:
    evidence = store.list_evidence(idea.id)
    claim = store.active_claim(idea.id)
    disputes = [
        {
            "id": d.id,
            "url": d.url,
            "note": d.note,
            "status": d.status.value,
            "resolution": d.resolution.value if d.resolution else None,
            "filed_at": d.filed_at.isoformat(),
        }
        for d in store.list_disputes(idea.id)
    ]
    return {
        "id": idea.id,
        "title": idea.title,
        "description": idea.description,
        "keywords": list(idea.keywords),
        "provenance": idea.provenance.value,
        "provenance_detail": idea.provenance_detail,
        "status": idea.status.value,
        "content_hash": idea.content_hash,
        "created_at": idea.created_at.isoformat(),
        "prior_art_class": idea.prior_art_class.value if idea.prior_art_class else None,
        "checked_at": idea.checked_at.isoformat() if idea.checked_at else None,
        "claimant": idea.claimant if claim else None,
        "claimed_at": (claim.claimed_at.isoformat() if claim else None),
        "work_package_path": claim.work_package_path if claim else idea.work_package_path,
        "claim_window_days": idea.claim_window_days,
        "claim_window_ends_at": (
            idea.claim_window_ends_at.isoformat() if idea.claim_window_ends_at else None
        ),
        "revenue_share": idea.status is IdeaStatus.REVENUE_SHARE,
        "evidence": [
            {
                "source": row.source,
                "url": row.url,
                "title": row.title,
                "score": row.score,
                "explanation": row.explanation,
                "fetched_at": row.fetched_at.isoformat(),
            }
            for row in evidence
        ],
        "disputes": disputes,
    }


def ideas_for_export(
    store: Store, idea_id: str | None = None, include_all: bool = False
) -> list[Idea]:
    if idea_id:
        idea = store.get_idea(idea_id)
        if not include_all and idea.status not in FOR_SALE_STATUSES:
            raise ValueError(
                f"{idea_id} is not for sale (status is {idea.status.value}); "
                "only claimed ideas that have been listed or marked for a "
                "revenue share can be exported"
            )
        return [idea]
    ideas = store.list_ideas()
    if include_all:
        return ideas
    return [idea for idea in ideas if idea.status in FOR_SALE_STATUSES]


def export_json(store: Store, idea_id: str | None = None, include_all: bool = False) -> str:
    records = [_idea_record(store, idea) for idea in ideas_for_export(store, idea_id, include_all)]
    return json.dumps({"listings": records}, indent=2, sort_keys=True) + "\n"


def export_markdown(store: Store, idea_id: str | None = None, include_all: bool = False) -> str:
    ideas = ideas_for_export(store, idea_id, include_all)
    lines = ["# Bering listings", ""]
    if not ideas:
        lines.append("No ideas are currently for sale.")
        lines.append("")
        return "\n".join(lines)
    for idea in ideas:
        record = _idea_record(store, idea)
        lines.append(f"## {idea.title}")
        lines.append("")
        lines.append(f"- ID: `{idea.id}`")
        lines.append(f"- Status: {idea.status.value}")
        lines.append(f"- Provenance: {idea.provenance.value}")
        lines.append(f"- Content hash: `{idea.content_hash}`")
        if record["prior_art_class"]:
            checked = record["checked_at"] or "unknown time"
            hit_count = len(record["evidence"])
            lines.append(
                f"- Prior art: {record['prior_art_class']} "
                f"(checked {checked}, {hit_count} evidence records)"
            )
        if record["claimant"]:
            lines.append(f"- Claimant: {record['claimant']} at {record['claimed_at']}")
        if record["work_package_path"]:
            lines.append(f"- Work package: {record['work_package_path']}")
        if record["claim_window_ends_at"]:
            lines.append(f"- Claim window ends: {record['claim_window_ends_at']}")
        if record["revenue_share"]:
            lines.append("- Revenue share: yes (an upheld dispute recorded a share)")
        lines.append("")
        lines.append(idea.description)
        lines.append("")
        if idea.keywords:
            lines.append("Keywords: " + ", ".join(idea.keywords))
            lines.append("")
        lines.append("### Evidence")
        lines.append("")
        if not record["evidence"]:
            lines.append("No prior-art hits.")
            lines.append("")
        else:
            for row in record["evidence"]:
                lines.append(
                    f"- [{row['source']}]({row['url']}) score {row['score']:.2f} "
                    f"— {row['explanation']}"
                )
            lines.append("")
        if record["disputes"]:
            lines.append("### Disputes")
            lines.append("")
            for dispute in record["disputes"]:
                resolution = f", {dispute['resolution']}" if dispute["resolution"] else ""
                note = f" — {dispute['note']}" if dispute["note"] else ""
                lines.append(f"- {dispute['status']}{resolution}: {dispute['url']}{note}")
            lines.append("")
    return "\n".join(lines)


def write_export(
    store: Store,
    destination: str | Path | None,
    fmt: str = "json",
    idea_id: str | None = None,
    include_all: bool = False,
) -> str:
    fmt_key = fmt.lower().strip()
    if fmt_key in {"md", "markdown"}:
        text = export_markdown(store, idea_id=idea_id, include_all=include_all)
    elif fmt_key == "json":
        text = export_json(store, idea_id=idea_id, include_all=include_all)
    else:
        raise ValueError("format must be 'json' or 'markdown'")
    if destination:
        path = Path(destination)
        path.write_text(text, encoding="utf-8")
    return text
