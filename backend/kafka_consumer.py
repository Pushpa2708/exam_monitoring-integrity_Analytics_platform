"""
It reads events from the 'exam-events' topic and saves them in the database.
It is safe to run together with the normal API path: the event_id is the primary
key, so an event that already exists is skipped.
"""
import json
import os
from dotenv import load_dotenv
load_dotenv() 

from kafka import KafkaConsumer

from app import create_app
from event_validation import parse_timestamp
from events import insert_event
from logging_config import logger

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
TOPIC = os.getenv("KAFKA_TOPIC", "exam-events")
TIME_FIELDS = ("event_timestamp", "received_at", "end_time")
COLUMNS = ("event_id", "session_id", "event_type", "event_timestamp", "received_at", "end_time",
           "duration_seconds", "confidence", "status", "details")


def save_from_message(message_value):
    """Convert one Kafka message to an event and save it. Returns True if it was new."""
    event = {key: message_value.get(key) for key in COLUMNS}
    for key in TIME_FIELDS:
        event[key] = parse_timestamp(event[key]) if event[key] else None
    event["details"] = event["details"] or {}
    return insert_event(event)


def main():
    app = create_app()
    consumer = KafkaConsumer(
    TOPIC,
    bootstrap_servers=BOOTSTRAP,
    group_id="evidence-saver",
    auto_offset_reset="earliest",
    enable_auto_commit=False,
    value_deserializer=lambda m: json.loads(m.decode("utf-8"))
)
    logger.info("Consumer listening on topic %s", TOPIC)
    with app.app_context():
     for message in consumer:
        try:
            new = save_from_message(message.value)

            logger.info(
                "Consumed %s (%s)",
                message.value.get("event_id"),
                "saved" if new else "already existed"
            )

            consumer.commit()

        except Exception:
            logger.exception("Could not save message from Kafka")


if __name__ == "__main__":
    main()