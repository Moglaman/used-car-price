import json
import pandas as pd
from prepare import CATEGORIES, DATA, derive


def describe(rows):
    num = derive(rows)[["year", "odometer", "age", "annual_miles", "price"]]
    dist = pd.cut(rows.price, [0,5000,10000,20000,40000,80000,200000])
    low, high = num.quantile(.25), num.quantile(.75)
    span = 1.5 * (high - low)
    return {
        "types": rows.dtypes.astype(str).to_dict(),
        "statistics": num.describe(percentiles=[.05,.25,.5,.75,.95]).round(2).to_dict(),
        "correlations": num.corr(method="spearman").round(4).to_dict(),
        "outside_iqr": ((num < low-span) | (num > high+span)).sum().to_dict(),
        "prices": dist.value_counts(sort=False).rename(index=str).to_dict(),
        "categories": {k: {"unique": rows[k].nunique(), "top": rows[k].value_counts().head(8).to_dict(),
                            "unknown": int(rows[k].eq("unknown").sum())} for k in CATEGORIES}
    }


if __name__ == "__main__":
    report = describe(pd.read_csv(DATA, keep_default_na=False))
    DATA.with_name("eda.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
