import json
import os
import sys
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from redis import Redis

from prepare import DATA, STATES


URL = "https://en.wikipedia.org/wiki/List_of_states_and_territories_of_the_United_States"
SNAPSHOT = DATA.with_name("states.json")
KEY = "vehicles:v11:2026-11-02"


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    result = {}
    for table in soup.select("table.wikitable"):
        header = table.select_one("tr")
        if not header or "2020" not in header.get_text():
            continue
        for row in table.select("tr")[2:]:
            values = [c.get_text(strip=True) for c in row.select("td, th")]
            if len(values) >= 8 and values[1].lower() in STATES:
                result[values[1].lower()] = {
                    "name": values[0].split("[")[0],
                    "population": int(values[-5].replace(",", ""))
                }
    if set(result) != set(STATES) or result["tx"]["population"] != 29145505:
        raise ValueError("Check state table format or census year")
    return result


def states():
    return json.loads(SNAPSHOT.read_text())["states"]


def cache():
    return Redis.from_url(os.environ["REDIS_URL"], socket_timeout=5, socket_connect_timeout=3)


def lookup(vehicle_id):
    client = cache()
    raw = client.hget(KEY, str(vehicle_id))
    if raw is None:
        check_snapshot(client)
        return None
    return json.loads(raw)


def check_snapshot(client=None):
    if not (client or cache()).exists(KEY):
        from redis.exceptions import RedisError
        raise RedisError("Снимок Redis не загружен")


def materialize(conn):
    conn.execute("CREATE SCHEMA IF NOT EXISTS enriched")
    conn.execute("""CREATE TABLE IF NOT EXISTS enriched.states
        (state text PRIMARY KEY, state_name text, population_2020 integer)""")
    with conn.cursor() as cur:
        cur.executemany("""INSERT INTO enriched.states VALUES (%s,%s,%s)
          ON CONFLICT(state) DO UPDATE SET state_name=excluded.state_name,
          population_2020=excluded.population_2020""",
          [(k, v["name"], v["population"]) for k,v in states().items()])
    conn.execute("""CREATE OR REPLACE VIEW enriched.vehicle AS
        SELECT f.*, s.state_name, s.population_2020
        FROM features.vehicle f JOIN enriched.states s USING(state)""")
    redis = cache()
    pending = KEY + ":loading"
    redis.delete(pending)
    with conn.cursor(name="export_rows") as cursor:
        cursor.execute("SELECT id, row_to_json(v)::text AS doc FROM enriched.vehicle v")
        while batch := cursor.fetchmany(2000):
            redis.hset(pending, mapping={str(row["id"]): row["doc"] for row in batch})
    count = redis.hlen(pending)
    if not count or count != conn.execute("SELECT count(*) n FROM features.vehicle").fetchone()["n"]:
        raise ValueError("Incomplete feature set")
    redis.rename(pending, KEY)
    return count


if __name__ == "__main__":
    if "--refresh" in sys.argv:
        with urlopen(Request(URL, headers={"User-Agent": "InnopolisCarStudy/1.0"}), timeout=20) as res:
            data = parse(res.read())
        SNAPSHOT.write_text(json.dumps({"source": URL, "states": data}, indent=2)+"\n")
    else:
        from db import connect
        with connect() as connection:
            print("Online features:", materialize(connection))
