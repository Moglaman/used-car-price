import json
import os
import sys
import time
from uuid import uuid4

TOPIC = "cars-v11"


def deliver(data, write, acknowledge):
    write(data)
    acknowledge()


def save(row):
    from db import connect
    with connect() as conn:
        conn.execute("""INSERT INTO streaming.events(id, payload) VALUES (%s, %s::jsonb)
                        ON CONFLICT(id) DO NOTHING""", (row["id"], json.dumps(row)))


def replay(limit=10):
    from kafka import KafkaConsumer, KafkaProducer
    from kafka.structs import OffsetAndMetadata
    from db import connect
    if not 1 <= limit <= 1000:
        raise ValueError("1..1000")
    with connect() as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS streaming")
        conn.execute("""CREATE TABLE IF NOT EXISTS streaming.events
                     (id bigint PRIMARY KEY, payload jsonb NOT NULL,
                      received_at timestamptz NOT NULL DEFAULT now())""")
        rows = conn.execute("""SELECT id, manufacturer, model, state, year, odometer,
                             age, annual_miles FROM features.vehicle ORDER BY id LIMIT %s""",
                            (limit,)).fetchall()
    batch = uuid4().hex
    broker = os.environ["KAFKA_BOOTSTRAP"]
    producer = KafkaProducer(bootstrap_servers=broker, acks="all", retries=5,
                             max_in_flight_requests_per_connection=1, linger_ms=10)
    try:
        futures = [producer.send(TOPIC, key=row["state"].encode(),
                                 value=json.dumps({"batch": batch, "row": row}).encode())
                   for row in rows]
        partitions = {future.get(timeout=30).partition for future in futures}
    finally:
        producer.close(timeout=10)
    consumer = KafkaConsumer(TOPIC, bootstrap_servers=broker, group_id="cars-writers-v1",
                             enable_auto_commit=False, auto_offset_reset="earliest")
    remaining = {row["id"] for row in rows}
    processed = 0
    deadline = time.monotonic() + 60
    try:
        while remaining:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Unconfirmed events: {len(remaining)}")
            for part, records in consumer.poll(timeout_ms=1000).items():
                for msg in records:
                    data = json.loads(msg.value)
                    offset = OffsetAndMetadata(msg.offset + 1, "", -1)
                    deliver(data["row"], save, lambda: consumer.commit({part: offset}))
                    processed += 1
                    if data["batch"] == batch:
                        remaining.discard(data["row"]["id"])
    finally:
        consumer.close()
    return {"sent": len(rows), "processed": processed, "partitions": sorted(partitions)}


if __name__ == "__main__":
    print(replay(int(sys.argv[1]) if len(sys.argv) > 1 else 10))
