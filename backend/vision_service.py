"""Runs the condition trackers (head turn, multiple faces, face mismatch) for a session."""
from models import utcnow
from condition_tracker import ConditionTracker
from events import insert_event

# event type: (minimum seconds, status)
RULES = {"HEAD_TURN": (3, "CONFIRMED"), "MULTIPLE_FACES": (2, "CONFIRMED"),
         "FACE_MISMATCH": (3, "UNCERTAIN"), "PHONE_DETECTED": (2, "CONFIRMED")}      # the matcher is basic, so a mismatch is only a lead


def _trackers(session):
    saved = session.vision_state or {}
    return {t: ConditionTracker.from_dict(session.session_id, t, secs, status, saved.get(t))
            for t, (secs, status) in RULES.items()}


def update(session, ts, active, details=None):
    """active: {event_type: bool}. Saves finished events (no commit). Returns them."""
    trackers = _trackers(session)
    produced = []
    for event_type, tracker in trackers.items():
        produced += tracker.update(bool(active.get(event_type)), ts, (details or {}).get(event_type))
    session.vision_state = {t: tr.to_dict() for t, tr in trackers.items()}
    return [e for e in produced if insert_event(e, commit=False)]


def finish(session, end):
    """Close every open stretch when monitoring stops. Returns the saved events (no commit)."""
    trackers = _trackers(session)
    produced = []
    for tracker in trackers.values():
        produced += tracker.finish(end)
    session.vision_state = None
    return [e for e in produced if insert_event(e, commit=False)]