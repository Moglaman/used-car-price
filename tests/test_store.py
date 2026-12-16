import json
import runpy
import sys
from io import BytesIO
from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

import prepare
import store


def test_snapshot():
    states = store.states()
    assert len(states) == 51
    assert states["tx"]["population"] == 29145505
    assert states["dc"]["name"] == "District of Columbia"
    with pytest.raises(ValueError):
        store.parse("<html>No data</html>")


@pytest.fixture
def census_page():
    states = json.loads(store.SNAPSHOT.read_text())["states"]
    rows = "".join(
        f'<tr><th>{state["name"]}<sup>[1]</sup></th><td>{code.upper()}</td>'
        f'<td>Capital</td><td>{state["population"]:,}</td>'
        '<td>12</td><td>34</td><td>56</td><td>78</td></tr>'
        for code, state in states.items()
    )
    return f"""
        <table class="wikitable">
          <tr><th>Population 2020</th></tr><tr><th>State</th></tr>
          <tr><td>Note</td></tr>{rows}
        </table>
        <table class="wikitable">
          <tr><th>Population 2010</th></tr><tr><th>State</th></tr>
          <tr><th>Texas</th><td>TX</td><td>Austin</td><td>25,145,561</td>
          <td>1</td><td>2</td><td>3</td><td>4</td></tr>
        </table>
    """


def test_refresh_writes_census_and_preserves_it_on_bad_input(census_page, tmp_path, monkeypatch):
    monkeypatch.setattr(prepare, "DATA", tmp_path / "cars.csv")
    monkeypatch.setattr(sys, "argv", ["store.py", "--refresh"])

    def refresh(html):
        monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: BytesIO(html.encode()))
        runpy.run_module("store", run_name="__main__")

    refresh(census_page)
    path = tmp_path / "states.json"
    saved = json.loads(path.read_text())
    assert saved["source"] == store.URL
    assert len(saved["states"]) == 51
    assert saved["states"]["tx"] == {"name": "Texas", "population": 29145505}
    assert saved["states"]["dc"] == {"name": "District of Columbia", "population": 689545}

    with pytest.raises(ValueError):
        refresh(census_page.replace("29,145,505", "25,145,561"))
    assert json.loads(path.read_text()) == saved


def test_parse_rejects_missing_state(census_page):
    with pytest.raises(ValueError):
        store.parse(census_page.replace("<td>WA</td>", "<td>XX</td>"))


def test_online(database):
    data = store.lookup(7976959764)
    assert data["year"] == 2019 and data["age"] == 7
    assert data["state_name"] == "Washington"
    assert data["annual_miles"] == 74955/7
    assert "price" not in data and store.lookup(0) is None


@pytest.fixture
def snapshot(database, monkeypatch):
    key = f"testing:vehicles:{uuid4().hex}"
    monkeypatch.setattr(store, "KEY", key)
    with store.cache() as redis, database.transaction(force_rollback=True):
        database.execute("TRUNCATE features.vehicle")
        redis.hset(key, "0", '{"id": 0, "model": "previous"}')
        try:
            yield redis
        finally:
            redis.delete(key, key + ":loading")


def test_materialize_replaces_snapshot_across_batches(database, snapshot):
    database.execute("""
        INSERT INTO features.vehicle (id, date, state, age, annual_miles)
        SELECT id, DATE '2026-10-02', 'wa', 7, 10700 FROM generate_series(1, 2001) AS id
    """)
    assert store.materialize(database) == 2001
    assert snapshot.hlen(store.KEY) == 2001
    assert store.lookup(0) is None
    for vehicle_id in (1, 2001):
        row = store.lookup(vehicle_id)
        assert row["id"] == vehicle_id
        assert row["state_name"] == "Washington"
        assert row["population_2020"] == 7705281
        assert row["annual_miles"] == 10700
        assert "price" not in row


@pytest.mark.parametrize("states", [[], ["wa", "xx"]], ids=["empty", "missing_state"])
def test_materialize_keeps_previous_snapshot_on_incomplete_export(database, snapshot, states):
    for vehicle_id, state in enumerate(states, 1):
        database.execute("""
            INSERT INTO features.vehicle (id, date, state, age, annual_miles)
            VALUES (%s, DATE '2026-10-02', %s, 7, 10700)
        """, (vehicle_id, state))
    with pytest.raises(ValueError, match="Incomplete feature set"):
        store.materialize(database)
    assert store.lookup(0) == {"id": 0, "model": "previous"}
    assert store.lookup(1) is None


def test_store_command_fails_when_redis_unavailable(database, monkeypatch, tmp_path):
    monkeypatch.setenv("REDIS_URL", f"unix://{tmp_path}/missing.sock")
    monkeypatch.setattr(sys, "argv", ["store.py"])
    with pytest.raises(RedisConnectionError):
        runpy.run_module("store", run_name="__main__")
