import asyncio
import hashlib
from io import BytesIO

import pandas as pd
import pytest

from prepare import RAW
from test_api import request


def test_private_import(database):
    from raw_import import load_archive
    source = BytesIO()
    values = {key: "" for key in RAW}
    values.update(id="003", model=" F-150 ", region="North", VIN="ABC", price="NA")
    pd.DataFrame([values]).to_csv(source, index=False, compression="zip")
    digest = hashlib.sha256(source.getvalue()).hexdigest()
    with database.transaction(force_rollback=True):
        for _ in range(2):
            assert load_archive(database, BytesIO(source.getvalue()), digest) == 1
        with pytest.raises(ValueError, match="SHA-256"):
            load_archive(database, BytesIO(b"wrong"), digest)
        assert database.execute("SELECT * FROM raw.vehicle_full").fetchall() == [
            {key.lower(): val for key, val in values.items()}
        ]


def test_lost_snapshot(database, monkeypatch):
    import store
    monkeypatch.setattr(store, "KEY", "testing:missing:snapshot")
    assert asyncio.run(request("/features/7976959764")).status_code == 503
    assert asyncio.run(request("/health")).status_code == 503
