import hashlib
import json
import os

import joblib
import numpy as np
import pandas as pd
from catboost import CatBoostRegressor
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler, TargetEncoder

from prepare import CATEGORIES, DATA, FEATURES, OPTIONAL, ROOT, derive, split

OUT = ROOT / "out"
YEAR_LIMIT, MILE_LIMIT, MILES_PER_YEAR = 3, 50000, 15000
METHODS = ["median", "linear", "forest", "boosting", "catboost"]


def neighbors(rows):
    ordered = rows.sort_values(["date", "id"], ascending=[False, True])
    groups = {}
    values = ordered[["year", "odometer", "price"]].to_numpy()
    for key, idx in ordered.groupby(["manufacturer", "model"]).indices.items():
        groups[key] = values[idx].T
    return {"groups": groups, "brand": rows.groupby("manufacturer").price.median().to_dict(),
            "global": float(rows.price.median())}


def median_price(index, car):
    data = index["groups"].get((car.manufacturer, car.model))
    if data is None:
        return index["brand"].get(car.manufacturer, index["global"])
    years = abs(data[0] - car.year)
    miles = abs(data[1] - car.odometer)
    eligible = (years <= YEAR_LIMIT) & (miles <= MILE_LIMIT)
    if eligible.sum() < 3:
        return np.median(data[2])
    distance = years[eligible] * MILES_PER_YEAR + miles[eligible]
    top = distance.argsort(kind="stable")[:5]
    return np.median(data[2, eligible][top])


GRIDS = {
    "linear": [{"alpha": a, "solver": "lsqr"} for a in (1, 25)],
    "forest": [{"n_estimators": 60, "max_depth": d, "min_samples_leaf": m}
               for d, m in [(13, 6), (16, 4)]],
    "boosting": [{"max_iter": 180, "max_leaf_nodes": k, "learning_rate": .1}
                 for k in (31, 63)],
    "catboost": [{"depth": d, "iterations": 350, "learning_rate": .1} for d in (6, 8)]
}
EXTRA = ["age", "annual_miles"]


def fit(rows, name, params=None, extra=True):
    columns = FEATURES + (EXTRA if extra else [])
    if extra and "age" not in rows:
        rows = derive(rows)
    if name not in METHODS:
        raise ValueError(name)
    if name == "median":
        return neighbors(rows)
    params = params or GRIDS[name][0]
    if name == "catboost":
        estimator = CatBoostRegressor(
            cat_features=CATEGORIES, **params,
            loss_function="MAE", random_seed=42, thread_count=4,
            verbose=False, allow_writing_files=False
        )
    else:
        if name == "linear":
            encoder = OneHotEncoder(handle_unknown="ignore", min_frequency=10)
            regressor = Ridge(**params)
        else:
            folds = KFold(n_splits=5, shuffle=True, random_state=42)
            encoder = TargetEncoder(target_type="continuous", cv=folds)
            if name == "forest":
                regressor = RandomForestRegressor(**params, n_jobs=2, random_state=42)
            elif name == "boosting":
                regressor = HistGradientBoostingRegressor(**params, random_state=42)
            else:
                raise ValueError(name)
        transform = ColumnTransformer([
            ("category", encoder, CATEGORIES),
            ("numeric", StandardScaler(), [c for c in columns if c not in CATEGORIES])
        ])
        estimator = make_pipeline(transform, regressor)
    return estimator.fit(rows[columns], rows.price)


def predict(estimator, features):
    if isinstance(estimator, dict):
        return np.array([median_price(estimator, car) for car in features.itertuples()])
    columns = estimator.feature_names_ if isinstance(estimator, CatBoostRegressor) else list(estimator.feature_names_in_)
    if "age" in columns and "age" not in features:
        features = derive(features)
    return np.clip(estimator.predict(features[columns]), 500, 200000)


def scores(actual, predicted):
    return {"mae": round(float(mean_absolute_error(actual, predicted)), 2),
            "rmse": round(float(root_mean_squared_error(actual, predicted)), 2),
            "r2": round(float(r2_score(actual, predicted)), 4) if len(actual) > 1 else None}


def importance(estimator, test):
    sample = test.sample(min(3000, len(test)), random_state=42)
    base = mean_absolute_error(sample.price, predict(estimator, sample))
    rng = np.random.default_rng(42)
    changes = {}
    for col in FEATURES:
        shuffled = sample.assign(**{col: rng.permutation(sample[col])})
        error = mean_absolute_error(sample.price, predict(estimator, derive(shuffled)))
        changes[col] = round(float(error - base), 2)
    return changes


def has_support(groups, car):
    data = groups.get((car.manufacturer, car.model))
    if data is None:
        return False
    close = (abs(data[0]-car.year) <= YEAR_LIMIT) & (abs(data[1]-car.odometer) <= MILE_LIMIT)
    return close.sum() >= 3


def train(rows):
    rows = derive(rows.sort_values(["date", "id"])) if "age" not in rows else rows.sort_values(["date", "id"])
    early, valid, test = split(rows)
    if any(part.empty for part in (early, valid, test)):
        raise ValueError("Пустая часть временной выборки")
    cut = early.date.max() - pd.Timedelta(days=6)
    windows = [(early[early.date < cut], early[early.date >= cut]), (early, valid)]
    folds = [{"end": str(a.date.max().date()), "start_eval": str(b.date.min().date()),
              "end_eval": str(b.date.max().date()), "train": len(a), "eval": len(b)}
             for a, b in windows]
    tuning, validation, best = {}, {}, {"median": {}}
    validation["median"] = scores(valid.price, predict(fit(early, "median"), valid))
    for name, grid in GRIDS.items():
        trials = []
        for config in grid:
            checks = [scores(b.price, predict(fit(a, name, config), b)) for a, b in windows]
            errors = [c["mae"] for c in checks]
            trials.append({"params": config, "mae": errors, "mean": sum(errors)/len(errors),
                           "last": checks[-1]})
            print(name, trials[-1], flush=True)
        tuning[name] = trials
        winner = min(trials, key=lambda x: x["mean"])
        best[name] = winner["params"]
        validation[name] = winner["last"]
    selected = min(validation, key=lambda k: validation[k]["mae"])
    history = pd.concat([early, valid])
    report = {
        "sizes": {"train": len(early), "validation": len(valid), "test": len(test)},
        "as_of": str(rows.date.max().date()), "selected": selected,
        "folds": folds, "best": best, "tuning": tuning, "validation": validation, "test": {}
    }
    for name in METHODS:
        estimator = fit(history, name, best[name])
        predicted = pd.Series(predict(estimator, test), index=test.index)
        report["test"][name] = scores(test.price, predicted)
        print("test", name, report["test"][name], flush=True)
        if name == selected:
            plain = fit(history, name, best[name], extra=False)
            report["without_derived"] = scores(test.price, predict(plain, test))
            minimal = test.copy()
            minimal[OPTIONAL] = "unknown"
            report["minimal"] = scores(test.price, predict(estimator, minimal))
            groups = neighbors(history)["groups"]
            mask = [has_support(groups, car) for car in test.itertuples()]
            covered = test.loc[mask]
            report["covered"] = {"count": len(covered)}
            if len(covered):
                report["covered"].update(scores(covered.price, predicted.loc[mask]))
            report["importance"] = importance(estimator, test)
            report["by_make"] = {
                make: {"count": len(group), **scores(group.price, predicted.loc[group.index])}
                for make, group in test.groupby("manufacturer")
            }
            residuals = test.assign(prediction=predicted.round(), error=(test.price-predicted).abs().round())
            report["largest_errors"] = residuals.nlargest(10, "error")[
                ["manufacturer", "model", "year", "odometer", "price", "prediction", "error"]
            ].to_dict("records")
        del estimator
    return fit(rows, selected, best[selected]), report


def main():
    rows = pd.read_csv(DATA, parse_dates=["date"], keep_default_na=False)
    if os.getenv("DATABASE_URL"):
        from db import connect
        from features import training_rows
        with connect() as conn:
            db_rows = training_rows(conn)
        pd.testing.assert_frame_equal(rows.sort_values("id").reset_index(drop=True),
                                      db_rows[rows.columns].sort_values("id").reset_index(drop=True),
                                      check_dtype=False)
        rows = db_rows
    model, metrics = train(rows)
    metrics["data_sha256"] = hashlib.sha256(DATA.read_bytes()).hexdigest()
    OUT.mkdir(exist_ok=True)
    joblib.dump(model, OUT / "model.joblib", compress=3)
    metrics["model_sha256"] = hashlib.sha256((OUT / "model.joblib").read_bytes()).hexdigest()
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n")
    print(metrics["selected"], metrics["sizes"])


if __name__ == "__main__":
    main()
