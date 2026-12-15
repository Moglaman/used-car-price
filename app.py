from collections import Counter, deque
from math import ceil
from threading import Lock
from time import perf_counter
from redis.exceptions import RedisError
from store import check_snapshot, lookup

import hashlib
import json
from contextlib import asynccontextmanager

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from db import connect, similar
from prepare import DATA, OPTIONAL, STATES
from train import FEATURES, OUT, predict


class Car(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_to_lower=True)
    manufacturer: str = Field(min_length=1, max_length=50, examples=["Toyota"])
    model: str = Field(min_length=1, max_length=160, examples=["Camry"])
    year: int = Field(strict=True, ge=1900, le=2026, examples=[2018])
    odometer: int = Field(strict=True, ge=100, le=500000, description="Пробег в милях", examples=[90000])

    state: str = "unknown"
    condition: str = "unknown"
    fuel: str = "unknown"
    transmission: str = "unknown"
    type: str = "unknown"
    drive: str = "unknown"
    cylinders: str = "unknown"
    title_status: str = "unknown"

    @model_validator(mode="after")
    def check_options(self):
        for field in OPTIONAL:
            if getattr(self, field) not in OPTIONS[field]:
                raise ValueError(f"{field}: {', '.join(OPTIONS[field])}")
        self.model = " ".join(self.model.split())
        return self


OPTIONS = {
    "state": [*STATES, "unknown"],
    "condition": ["excellent", "fair", "good", "like new", "new", "salvage", "unknown"],
    "fuel": ["diesel", "electric", "gas", "hybrid", "other", "unknown"],
    "transmission": ["automatic", "manual", "other", "unknown"],
    "type": ["bus", "convertible", "coupe", "hatchback", "mini-van", "offroad", "other",
             "pickup", "sedan", "suv", "truck", "van", "wagon", "unknown"],
    "drive": ["4wd", "fwd", "rwd", "unknown"],
    "cylinders": [f"{i} cylinders" for i in (3, 4, 5, 6, 8, 10, 12)] + ["other", "unknown"],
    "title_status": ["clean", "lien", "missing", "parts only", "rebuilt", "salvage", "unknown"]
}


@asynccontextmanager
async def lifespan(app):
    report = json.loads((OUT / "metrics.json").read_text())
    for path, key in [(DATA, "data_sha256"), (OUT / "model.joblib", "model_sha256")]:
        if hashlib.sha256(path.read_bytes()).hexdigest() != report[key]:
            raise RuntimeError("Данные и модель не согласованы: запустите train.py")
    app.state.estimator = joblib.load(OUT / "model.joblib")
    app.state.metrics = report
    yield


app = FastAPI(title="Автомобили США", lifespan=lifespan,
              description="Цены предложений в USD, пробег в милях. Архив Craigslist 2026 года.")


@app.get("/catalog")
def catalog(manufacturer: str = ""):
    with connect() as conn:
        if manufacturer:
            rows = conn.execute("""
                SELECT model, count(*) AS n FROM cars WHERE manufacturer = %s
                GROUP BY model ORDER BY n DESC, model
            """, (manufacturer.strip().lower(),))
            return {"models": {r["model"]: r["n"] for r in rows}}
        rows = conn.execute("SELECT DISTINCT manufacturer FROM cars ORDER BY manufacturer")
        return {"manufacturers": [r["manufacturer"] for r in rows], "options": OPTIONS}


@app.get("/health")
def health():
    try:
        check_snapshot()
    except RedisError as err:
        raise HTTPException(503, "Проверьте Redis и запустите store.py") from err
    with connect() as conn:
        return conn.execute("SELECT count(*) AS rows FROM cars").fetchone()


@app.get("/metrics")
def metrics():
    return app.state.metrics


def estimate_result(car, examples, estimator, report):
    result = {"as_of": report["as_of"], "similar": examples, "price_usd": None}
    if len(examples) < 3:
        return result | {"reason": "Недостаточно аналогов: нужно хотя бы три."}
    features = pd.DataFrame([car], columns=FEATURES)
    price = predict(estimator, features)[0]
    return result | {"price_usd": round(float(price)), "method": report["selected"]}


@app.post("/estimate", summary="Оценить цену предложения и найти до пяти аналогов")
def estimate(car: Car):
    query = car.model_dump()
    with connect() as conn:
        pair = (car.manufacturer, car.model)
        if not conn.execute("SELECT 1 FROM cars WHERE manufacturer=%s AND model=%s LIMIT 1", pair).fetchone():
            raise HTTPException(422, "Неизвестная пара марки и модели. Проверьте /catalog")
        examples = similar(conn, *pair, car.year, car.odometer)
    result = estimate_result(query, examples, app.state.estimator, app.state.metrics)
    if result["price_usd"] is None:
        with lock:
            counts["refused"] += 1
    return result


lock = Lock()
counts = Counter()
latencies = deque(maxlen=1000)


@app.middleware("http")
async def observe(request, call_next):
    if request.url.path != "/estimate":
        return await call_next(request)
    start, status = perf_counter(), 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        with lock:
            counts[str(status)] += 1
            latencies.append((perf_counter()-start)*1000)


@app.get("/monitor")
def monitor():
    with lock:
        durations = sorted(latencies)
        return {"status": {k: v for k,v in counts.items() if k.isdigit()},
                "refused": counts["refused"], "window": len(durations),
                "p95_ms": round(durations[ceil(.95*len(durations))-1], 2) if durations else None}


@app.get("/features/{vehicle_id}")
def online(vehicle_id: int):
    try:
        row = lookup(vehicle_id)
    except RedisError as err:
        raise HTTPException(503, "Redis недоступен") from err
    if row is None:
        raise HTTPException(404, "Нет признаков для такого объявления")
    return row
