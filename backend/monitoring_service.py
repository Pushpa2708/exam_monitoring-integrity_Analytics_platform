"""Monitoring start/stop, sample processing, summaries and interrupted sessions."""
import logging

from sqlalchemy import func

from database import db
from events import create_event, insert_event, publish_event
from models import Event, ExamSession, MonitoringSummary, utcnow
import vision_service
from presence_tracker import ABSENT, PRESENT, UNAVAILABLE, PresenceTracker

log = logging.getLogger("examguard")


def _tracker(session, cfg):
    threshold = session.exam.absence_threshold_s if session.exam else cfg["ABSENCE_THRESHOLD_S"]
    return PresenceTracker.from_dict(
        session.session_id, session.tracker_state, threshold, cfg["MIN_CONFIDENCE"])


def _save_all(events):
    """Insert events without committing; return those that were really new."""
    return [e for e in events if insert_event(e, commit=False)]


def start_monitoring(session, cfg, now=None):
    """Start monitoring. Returns False if it was already active (duplicate request)."""
    if session.monitoring_status == "ACTIVE" or session.exam_status in ("SUBMITTED", "AUTO_SUBMITTED", "TERMINATED"):
        return False                           # already running, or the exam has ended
    now = now or utcnow()
    session.monitoring_status = "ACTIVE"
    session.monitoring_started_at = now
    session.monitoring_stopped_at = None
    session.last_sample_at = None
    session.last_seen_at = now
    session.tracker_state = None
    event = create_event(session.session_id, "MONITORING_STARTED", {}, timestamp=now)
    insert_event(event, commit=False)
    db.session.commit()
    publish_event(event)
    log.info("Monitoring started: %s", session.session_id)
    return True


def record_sample(session, cfg, sample):
    """Process one validated sample. Returns (accepted, new_event_dicts)."""
    ts = sample["timestamp"]
    if session.last_sample_at is not None and ts <= session.last_sample_at:
        return False, []                       # duplicate or out-of-order sample
    tracker = _tracker(session, cfg)
    produced = tracker.add_sample(sample["state"], ts, sample["confidence"], sample["reason"])
    saved = _save_all(produced)
    session.tracker_state = tracker.to_dict()  # new dict, so the JSON change is saved
    session.last_sample_at = ts
    session.last_seen_at = utcnow()
    db.session.commit()
    for event in saved:
        publish_event(event)
        log.info("Event %s %s %.1fs %s", event["event_id"], event["event_type"],
                 event["duration_seconds"], event["status"])
    return True, saved


def _build_summary(session, reason):
    rows = (db.session.query(Event.event_type, Event.status, func.count(),
                             func.coalesce(func.sum(Event.duration_seconds), 0.0))
            .filter(Event.session_id == session.session_id)
            .group_by(Event.event_type, Event.status).all())
    s = {"total_events": 0, "face_absent_count": 0, "face_absent_seconds": 0.0,
         "face_present_seconds": 0.0, "detection_unavailable_count": 0,
         "detection_unavailable_seconds": 0.0, "uncertain_count": 0}
    for etype, status, count, seconds in rows:
        s["total_events"] += count
        if status == "UNCERTAIN":
            s["uncertain_count"] += count
        if etype == ABSENT:
            s["face_absent_count"] += count
            s["face_absent_seconds"] += seconds
        elif etype == PRESENT:
            s["face_present_seconds"] += seconds
        elif etype == UNAVAILABLE:
            s["detection_unavailable_count"] += count
            s["detection_unavailable_seconds"] += seconds
    row = db.session.get(MonitoringSummary, session.session_id) or MonitoringSummary(
        session_id=session.session_id)
    row.end_reason = reason
    row.generated_at = utcnow()
    for key, value in s.items():
        setattr(row, key, round(value, 1) if isinstance(value, float) else value)
    db.session.add(row)
    return row


def summary_to_dict(row):
    if row is None:
        return None
    return {"end_reason": row.end_reason, "total_events": row.total_events,
            "face_absent_count": row.face_absent_count,
            "face_absent_seconds": row.face_absent_seconds,
            "face_present_seconds": row.face_present_seconds,
            "detection_unavailable_count": row.detection_unavailable_count,
            "detection_unavailable_seconds": row.detection_unavailable_seconds,
            "uncertain_count": row.uncertain_count}


def _close(session, cfg, end, reason):
    """Close the open interval, write the end event and the summary."""
    tracker = _tracker(session, cfg)
    produced = _save_all(tracker.finish(end)) + vision_service.finish(session, end)
    stop_type = "MONITORING_STOPPED" if reason == "stopped" else "MONITORING_INTERRUPTED"
    stop_event = create_event(session.session_id, stop_type, {"reason": reason}, timestamp=end)
    insert_event(stop_event, commit=False)
    session.tracker_state = None
    session.monitoring_status = "STOPPED" if reason == "stopped" else "INTERRUPTED"
    session.monitoring_stopped_at = end
    db.session.flush()
    _build_summary(session, reason)
    db.session.commit()
    for event in produced + [stop_event]:
        publish_event(event)
    log.info("Monitoring %s: %s", session.monitoring_status.lower(), session.session_id)


def stop_monitoring(session, cfg, now=None):
    """Stop monitoring. Returns False if there was nothing to stop (duplicate request)."""
    if session.monitoring_status != "ACTIVE":
        return False
    end = now or utcnow()
    if session.last_sample_at and end < session.last_sample_at:
        end = session.last_sample_at
    _close(session, cfg, end, "stopped")
    return True


def interrupt_if_stale(session, cfg, now=None):
    """If samples stopped arriving, close the session as INTERRUPTED. Returns True if closed."""
    if session.monitoring_status != "ACTIVE":
        return False
    now = now or utcnow()
    last = session.last_seen_at or session.last_sample_at or session.monitoring_started_at
    if last and (now - last).total_seconds() > cfg["STALE_AFTER_S"]:
        _close(session, cfg, last, "interrupted")
        return True
    return False