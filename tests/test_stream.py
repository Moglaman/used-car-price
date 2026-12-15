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
    for _ in range(2):
        result = replay(5)
        assert result["sent"] == 5 and result["processed"] >= 5
    rows = database.execute("""SELECT count(*) n FROM streaming.events
        WHERE id IN (SELECT id FROM features.vehicle ORDER BY id LIMIT 5)""").fetchone()
    assert rows["n"] == 5
