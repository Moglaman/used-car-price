import argparse
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "cars.csv"
OPTIONAL = ["state", "condition", "fuel", "transmission", "type", "drive", "cylinders", "title_status"]
CATEGORIES = ["manufacturer", "model", *OPTIONAL]
FEATURES = ["year", "odometer", *CATEGORIES]
COLUMNS = ["id", "region", *FEATURES, "price", "date"]
RAW = COLUMNS[:-1] + ["VIN", "posting_date", "odometer_broken", "odometer_rolled_over"]
STATES = "al ak az ar ca co ct de dc fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy".split()


def derive(rows):
    year = pd.to_datetime(rows["date"]).dt.year if "date" in rows else 2026
    age = (year - rows.year).clip(lower=0)
    return rows.assign(age=age, annual_miles=rows.odometer / age.clip(lower=1))


def clean(rows, audit=None):
    df = rows.copy()
    for col in CATEGORIES:
        df[col] = df[col].astype("string").str.strip().str.lower().str.replace(r"\s+", " ", regex=True).replace("", pd.NA)
    df["date"] = pd.to_datetime(df.posting_date.str[:10], format="%Y-%m-%d", errors="coerce")
    numbers = ["id", "price", "year", "odometer"]
    for col in numbers + ["odometer_broken", "odometer_rolled_over"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=numbers + ["manufacturer", "model", "region", "date", "state"])
    if audit is not None:
        audit["complete"] = len(df)
    advertising = df.model.str.contains(
        r"@|http|\$|\d+\s*(?:down|obo)|\d{3}\D{0,5}\d{3}\D{0,5}\d{4}|\d{7,}|[a-hj-npr-z0-9]{17}"
        r"|\b(?:call|text|phone|contact|ask for|cell|www|email|mailto)\b"
    )
    df = df.loc[
        ~advertising &
        df.state.isin(STATES) & (df.odometer_broken == 0) & (df.odometer_rolled_over == 0)
        & df.odometer.between(100, 500000) & df.year.between(1900, 2026)
        & df.price.between(500, 200000) & df[numbers].mod(1).eq(0).all(axis=1)
    ].sort_values(["posting_date", "id"])
    df[OPTIONAL] = df[OPTIONAL].fillna("unknown")
    if audit is not None:
        audit["plausible"] = len(df)
    vin = df.VIN.astype("string").str.strip().str.upper()
    valid = vin.str.fullmatch("[A-HJ-NPR-Z0-9]{17}", na=False)
    duplicate = (valid & vin.duplicated()) | df.id.duplicated()
    key = ["manufacturer", "model", "year", "odometer", "state"]
    first_missing = (~valid).groupby([df[c] for c in key]).transform("first")
    duplicate |= df.duplicated(key) & (~valid | first_missing)
    result = df.loc[~duplicate, COLUMNS].astype(dict.fromkeys(numbers, int))
    return result.reset_index(drop=True)


def split(rows):
    early = rows.date < "2026-10-20"
    late = rows.date >= "2026-10-27"
    return rows[early], rows[~early & ~late], rows[late]


def prepare(source, target):
    raw = pd.read_csv(source, usecols=RAW, dtype=str)
    audit = {"raw": len(raw), "missing": raw[RAW].isna().sum().to_dict()}
    cars = clean(raw, audit)
    target.parent.mkdir(exist_ok=True, parents=True)
    raw.drop(columns=["VIN", "model", "region"]).to_csv(
        target.with_name("source.csv.gz"), index=False, compression={"method": "gzip", "mtime": 0}
    )
    if any(part.empty for part in split(cars)):
        raise ValueError("Нужен архив Craigslist v11 с датами сентября–ноября 2026 г.")
    audit.update(clean=len(cars), manufacturers=cars.manufacturer.nunique(),
                 states=cars.state.nunique(), pairs=cars.groupby(["manufacturer", "model"]).ngroups)
    target.parent.mkdir(exist_ok=True, parents=True)
    cars.to_csv(target, index=False)
    report = json.dumps(audit, indent=2)
    target.with_name("audit.json").write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    prepare(args.archive, args.out)
