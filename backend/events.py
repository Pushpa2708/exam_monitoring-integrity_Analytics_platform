"""Create, save and publish events."""
import logging

from flask import current_app
from sqlalchemy.exc import IntegrityError

import kafka_client
from database import db
from event_validation import normalize_event_type
from ids import new_event_id
from models import Event, utcnow

log = logging.getLogger("examguard")


def create_event(session_id, event_type, details=None, *, event_id=None, timestamp=None,
                 end_time=None, duration_seconds=None, confidence=None, status=None):
    """Build an event dict (not saved yet). All times are UTC."""
    return {
        "event_id": event_id or new_event_id(),
        "session_id": session_id,
        "event_type": normalize_event_type(event_type),
        "event_timestamp": timestamp or utcnow(),
        "received_at": utcnow(),
        "end_time": end_time,
        "duration_seconds": duration_seconds,
        "confidence": confidence,
        "status": status,
        "details": details or {},
    }


def insert_event(event, commit=True):
    """Add an event to the database. Returns False if the event_id already exists."""
    if event.get("received_at") is None:
        event["received_at"] = utcnow()          
    if db.session.get(Event, event["event_id"]) is not None:
        return False
    db.session.add(Event(**event))
    if commit:
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return False
    return True


def _iso(dt):
    return dt.isoformat(timespec="milliseconds") + "Z" if dt else None


def event_to_dict(row):
    """Database row -> JSON-safe dict (times as ISO text with Z)."""
    return {
        "event_id": row.event_id,
        "session_id": row.session_id,
        "event_type": row.event_type,
        "event_timestamp": _iso(row.event_timestamp),
        "end_time": _iso(row.end_time),
        "duration_seconds": row.duration_seconds,
        "confidence": row.confidence,
        "status": row.status,
        "received_at": _iso(row.received_at),
        "details": row.details or {},
    }


def to_wire(event):
    """Event dict -> JSON-safe dict for Kafka."""
    wire = dict(event)
    for key in ("event_timestamp", "received_at", "end_time"):
        wire[key] = _iso(event.get(key))
    return wire


def publish_event(event):
    """Send a copy to Kafka when USE_KAFKA=true. The database stays the source of truth."""
    if not current_app.config.get("USE_KAFKA"):
        return
    if kafka_client.send_event(to_wire(event)):
        log.info("Event sent to Kafka: %s", event["event_id"])
    else:
        log.warning("Kafka send failed (event already saved in the database): %s",
                    event["event_id"])