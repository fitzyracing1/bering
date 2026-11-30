"""Command-line interface for the Bering pipeline."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path

from bering import DEFAULT_CLAIM_WINDOW_DAYS, __version__
from bering.claims import ClaimError, claim_idea, list_for_sale
from bering.collector import ProvenanceError, collect_idea, ingest_file, parse_incoming
from bering.disputes import DisputeError, file_dispute, resolve_disputes
from bering.export import write_export
from bering.generator import OfflineStubGenerator
from bering.http_client import UrlLibHttpClient
from bering.models import Idea
from bering.prior_art import PriorArtChecker
from bering.store import DuplicateIdeaError, Store, UnknownIdeaError

Clock = Callable[[], datetime]


def _open_store(db: str) -> Store:
    return Store(db)


def _print_idea(idea: Idea) -> None:
    prior = idea.prior_art_class.value if idea.prior_art_class else "-"
    print(f"{idea.id}\t{idea.status.value}\t{prior}\t{idea.provenance.value}\t{idea.title}")


def cmd_ingest(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    try:
        ideas = ingest_file(store, args.file, clock=clock)
    except (ProvenanceError, DuplicateIdeaError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        store.close()
    for idea in ideas:
        _print_idea(idea)
    print(f"ingested {len(ideas)} idea(s)")
    return 0


def cmd_generate(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    generator = OfflineStubGenerator(seed=args.seed)
    try:
        created = []
        for incoming in generator.generate(args.count):
            created.append(collect_idea(store, incoming, clock=clock))
    except DuplicateIdeaError as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    store.close()
    for idea in created:
        _print_idea(idea)
    print(f"generated {len(created)} idea(s)")
    return 0


def cmd_submit(args: argparse.Namespace, clock: Clock) -> int:
    record = {
        "title": args.title,
        "description": args.description,
        "keywords": args.keywords,
        "provenance": "opt-in-assigned",
        "consent_assigned": args.consent_assigned,
        "submitter": args.submitter,
    }
    store = _open_store(args.db)
    try:
        incoming = parse_incoming(record)
        idea = collect_idea(store, incoming, clock=clock)
    except (ProvenanceError, DuplicateIdeaError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    store.close()
    _print_idea(idea)
    return 0


def cmd_check(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    token = args.github_token or os.environ.get("GITHUB_TOKEN")
    checker = PriorArtChecker(store, UrlLibHttpClient(), clock=clock, github_token=token)
    try:
        idea, classification, evidence = checker.check(args.id)
    except UnknownIdeaError as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    store.close()
    print(f"{idea.id}\t{classification.value}\t{len(evidence)} evidence record(s)")
    for row in evidence:
        print(f"  {row.source}\t{row.score:.2f}\t{row.url}\t{row.explanation}")
    return 0


def cmd_check_all(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    token = args.github_token or os.environ.get("GITHUB_TOKEN")
    checker = PriorArtChecker(store, UrlLibHttpClient(), clock=clock, github_token=token)
    ideas = store.list_ideas()
    for idea in ideas:
        updated, classification, evidence = checker.check(idea.id)
        print(f"{updated.id}\t{classification.value}\t{len(evidence)} evidence record(s)")
    store.close()
    return 0


def cmd_ideas(args: argparse.Namespace, clock: Clock) -> int:
    del clock
    store = _open_store(args.db)
    ideas = store.list_ideas()
    store.close()
    if not ideas:
        print("no ideas collected")
        return 0
    for idea in ideas:
        _print_idea(idea)
    return 0


def cmd_show(args: argparse.Namespace, clock: Clock) -> int:
    del clock
    store = _open_store(args.db)
    try:
        idea = store.get_idea(args.id)
    except UnknownIdeaError as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    evidence = store.list_evidence(idea.id)
    disputes = store.list_disputes(idea.id)
    claim = store.active_claim(idea.id)
    print(f"id: {idea.id}")
    print(f"title: {idea.title}")
    print(f"status: {idea.status.value}")
    print(f"provenance: {idea.provenance.value}")
    print(f"content_hash: {idea.content_hash}")
    print(f"prior_art: {idea.prior_art_class.value if idea.prior_art_class else '-'}")
    print(f"keywords: {', '.join(idea.keywords)}")
    print(f"description: {idea.description}")
    if claim:
        print(f"claimant: {claim.claimant}")
        print(f"claimed_at: {claim.claimed_at.isoformat()}")
        print(f"work_package: {claim.work_package_path or '-'}")
    if idea.claim_window_ends_at:
        print(f"claim_window_ends_at: {idea.claim_window_ends_at.isoformat()}")
    for row in evidence:
        print(f"evidence: {row.source} {row.score:.2f} {row.url} ({row.explanation})")
    for dispute in disputes:
        resolution = dispute.resolution.value if dispute.resolution else "-"
        print(f"dispute: {dispute.status.value} {resolution} {dispute.url}")
    store.close()
    return 0


def cmd_claim(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    try:
        idea, claim = claim_idea(
            store,
            args.id,
            work_package_path=args.work_package,
            claim_window_days=args.claim_window_days,
            clock=clock,
        )
    except (ClaimError, UnknownIdeaError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    store.close()
    print(
        f"{idea.id}\t{idea.status.value}\tclaimant={claim.claimant}\t"
        f"hash={claim.content_hash}\twindow_days={idea.claim_window_days}"
    )
    return 0


def cmd_list_for_sale(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    listed = list_for_sale(store, clock=clock)
    store.close()
    if not listed:
        print("no ideas are for sale")
        return 0
    for idea in listed:
        _print_idea(idea)
    return 0


def cmd_dispute(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    try:
        idea, dispute = file_dispute(
            store, args.id, url=args.url, note=args.note or "", clock=clock
        )
    except (DisputeError, UnknownIdeaError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    store.close()
    print(f"{idea.id}\t{idea.status.value}\tdispute={dispute.id}\t{dispute.url}")
    return 0


def cmd_resolve(args: argparse.Namespace, clock: Clock) -> int:
    store = _open_store(args.db)
    try:
        idea, resolved = resolve_disputes(
            store,
            args.id,
            args.verdict,
            revenue_share=args.revenue_share,
            clock=clock,
        )
    except (DisputeError, ClaimError, UnknownIdeaError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    store.close()
    print(f"{idea.id}\t{idea.status.value}\tresolved={len(resolved)}")
    return 0


def cmd_export(args: argparse.Namespace, clock: Clock) -> int:
    del clock
    store = _open_store(args.db)
    try:
        text = write_export(
            store,
            args.out,
            fmt=args.format,
            idea_id=args.id,
            include_all=args.all,
        )
    except (ValueError, UnknownIdeaError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        store.close()
        return 1
    store.close()
    if args.out:
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_audit(args: argparse.Namespace, clock: Clock) -> int:
    del clock
    store = _open_store(args.db)
    entries = store.list_audit(args.id)
    store.close()
    for entry in entries:
        idea = entry.idea_id or "-"
        print(f"{entry.ts.isoformat()}\t{entry.action}\t{idea}\t{entry.detail}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bering",
        description="Collect, check, claim, and list unclaimed project ideas for sale.",
    )
    parser.add_argument("--db", default=os.environ.get("BERING_DB", "bering.sqlite"))
    parser.add_argument("--version", action="version", version=f"bering {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="Ingest ideas from a JSON or YAML file")
    ingest.add_argument("file", type=Path)
    ingest.set_defaults(func=cmd_ingest)

    generate = sub.add_parser("generate", help="Collect ideas from the offline generator stub")
    generate.add_argument("--count", type=int, default=1)
    generate.add_argument("--seed", type=int, default=0)
    generate.set_defaults(func=cmd_generate)

    submit = sub.add_parser("submit", help="Collect an opt-in assignment")
    submit.add_argument("--title", required=True)
    submit.add_argument("--description", required=True)
    submit.add_argument("--keywords", default="")
    submit.add_argument(
        "--consent-assigned",
        action="store_true",
        help="Required. Confirms the submitter assigned rights to Bering.",
    )
    submit.add_argument("--submitter", default="")
    submit.set_defaults(func=cmd_submit)

    check = sub.add_parser("check", help="Run the prior-art checker on one idea")
    check.add_argument("id")
    check.add_argument("--github-token", default=None)
    check.set_defaults(func=cmd_check)

    check_all = sub.add_parser("check-all", help="Run the prior-art checker on every idea")
    check_all.add_argument("--github-token", default=None)
    check_all.set_defaults(func=cmd_check_all)

    ideas = sub.add_parser("ideas", help="List collected ideas")
    ideas.set_defaults(func=cmd_ideas)

    show = sub.add_parser("show", help="Show one idea, its evidence, claim, and disputes")
    show.add_argument("id")
    show.set_defaults(func=cmd_show)

    claim = sub.add_parser("claim", help="Record a Bering claim on an unclaimed idea")
    claim.add_argument("id")
    claim.add_argument("--work-package", default=None, help="Path to a spec or prototype")
    claim.add_argument(
        "--claim-window-days",
        type=int,
        default=DEFAULT_CLAIM_WINDOW_DAYS,
        help="Days to wait after the claim before the idea can be listed for sale (default 14)",
    )
    claim.set_defaults(func=cmd_claim)

    listed = sub.add_parser(
        "list-for-sale",
        help="Promote claimed ideas whose window has elapsed, then list ideas for sale",
    )
    listed.set_defaults(func=cmd_list_for_sale)

    dispute = sub.add_parser("dispute", help="File a dispute against a claimed idea (pauses sale)")
    dispute.add_argument("id")
    dispute.add_argument("--url", required=True)
    dispute.add_argument("--note", default="")
    dispute.set_defaults(func=cmd_dispute)

    resolve = sub.add_parser("resolve", help="Resolve open disputes on an idea")
    resolve.add_argument("id")
    resolve.add_argument("verdict", choices=["upheld", "rejected"])
    resolve.add_argument(
        "--revenue-share",
        action="store_true",
        help="When upholding, keep the claim and record a revenue share instead of releasing it",
    )
    resolve.set_defaults(func=cmd_resolve)

    export = sub.add_parser("export", help="Export ideas that are for sale as JSON or Markdown")
    export.add_argument("--id", default=None)
    export.add_argument("--format", default="json", choices=["json", "markdown", "md"])
    export.add_argument("--out", default=None)
    export.add_argument(
        "--all",
        action="store_true",
        help="Include ideas that are not for sale (for review, not a sale listing)",
    )
    export.set_defaults(func=cmd_export)

    audit = sub.add_parser("audit", help="Print the append-only audit log")
    audit.add_argument("--id", default=None, help="Limit to one idea")
    audit.set_defaults(func=cmd_audit)
    return parser


def main(argv: Sequence[str] | None = None, clock: Clock | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    used_clock = clock or (lambda: datetime.now(timezone.utc))
    return int(args.func(args, used_clock))


if __name__ == "__main__":
    raise SystemExit(main())
