import numpy as np
import pandas as pd
import pytest

from prepare import DATA, FEATURES, split


def sample():
    parts = split(pd.read_csv(DATA, parse_dates=["date"], keep_default_na=False))
    return pd.concat([p.sample(80, random_state=10).sort_values(["date","id"]) for p in parts])


def test_median_and_errors():
    from train import fit, predict, scores
    rows = pd.DataFrame(dict(manufacturer=["toyota"]*3+["ford"], model=["car"]*4,
                            year=[2018]*4, odometer=[90000]*4,
                            price=[10000, 12000, 50000, 3000], id=[1, 2, 3, 4], date=["2026-10-10"]*4))
    output = predict(fit(rows, "median"), rows.iloc[:1])
    assert output[0] == 12000
    assert scores([11000, 12000], [10000, 12500]) == {"mae":750, "rmse":790.57, "r2":-1.5}


def test_holdout_is_not_used_for_selection():
    from train import train
    data = sample()
    estimator, metrics = train(data)
    data.loc[split(data)[2].index, "price"] += 5000
    _, changed = train(data)
    assert metrics["validation"] == changed["validation"]
    assert metrics["selected"] == changed["selected"]
    assert metrics["test"] != changed["test"]
    assert metrics["tuning"] == changed["tuning"]
    assert set(metrics["tuning"]) == {"linear","forest","boosting","catboost"}
    for selection in metrics["tuning"].values():
        assert len(selection) >= 2
        for result in selection:
            assert len(result["mae"]) >= 2
    for fold in metrics["folds"]:
        assert fold["end"] < fold["start_eval"] <= fold["end_eval"] < "2026-10-27"
    assert metrics["without_derived"]["mae"] > 0
    assert sum(r["count"] for r in metrics["by_make"].values()) == 80
    assert sum(metrics["sizes"].values()) == len(data)
    assert metrics["selected"] == min(metrics["validation"], key=lambda k: metrics["validation"][k]["mae"])
    assert set(metrics["test"]) == {"median", "linear", "forest", "boosting", "catboost"}
    assert set(metrics["importance"]) == set(FEATURES)
    assert 0 <= metrics["covered"]["count"] <= 80
    assert metrics["minimal"]["mae"] > 0


@pytest.mark.parametrize("name", ["linear", "forest", "boosting", "catboost", "median"])
def test_unseen_values(name):
    from train import fit, predict
    rows = sample()
    model = fit(rows, name)
    x = rows[FEATURES].head(1).assign(manufacturer="never_seen",model="new_variant")
    assert np.isfinite(predict(model, x)[0])


def test_missing_partition():
    from train import train
    with pytest.raises(ValueError):
        train(split(sample())[0])
