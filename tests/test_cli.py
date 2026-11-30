from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from bering.cli import main
from bering.prior_art import PriorArtChecker
from bering.store import Store
from tests.conftest import T0
from tests.test_prior_art import ScriptedHttpClient, _empty_sources


class MovingClock:
    def __init__(self, when: datetime) -> None:
        self.when = when

    def __call__(self) -> datetime:
        return self.when


def test_cli_pipeline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "bering.sqlite"
    example = Path(__file__).resolve().parents[1] / "examples" / "ideas.json"
    clock = MovingClock(T0)
    assert main(["--db", str(db), "ingest", str(example)], clock=clock) == 0
    store = Store(db)
    ideas = store.list_ideas()
    store.close()
    assert len(ideas) == 2
    idea_id = ideas[0].id

    assert (
        main(
            [
                "--db",
                str(db),
                "submit",
                "--title",
                "No consent",
                "--description",
                "Nope",
            ],
            clock=clock,
        )
        == 1
    )

    assert (
        main(
            [
                "--db",
                str(db),
                "submit",
                "--title",
                "Consented idea",
                "--description",
                "A consented assignment.",
                "--consent-assigned",
                "--submitter",
                "Ada",
            ],
            clock=clock,
        )
        == 0
    )

    assert main(["--db", str(db), "ideas"], clock=clock) == 0
    assert main(["--db", str(db), "generate", "--count", "1", "--seed", "99"], clock=clock) == 0

    # Claim before check must fail.
    assert main(["--db", str(db), "claim", idea_id], clock=clock) == 1

    store = Store(db)
    PriorArtChecker(store, ScriptedHttpClient(_empty_sources()), clock=lambda: T0).check(idea_id)
    store.close()

    work = tmp_path / "prototype.md"
    work.write_text("prototype", encoding="utf-8")
    assert main(["--db", str(db), "claim", idea_id, "--work-package", str(work)], clock=clock) == 0

    assert main(["--db", str(db), "list-for-sale"], clock=clock) == 0
    out = capsys.readouterr().out
    assert "no ideas are for sale" in out

    clock.when = T0 + timedelta(days=14)
    assert main(["--db", str(db), "list-for-sale"], clock=clock) == 0
    listed_out = capsys.readouterr().out
    assert idea_id in listed_out
    assert "listed" in listed_out

    export_path = tmp_path / "out.json"
    assert main(["--db", str(db), "export", "--out", str(export_path)], clock=clock) == 0
    assert idea_id in export_path.read_text(encoding="utf-8")

    assert (
        main(
            [
                "--db",
                str(db),
                "dispute",
                idea_id,
                "--url",
                "https://example.com/x",
                "--note",
                "mine",
            ],
            clock=clock,
        )
        == 0
    )
    store = Store(db)
    assert store.get_idea(idea_id).status.value == "sale-paused"
    store.close()

    assert (
        main(
            ["--db", str(db), "resolve", idea_id, "upheld", "--revenue-share"],
            clock=clock,
        )
        == 0
    )
    store = Store(db)
    assert store.get_idea(idea_id).status.value == "revenue-share"
    store.close()

    assert main(["--db", str(db), "show", idea_id], clock=clock) == 0
    assert main(["--db", str(db), "audit", "--id", idea_id], clock=clock) == 0
    assert main(["--db", str(db), "export", "--format", "markdown"], clock=clock) == 0


def test_cli_unknown_idea(tmp_path: Path) -> None:
    db = tmp_path / "bering.sqlite"
    assert main(["--db", str(db), "show", "b_missing"], clock=lambda: T0) == 1
