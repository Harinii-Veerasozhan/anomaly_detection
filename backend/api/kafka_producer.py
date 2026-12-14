"""Publishes incoming real-time records to Kafka."""
from __future__ import annotations

import json
import logging

from confluent_kafka import Producer

from . import config

log = logging.getLogger("backend.kafka")
_producer: Producer | None = None


def init_producer() -> None:
    global _producer
    _producer = Producer({
        "bootstrap.servers": config.KAFKA_BOOTSTRAP,
        "linger.ms": 20,
        "acks": "1",
        "client.id": "backend-ingest",
    })


def _delivery(err, msg) -> None:
    if err is not None:
        log.error("Kafka delivery failed for %s: %s", msg.topic(), err)


def publish(topic: str, key: str, value: dict) -> None:
    if _producer is None:
        raise RuntimeError("Kafka producer not started")
    _producer.produce(topic, key=key.encode("utf-8"), value=json.dumps(value).encode("utf-8"), callback=_delivery)
    _producer.poll(0)


def flush(timeout: float = 5.0) -> None:
    if _producer is not None:
        _producer.flush(timeout)
