import pandas as pd
import pytest


def listings():
    return pd.DataFrame([
        dict(id=i, manufacturer="Toyota", model="Camry", region="sacramento",
             state="ca", condition=None, cylinders=None, type="sedan", drive="fwd", fuel="gas", year=2018, odometer=90000+i, price=12000-i,
             title_status="clean", transmission="automatic", odometer_broken=0,
             odometer_rolled_over=0, VIN="1HGCM82633A004352" if i < 3 else None,
             posting_date=f"2026-10-{day}T08:35:12-0700")
        for i, day in enumerate([19, 28, 20, 27], 1)
    ])


def test_reposts_and_dates():
    from prepare import clean, split
    rows = clean(listings().iloc[::-1])
    assert rows.id.tolist() == [1, 3, 4]
    assert "VIN" not in rows
    train, valid, test = split(rows)
    assert train.date.max() < valid.date.min() < test.date.min()
    assert [len(train), len(valid), len(test)] == [1, 1, 1]


def test_repost_without_vin_or_same_price():
    from prepare import clean
    raw = listings()
    raw.loc[3, "odometer"] = raw.loc[2, "odometer"]
    assert clean(raw).id.tolist() == [1, 3]


@pytest.mark.parametrize("column,value", [
    ("price", 0), ("year", None), ("odometer", None), ("odometer_broken", 1),
    ("odometer_rolled_over", 1), ("state", "xx"),
    ("manufacturer", None), ("posting_date", "invalid"), ("price", 999999)
])
def test_bad_row(column, value):
    from prepare import clean
    assert clean(listings().assign(**{column: value})).empty

def test_all_states_manual_and_missing():
    from prepare import clean
    cars = clean(listings().assign(manufacturer="Ford", model=" F-150 ", state="TX",
                                   transmission="manual", title_status="rebuilt"))
    assert len(cars) == 3
    assert cars.iloc[0][["manufacturer","model","state","condition"]].tolist() == [
        "ford", "f-150", "tx", "unknown"]


def test_distinct_vehicles_same_mileage():
    from prepare import clean
    rows = listings().iloc[:2].copy()
    rows.loc[1,"VIN"] = "1HGCM82633A004353"
    assert len(clean(rows.assign(odometer=90000))) == 2


def test_missing_then_known_vin_repost():
    from prepare import clean
    rows = listings().iloc[:2].copy()
    rows.loc[0,"VIN"] = None
    assert len(clean(rows.assign(odometer=90000))) == 1


@pytest.mark.parametrize("text", ["camry $9000", "call 123-456-7890", "civic 300 down",
                                  "f-150 (212) 555-0100", "camry text seller"])
def test_model_is_not_an_advertising_message(text):
    from prepare import clean
    assert clean(listings().assign(model=text)).empty
