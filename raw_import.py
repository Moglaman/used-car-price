import csv
import hashlib
import sys
import tempfile

import pandas as pd

from db import connect
from prepare import RAW

SHA256 = "729dc4d4d87013d6ec0645b79041b04b98f42f06794a94acfbb3dabffb613151"


def load_archive(conn, stream, expected=SHA256):
    with tempfile.TemporaryFile() as archive:
        digest = hashlib.sha256()
        while block := stream.read(1024 * 1024):
            digest.update(block)
            archive.write(block)
        if digest.hexdigest() != expected:
            raise ValueError("SHA-256: нужен исходный ZIP версии 11")
        archive.seek(0)
        columns = ", ".join(f"{key} text" for key in RAW)
        conn.execute(f"CREATE TABLE IF NOT EXISTS raw.vehicle_full ({columns})")
        conn.execute("TRUNCATE raw.vehicle_full")
        count = 0
        with conn.cursor().copy("COPY raw.vehicle_full FROM STDIN WITH (FORMAT CSV)") as copy:
            for part in pd.read_csv(archive, compression="zip", usecols=RAW, dtype=str,
                                    na_filter=False, chunksize=5000):
                copy.write(part[RAW].to_csv(index=False, header=False, quoting=csv.QUOTE_ALL))
                count += len(part)
        return count


if __name__ == "__main__":
    with connect() as db:
        total = load_archive(db, sys.stdin.buffer)
    print("raw.vehicle_full:", total, "rows,", len(RAW), "columns")
