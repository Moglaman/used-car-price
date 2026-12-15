import json
import math
from time import perf_counter

import httpx

FORD = dict(manufacturer="ford", model="f-150", year=2019, odometer=75000,
            fuel="gas", condition="good", cylinders="6 cylinders", type="pickup",
            drive="4wd", title_status="clean", state="tx", transmission="automatic")


def measure(count=100):
    times = []
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=10) as client:
        for i in range(count + 5):
            start = perf_counter()
            result = client.post("/estimate", json=FORD).raise_for_status().json()
            elapsed = (perf_counter()-start)*1000
            if result["price_usd"] is None or len(result["similar"]) != 5:
                raise RuntimeError("Unexpected response")
            if i >= 5:
                times.append(elapsed)
        small = {k: FORD[k] for k in ("year","odometer","manufacturer","model")}
        short = client.post("/estimate", json=small).raise_for_status().json()
    return {"count": count, "warmup": 5, "p95_ms": round(sorted(times)[math.ceil(.95*count)-1], 2),
            "four_fields": short["price_usd"], "response": result}


if __name__ == "__main__":
    print(json.dumps(measure()))
