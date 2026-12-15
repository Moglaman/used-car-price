import hashlib
import json

import joblib
import numpy as np
import pandas as pd
from catboost import CatBoostRegressor
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler, TargetEncoder

from prepare import CATEGORIES, DATA, FEATURES, OPTIONAL, ROOT, split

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


def fit(rows, name, depth=6):
    if name == "median":
        return neighbors(rows)
    if name == "catboost":
        estimator = CatBoostRegressor(
            cat_features=CATEGORIES, iterations=350, depth=depth, learning_rate=0.1,
            loss_function="MAE", random_seed=42, thread_count=4,
            verbose=False, allow_writing_files=False
        )
    else:
        if name == "linear":
            encoder = OneHotEncoder(handle_unknown="ignore", min_frequency=10)
            regressor = LinearRegression()
        else:
            folds = KFold(n_splits=5, shuffle=True, random_state=42)
            encoder = TargetEncoder(target_type="continuous", cv=folds)
            if name == "forest":
                regressor = RandomForestRegressor(n_estimators=60, max_depth=16,
                                                   min_samples_leaf=4, n_jobs=2, random_state=42)
            elif name == "boosting":
                regressor = HistGradientBoostingRegressor(max_iter=180, random_state=42)
            else:
                raise ValueError(name)
        transform = ColumnTransformer([
            ("category", encoder, CATEGORIES),
            ("numeric", StandardScaler(), ["year", "odometer"])
        ])
        estimator = make_pipeline(transform, regressor)
    return estimator.fit(rows[FEATURES], rows.price)


def predict(estimator, features):
    if isinstance(estimator, dict):
        return np.array([median_price(estimator, car) for car in features.itertuples()])
    return np.clip(estimator.predict(features[FEATURES]), 500, 200000)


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
        error = mean_absolute_error(sample.price, predict(estimator, shuffled))
        changes[col] = round(float(error - base), 2)
    return changes


def has_support(groups, car):
    data = groups.get((car.manufacturer, car.model))
    if data is None:
        return False
    close = (abs(data[0]-car.year) <= YEAR_LIMIT) & (abs(data[1]-car.odometer) <= MILE_LIMIT)
    return close.sum() >= 3


def train(rows):
    early, valid, test = split(rows)
    if any(part.empty for part in (early, valid, test)):
        raise ValueError("Пустая часть временной выборки")
    tuning, validation = {}, {}
    for name in METHODS:
        if name == "catboost":
            for depth in (6, 8):
                tuning[depth] = scores(valid.price, predict(fit(early, name, depth), valid))
            best_depth = min(tuning, key=lambda d: tuning[d]["mae"])
            validation[name] = tuning[best_depth]
        else:
            validation[name] = scores(valid.price, predict(fit(early, name), valid))
        print("validation", name, validation[name], flush=True)
    selected = min(validation, key=lambda k: validation[k]["mae"])
    history = pd.concat([early, valid])
    report = {
        "sizes": {"train": len(early), "validation": len(valid), "test": len(test)},
        "as_of": str(rows.date.max().date()), "selected": selected,
        "catboost_depth": best_depth, "tuning": tuning, "validation": validation, "test": {}
    }
    for name in METHODS:
        estimator = fit(history, name, best_depth)
        predicted = pd.Series(predict(estimator, test), index=test.index)
        report["test"][name] = scores(test.price, predicted)
        print("test", name, report["test"][name], flush=True)
        if name == selected:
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
    return fit(rows, selected, best_depth), report


def main():
    rows = pd.read_csv(DATA, parse_dates=["date"], keep_default_na=False)
    model, metrics = train(rows)
    metrics["data_sha256"] = hashlib.sha256(DATA.read_bytes()).hexdigest()
    OUT.mkdir(exist_ok=True)
    joblib.dump(model, OUT / "model.joblib", compress=3)
    metrics["model_sha256"] = hashlib.sha256((OUT / "model.joblib").read_bytes()).hexdigest()
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n")
    print(metrics["selected"], metrics["sizes"])


if __name__ == "__main__":
    main()
