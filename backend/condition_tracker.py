"""Records ONE event for each stretch of time a condition stays true (not one per frame).

Used for: head turned sideways, more than one face, face does not match the enrolled photo.
Pure Python (no Flask or database), so it is easy to test.
"""
from datetime import datetime

from ids import new_event_id


class ConditionTracker:
    def __init__(self, session_id, event_type, min_seconds, status="CONFIRMED"):
        self.session_id = session_id
        self.event_type = event_type
        self.min_seconds = min_seconds
        self.status = status
        self.start = None
        self.details = {}

    def update(self, active, ts, details=None):
        """Feed one sample. Returns a list with one finished event, or an empty list."""
        if active:
            if self.start is None:
                self.start, self.details = ts, {}
            for key, value in (details or {}).items():       # keep the largest value seen
                if not isinstance(value, (int, float)) or value > self.details.get(key, value - 1):
                    self.details[key] = value
            return []
        return self.finish(ts)

    def finish(self, end):
        """Close the open stretch (the condition ended, or monitoring stopped)."""
        if self.start is None:
            return []
        start, details, self.start, self.details = self.start, self.details, None, {}
        seconds = (end - start).total_seconds()
        if seconds < self.min_seconds:
            return []                                        # too short to count
        return [{"event_id": new_event_id(), "session_id": self.session_id,
                 "event_type": self.event_type, "event_timestamp": start, "end_time": end,
                 "duration_seconds": round(seconds, 1), "confidence": None,
                 "status": self.status, "details": {"source": "vision", **details}}]

    def to_dict(self):
        return {"start": self.start.isoformat() if self.start else None, "details": self.details}

    @classmethod
    def from_dict(cls, session_id, event_type, min_seconds, status, data):
        tracker = cls(session_id, event_type, min_seconds, status)
        if data and data.get("start"):
            tracker.start = datetime.fromisoformat(data["start"])
            tracker.details = data.get("details") or {}
        return tracker