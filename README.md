# Bering

Bering finds project ideas that nobody has claimed yet, claims them, and sells them along with the work behind them.

The pipeline is collect, then prior-art check, then claim, then sell. Bering only collects ideas it may own: ones its own AI generated (`bering-generated`), or ones people opted in and assigned to Bering (`opt-in-assigned`). A prior-art check searches GitHub, npm, PyPI, and arXiv, and every hit is stored as timestamped evidence. If the check classifies an idea as unclaimed, `bering claim` records a Bering claim. After a claim window (14 days by default) with no upheld dispute, the idea can be listed and exported for sale.

Code lands through pull requests.

## Ownership

Bering does not claim ownership just because an idea appeared in data it collected. An idea is rejected unless it has valid provenance:

- `bering-generated` — produced by Bering's own generator (this repo ships a deterministic offline stub; a live model can be plugged in behind the same interface).
- `opt-in-assigned` — submitted by a person who opted in and assigned rights, recorded with a `consent_assigned` field.

Those are the only two provenances the collector will store. The content hash of title, description, and keywords is stored with every idea so a later claim can point at a fixed snapshot.

## Usage

Install from a checkout, then point the CLI at a SQLite file (or set `BERING_DB`):

```bash
pip install -e ".[dev]"
export BERING_DB=bering.sqlite
```

Collect ideas from a JSON or YAML file, from the offline generator, or as an opt-in assignment:

```bash
bering ingest examples/ideas.json
bering generate --count 2 --seed 0
bering submit --title "A submitted idea" --description "Details." \
  --keywords "example,tooling" --consent-assigned --submitter "Ada"
bering ideas
```

Run the prior-art checker. Network calls are made only by this step. Set `GITHUB_TOKEN` if you have one; tests never touch the network.

```bash
bering check b_abc123def456
bering check-all
```

If the check comes back `unclaimed`, record a Bering claim. The claim is written to the append-only audit log and a claims table, with claimant `Bering`, a timestamp, the content hash, a snapshot of the evidence, and an optional path to a spec or prototype:

```bash
bering claim b_abc123def456 --work-package ./work/spec.md
```

The idea moves to `claimed-by-bering` and a claim window starts (default 14 days, override with `--claim-window-days`). Only claimed ideas can be listed or exported for sale. After the window elapses with no open dispute:

```bash
bering list-for-sale
bering export --format markdown --out listings.md
bering export --format json --out listings.json
```

`bering list-for-sale` promotes eligible claimed ideas to `listed`, then prints every idea that is for sale (`listed`, or `revenue-share` after an upheld dispute that kept the claim). `bering export` writes the same set, with evidence summaries. Use `bering export --all` only for review; that is not a sale listing.

Other useful commands: `bering show <id>`, `bering audit`, `bering --help`.

## Disputes

A dispute can be filed against a claimed idea (`claimed-by-bering`, `listed`, `revenue-share`, or already `sale-paused`). Filing one pauses the sale:

```bash
bering dispute b_abc123def456 --url https://example.com/earlier-work --note "Started in 2024"
```

Resolve every open dispute on that idea with one verdict:

```bash
bering resolve b_abc123def456 rejected
bering resolve b_abc123def456 upheld
bering resolve b_abc123def456 upheld --revenue-share
```

- `rejected` — the idea returns to `claimed-by-bering`. If the claim window has already ended, `bering list-for-sale` can put it back on sale.
- `upheld` — the Bering claim is released. The idea moves to `claim-released` and cannot be exported for sale.
- `upheld --revenue-share` — the claim stays, a revenue share is recorded, and the idea can still be sold with that mark.

The audit log is append-only. Claims are also append-only; a release is a new record, not an overwrite.
