import gzip
import pandas as pd
from prepare import DATA, ROOT, derive


def populate(conn):
    conn.execute((ROOT / "sql/layers.sql").read_text())
    conn.execute("TRUNCATE raw.vehicle")
    with gzip.open(DATA.with_name("source.csv.gz"), "rb") as source:
        with conn.cursor().copy("COPY raw.vehicle FROM STDIN WITH (FORMAT CSV, HEADER true)") as sink:
            while chunk := source.read(1024 * 1024):
                sink.write(chunk)
    conn.execute("SELECT features.backfill('2026-11-02')")


def training_rows(conn):
    query = """SELECT f.*, c.price, c.region FROM features.vehicle f
               JOIN cleaned.vehicle c USING(id) ORDER BY f.date, f.id"""
    rows = pd.DataFrame(conn.execute(query).fetchall())
    rows["date"] = pd.to_datetime(rows.date)
    expected = derive(rows)
    if not rows[["age", "annual_miles"]].equals(expected[["age", "annual_miles"]]):
        raise ValueError("SQL and API features differ")
    return rows
