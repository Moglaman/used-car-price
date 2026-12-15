from importlib.util import find_spec

import pytest


def test_snapshot():
    assert find_spec("store")
    from store import states, parse
    assert len(states()) == 51
    assert states()["tx"]["population"] == 29145505
    assert states()["dc"]["name"] == "District of Columbia"
    with pytest.raises(ValueError):
        parse("<html>No data</html>")


def test_online(database):
    from store import lookup
    data = lookup(7976959764)
    assert data["year"] == 2019 and data["age"] == 7
    assert data["state_name"] == "Washington"
    assert data["annual_miles"] == 74955/7
    assert "price" not in data and lookup(0) is None
