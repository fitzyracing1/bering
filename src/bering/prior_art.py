"""Prior-art checker for GitHub, npm, PyPI, and arXiv."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus, urlencode

from bering.http_client import HttpClient, HttpError
from bering.models import ACTIVE_CLAIM_STATUSES, Evidence, Idea, IdeaStatus, PriorArtClass
from bering.store import Store

Clock = Callable[[], datetime]

STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "for",
        "and",
        "or",
        "to",
        "in",
        "on",
        "with",
        "from",
        "by",
        "at",
        "as",
        "is",
        "that",
        "this",
        "into",
        "over",
        "via",
    }
)

# Explainable thresholds applied to the highest hit score.
CLAIMED_THRESHOLD = 0.7
OVERLAP_THRESHOLD = 0.4

ARXIV_ATOM = "{http://www.w3.org/2005/Atom}"


def tokenize(text: str) -> set[str]:
    parts = re.findall(r"[a-z0-9]+", text.lower())
    return {part for part in parts if len(part) >= 2 and part not in STOPWORDS}


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def similarity_score(idea: Idea, hit_title: str, hit_text: str) -> tuple[float, str]:
    """Return a 0-1 score and a plain-language explanation."""
    title_score = jaccard(tokenize(idea.title), tokenize(hit_title))
    hit_tokens = tokenize(f"{hit_title} {hit_text}")
    keywords = [kw for kw in idea.keywords if tokenize(kw)]
    if keywords:
        matched = [kw for kw in keywords if tokenize(kw) <= hit_tokens or tokenize(kw) & hit_tokens]
        keyword_score = len(matched) / len(keywords)
        keyword_note = f"{len(matched)} of {len(keywords)} keywords in hit"
    else:
        matched = []
        keyword_score = 0.0
        keyword_note = "no keywords to compare"
    desc_score = jaccard(tokenize(idea.description), tokenize(hit_text))
    combined = 0.5 * title_score + 0.3 * keyword_score + 0.2 * desc_score
    explanation = (
        f"title overlap {title_score:.2f}; {keyword_note}; description overlap {desc_score:.2f}; "
        f"weighted score {combined:.2f} "
        f"(claimed>={CLAIMED_THRESHOLD:.2f}, overlap>={OVERLAP_THRESHOLD:.2f})"
    )
    return combined, explanation


def classify_score(score: float) -> PriorArtClass:
    if score >= CLAIMED_THRESHOLD:
        return PriorArtClass.CLAIMED
    if score >= OVERLAP_THRESHOLD:
        return PriorArtClass.POSSIBLE_OVERLAP
    return PriorArtClass.UNCLAIMED


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug


def _search_query(idea: Idea) -> str:
    parts = [idea.title, *idea.keywords]
    return " ".join(part for part in parts if part).strip()


def search_github(client: HttpClient, idea: Idea, token: str | None = None) -> list[dict[str, Any]]:
    query = _search_query(idea)
    url = "https://api.github.com/search/repositories?" + urlencode({"q": query, "per_page": 5})
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = client.get_json(url, headers=headers)
    hits: list[dict[str, Any]] = []
    for item in payload.get("items") or []:
        hits.append(
            {
                "source": "github",
                "url": item.get("html_url") or "",
                "title": item.get("full_name") or item.get("name") or "",
                "snippet": item.get("description") or "",
            }
        )
    return hits


def search_npm(client: HttpClient, idea: Idea) -> list[dict[str, Any]]:
    query = _search_query(idea)
    url = "https://registry.npmjs.org/-/v1/search?" + urlencode({"text": query, "size": 5})
    payload = client.get_json(url)
    hits: list[dict[str, Any]] = []
    for obj in payload.get("objects") or []:
        package = obj.get("package") or {}
        links = package.get("links") or {}
        hits.append(
            {
                "source": "npm",
                "url": links.get("npm")
                or f"https://www.npmjs.com/package/{package.get('name', '')}",
                "title": package.get("name") or "",
                "snippet": package.get("description") or "",
            }
        )
    return hits


def _pypi_names(idea: Idea) -> list[str]:
    names: list[str] = []
    title_slug = slugify(idea.title)
    if title_slug:
        names.append(title_slug)
    words = [part for part in slugify(idea.title).split("-") if part]
    if len(words) >= 2:
        names.append("-".join(words[:3]))
    for keyword in idea.keywords:
        slug = slugify(keyword)
        if slug:
            names.append(slug)
    # Preserve order, drop duplicates.
    seen: set[str] = set()
    unique: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            unique.append(name)
    return unique[:6]


def search_pypi(client: HttpClient, idea: Idea) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for name in _pypi_names(idea):
        url = f"https://pypi.org/pypi/{quote_plus(name)}/json"
        try:
            payload = client.get_json(url)
        except HttpError as exc:
            if exc.status == 404:
                continue
            raise
        info = payload.get("info") or {}
        project_url = (
            info.get("package_url")
            or info.get("project_url")
            or f"https://pypi.org/project/{info.get('name', name)}/"
        )
        hits.append(
            {
                "source": "pypi",
                "url": project_url,
                "title": info.get("name") or name,
                "snippet": info.get("summary") or "",
            }
        )
    return hits


def search_arxiv(client: HttpClient, idea: Idea) -> list[dict[str, Any]]:
    query = _search_query(idea)
    url = "https://export.arxiv.org/api/query?" + urlencode(
        {"search_query": f"all:{query}", "start": 0, "max_results": 5}
    )
    text = client.get_text(url)
    root = ET.fromstring(text)
    hits: list[dict[str, Any]] = []
    for entry in root.findall(f"{ARXIV_ATOM}entry"):
        title = (entry.findtext(f"{ARXIV_ATOM}title") or "").strip()
        summary = (entry.findtext(f"{ARXIV_ATOM}summary") or "").strip()
        entry_id = (entry.findtext(f"{ARXIV_ATOM}id") or "").strip()
        hits.append(
            {
                "source": "arxiv",
                "url": entry_id,
                "title": re.sub(r"\s+", " ", title),
                "snippet": re.sub(r"\s+", " ", summary)[:500],
            }
        )
    return hits


class PriorArtChecker:
    def __init__(
        self,
        store: Store,
        client: HttpClient,
        clock: Clock | None = None,
        github_token: str | None = None,
    ) -> None:
        self.store = store
        self.client = client
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.github_token = github_token

    def check(self, idea_id: str) -> tuple[Idea, PriorArtClass, list[Evidence]]:
        idea = self.store.get_idea(idea_id)
        now = self.clock()
        self.store.clear_evidence(idea_id)
        hits: list[dict[str, Any]] = []
        errors: list[str] = []
        for label, searcher in (
            ("github", lambda: search_github(self.client, idea, self.github_token)),
            ("npm", lambda: search_npm(self.client, idea)),
            ("pypi", lambda: search_pypi(self.client, idea)),
            ("arxiv", lambda: search_arxiv(self.client, idea)),
        ):
            try:
                hits.extend(searcher())
            except Exception as exc:  # noqa: BLE001 — keep other sources running
                errors.append(f"{label}: {exc}")

        evidence_rows: list[Evidence] = []
        best = 0.0
        for hit in hits:
            if not hit.get("url"):
                continue
            score, explanation = similarity_score(
                idea, hit.get("title") or "", hit.get("snippet") or ""
            )
            row = self.store.add_evidence(
                Evidence(
                    id=0,
                    idea_id=idea.id,
                    source=hit.get("source") or "unknown",
                    url=hit["url"],
                    title=hit.get("title") or "",
                    snippet=hit.get("snippet") or "",
                    score=score,
                    explanation=explanation,
                    fetched_at=now,
                )
            )
            evidence_rows.append(row)
            if score > best:
                best = score

        classification = classify_score(best) if evidence_rows else PriorArtClass.UNCLAIMED
        new_status = idea.status if idea.status in ACTIVE_CLAIM_STATUSES else IdeaStatus.CHECKED
        updated = replace(
            idea,
            status=new_status,
            prior_art_class=classification,
            checked_at=now,
        )
        self.store.update_idea(updated)
        self.store.append_audit(
            "idea.checked",
            {
                "classification": classification.value,
                "hit_count": len(evidence_rows),
                "best_score": best,
                "errors": errors,
            },
            idea_id=idea.id,
            ts=now,
        )
        return updated, classification, evidence_rows
