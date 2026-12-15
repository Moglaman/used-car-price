def test_repeatable_import_and_order(database):
    from db import load, similar
    import pandas as pd

    database.execute("CREATE TEMP TABLE cars (LIKE public.cars INCLUDING ALL)")
    rows = pd.DataFrame([
        (i, "toyota", "camry", "SF", year, miles, 12000, date)
        for i, year, miles, date in [
            (1, 2017, 90000, "2026-10-10"), (2, 2018, 75000, "2026-10-11"),
            (3, 2018, 95000, "2026-10-12"), (4, 2018, 150001, "2026-10-11"),
            (5, 2022, 90000, "2026-10-11"), (6, 2017, 90000, "2026-10-11")
        ]
    ], columns=["id", "manufacturer", "model", "region", "year", "odometer", "price", "date"])
    from prepare import OPTIONAL
    rows[OPTIONAL] = "unknown"
    rows["state"] = "ca"
    load(database, rows)
    load(database, rows)
    assert database.execute("SELECT count(*) AS n FROM cars").fetchone()["n"] == 6
    assert [r["id"] for r in similar(database, "toyota", "camry", 2018, 90000)] == [3, 2, 6, 1]
    assert similar(database, "honda", "accord", 2018, 90000) == []
    assert similar(database, "ford", "camry", 2018, 90000) == []
    assert similar(database, "toyota", "camry", 2018, 90000)[0]["state"] == "ca"
