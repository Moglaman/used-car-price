import asyncio

import httpx
import pytest

CAR = dict(manufacturer="Toyota", model="Camry", year=2018, odometer=90000)


async def request(path, body=None):
    from app import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        if body is None:
            return await client.get(path)
        return await client.post(path, json=body)


@pytest.mark.parametrize("bad", [
    {"year": 2027}, {"year": 1899}, {"odometer": -1},
    {"manufacturer": ""}, {"model": "  "}, {"state":"xx"}, {"fuel":"coal"}, {"price": 1000}
])
def test_bad_request(bad):
    assert asyncio.run(request("/estimate", CAR | bad)).status_code == 422


def test_monitoring_records_rejected_request():
    asyncio.run(request("/estimate", {"year": 1800}))
    log = asyncio.run(request("/monitor"))
    assert log.status_code == 200 and log.json()["status"]["422"] > 0
    assert log.json()["p95_ms"] >= 0


def test_not_enough_examples():
    from app import estimate_result
    for examples in ([], [{"id": 10}], [{"id": 7}, {"id": 8}]):
        result = estimate_result(CAR, examples, None, {"as_of": "2026-11-02"})
        assert result["price_usd"] is None and result["reason"]
        assert result["similar"] == examples


def test_live_app(database):
    asyncio.run(check_app())


async def check_app():
    from app import app, lifespan
    async with lifespan(app):
        assert (await request("/health")).json()["rows"] == 161213
        assert (await request("/metrics")).json()["sizes"]["test"] > 30000
        response = await request("/estimate", CAR)
        assert response.status_code == 200
        answer = response.json()
        assert answer["price_usd"] > 0
        assert len(answer["similar"]) == 5
        assert all(x["model"] == "camry" for x in answer["similar"])
        assert [x["distance"] for x in answer["similar"]] == sorted(
            x["distance"] for x in answer["similar"]
        )
        rare = await request("/estimate", CAR | {"year": 2026, "odometer": 299999})
        assert rare.json()["price_usd"] is None and rare.json()["reason"]
        assert [x["id"] for x in rare.json()["similar"]] == [7988982498]
        empty = await request("/estimate", CAR | {"year": 2026, "odometer": 500000})
        assert empty.json()["price_usd"] is None and empty.json()["similar"] == []

        for changes in ({"manufacturer": "Honda"}, {"model": "not a car"}):
            assert (await request("/estimate", CAR | changes)).status_code == 422
        catalog = (await request("/catalog?manufacturer=ford")).json()
        assert "f-150" in catalog["models"]
        full = await request("/estimate", dict(
            manufacturer="Ford", model="F-150", year=2019, odometer=75000,
            fuel="gas", condition="good", cylinders="6 cylinders", type="pickup",
            drive="4wd", title_status="clean", state="TX", transmission="automatic"))
        assert full.status_code == 200 and full.json()["price_usd"] == 24589
        assert (await request("/features/7976959764")).json()["age"] == 7
        assert (await request("/features/0")).status_code == 404
        assert (await request("/monitor")).json()["refused"] >= 2
        assert all(r["manufacturer"] == "ford" and "state" in r for r in full.json()["similar"])


def test_full_spec_normalization():
    from app import Car
    car = Car(**(CAR | {"state":"TX","drive":"FWD","type":"Sedan"}))
    assert car.state == "tx" and car.drive == "fwd" and car.type == "sedan"
    assert car.fuel == "unknown"
