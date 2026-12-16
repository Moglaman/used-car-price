from importlib.util import find_spec
import pytest


def test_no_commit_on_failure():
    assert find_spec("stream")
    from stream import deliver
    calls = []

    def fail(value):
        raise RuntimeError("transaction aborted")

    with pytest.raises(RuntimeError):
        deliver({"id": 20}, fail, lambda: calls.append("offset"))
    assert not calls
    deliver({"id": 20}, lambda row: calls.append(row["id"]), lambda: calls.append("offset"))
    assert calls == [20, "offset"]


def test_replay(database):
    from stream import replay

    expected = database.execute("""
        SELECT id, manufacturer, model, state, year, odometer, age, annual_miles
        FROM features.vehicle ORDER BY id LIMIT 5
    """).fetchall()
    assert len(expected) == 5

    def replay_and_read():
        result = replay(5)
        assert result["sent"] == 5 and result["processed"] >= 5
        return database.execute("""
            SELECT id, payload, received_at FROM streaming.events
            WHERE id = ANY(%s) ORDER BY id
        """, ([row["id"] for row in expected],)).fetchall()

    first = replay_and_read()
    assert [row["payload"] for row in first] == expected
    assert replay_and_read() == first
