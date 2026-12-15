import os

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from prepare import COLUMNS, DATA, OPTIONAL
from train import MILES_PER_YEAR, MILE_LIMIT, YEAR_LIMIT


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5)


def load(conn, rows):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cars (
            id bigint PRIMARY KEY, manufacturer text NOT NULL, model text NOT NULL,
            region text NOT NULL, year integer NOT NULL, odometer integer NOT NULL,
            price integer NOT NULL CHECK (price > 0), date date NOT NULL
        )
    """)
    for field in OPTIONAL:
        conn.execute(f"ALTER TABLE cars ADD COLUMN IF NOT EXISTS {field} text")
    conn.execute("CREATE INDEX IF NOT EXISTS car_lookup ON cars (manufacturer, model, year)")
    conn.execute("TRUNCATE cars")
    with conn.cursor().copy(f"COPY cars ({', '.join(COLUMNS)}) FROM STDIN") as stream:
        for row in rows[COLUMNS].itertuples(index=False, name=None):
            stream.write_row(row)


def similar(conn, manufacturer, model, year, odometer):
    return conn.execute("""
        SELECT *, abs(year - %s) * %s + abs(odometer - %s) AS distance
        FROM cars
        WHERE manufacturer = %s AND model = %s
          AND year BETWEEN %s AND %s AND odometer BETWEEN %s AND %s
        ORDER BY distance, date DESC, id LIMIT 5
    """, (year, MILES_PER_YEAR, odometer, manufacturer, model, year - YEAR_LIMIT,
          year + YEAR_LIMIT, odometer - MILE_LIMIT, odometer + MILE_LIMIT)).fetchall()


if __name__ == "__main__":
    from features import populate
    with connect() as connection:
        load(connection, pd.read_csv(DATA, keep_default_na=False))
        populate(connection)
