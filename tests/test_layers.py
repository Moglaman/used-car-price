import pandas as pd

import prepare


def test_new_vehicle():
    assert hasattr(prepare, "derive")
    row = pd.DataFrame({"year": [2026, 2020], "odometer": [750, 60000]})
    extra = prepare.derive(row)
    assert extra.age.tolist() == [0, 6]
    assert extra.annual_miles.tolist() == [750, 10000]
    assert "price" not in prepare.FEATURES


def test_layers(database):
    assert database.execute("SELECT to_regclass('features.vehicle') AS f").fetchone()["f"]
    assert database.execute("SELECT count(*) n FROM raw.vehicle").fetchone()["n"] == 295451
    for table in ["cleaned.vehicle", "features.vehicle"]:
        assert database.execute(f"SELECT count(*) n FROM {table}").fetchone()["n"] == 161213
    assert database.execute("SELECT count(*) n FROM features.vehicle WHERE age < 0 OR annual_miles IS NULL").fetchone()["n"] == 0
    assert database.execute("SELECT count(*) n FROM features.vehicle f JOIN cleaned.vehicle c USING(id) WHERE f.age != 2026-c.year OR f.annual_miles != c.odometer::float8/greatest(1,2026-c.year)").fetchone()["n"] == 0
    with database.transaction(force_rollback=True):
        database.execute("SELECT features.backfill('2026-10-19')")
        database.execute("SELECT features.backfill('2026-10-19')")
        assert database.execute("SELECT count(*) n FROM features.vehicle").fetchone()["n"] == 93296


def test_training_rows_match_export(database):
    from features import training_rows
    frame = training_rows(database)
    assert set(prepare.COLUMNS).issubset(frame)
    assert len(frame) == 161213


def test_eda():
    from importlib.util import find_spec
    assert find_spec("eda")
    from eda import describe
    x = describe(pd.read_csv(prepare.DATA, keep_default_na=False))
    assert x["categories"]["manufacturer"]["unique"] == 42
    assert x["correlations"]["year"]["price"] > 0
    assert sum(x["prices"].values()) == 161213
