from __future__ import annotations

from tests.conftest import T0, make_idea

from bering.store import Store


def test_audit_log_is_append_only(store: Store) -> None:
    idea = make_idea(store)
    store.append_audit("custom.one", {"n": 1}, idea_id=idea.id, ts=T0)
    store.append_audit("custom.two", {"n": 2}, idea_id=idea.id, ts=T0)
    entries = store.list_audit(idea.id)
    actions = [e.action for e in entries]
    assert actions == ["idea.collected", "custom.one", "custom.two"]
    assert not hasattr(store, "delete_audit")
    assert not hasattr(store, "update_audit")
    # Direct SQL updates are not part of the API; the public method only INSERTs.
    count = store._conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    assert count == 3


def test_claims_are_append_only(store: Store) -> None:
    assert not hasattr(store, "update_claim")
    assert not hasattr(store, "delete_claim")
