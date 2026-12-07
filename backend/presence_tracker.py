"""Turns a stream of sampled detection results into a few interval events.

Rules (this is the Events & Evidence part of Sprint 3):
- One event per state change, never one per frame or sample.
- A face absence shorter than the threshold is ignored.
- DETECTION_UNAVAILABLE (webcam or detector problem) is a separate state
  and is always UNCERTAIN. It is not the same as a confirmed absence.
- Low detector confidence makes an event UNCERTAIN.
- Pure Python: no Flask or database here, so it is easy to test.
"""
from datetime import datetime

from ids import new_event_id

PRESENT = "FACE_PRESENT"
ABSENT = "FACE_ABSENT"
UNAVAILABLE = "DETECTION_UNAVAILABLE"
SAMPLE_STATES = (PRESENT, ABSENT, UNAVAILABLE)
MIN_INTERVAL_S = 0.5


def _iso(dt):
    return dt.isoformat() if dt else None


def _from_iso(text):
    return datetime.fromisoformat(text) if text else None


class PresenceTracker:
    def __init__(self, session_id, absence_threshold_s=5.0, min_confidence=0.6):
        self.session_id = session_id
        self.absence_threshold_s = absence_threshold_s
        self.min_confidence = min_confidence
        self.state = None            # current state
        self.start = None            # when the current state began
        self.confs = []              # detector confidences seen in this state
        self.reason = None           # why detection is unavailable, if given
        self.pending_since = None    # possible absence that is not confirmed yet
        self.pending_confs = []

    # ---- main entry point -------------------------------------------------
    def add_sample(self, state, ts, confidence=None, reason=None):
        """Feed one sample. Returns the list of finished events (usually empty)."""
        if state not in SAMPLE_STATES:
            raise ValueError(f"Unknown state: {state}")

        if state == ABSENT and self.state == PRESENT:
            # Wait: a short absence (looking down, a blink of the detector) is ignored.
            if self.pending_since is None:
                self.pending_since, self.pending_confs = ts, []
            if confidence is not None:
                self.pending_confs.append(float(confidence))
            if (ts - self.pending_since).total_seconds() < self.absence_threshold_s:
                return []
            # Confirmed: the absence began when the first absent sample arrived.
            began, confs = self.pending_since, list(self.pending_confs)
            self.pending_since, self.pending_confs = None, []
            events = self._collect(self._close(began))
            self.state, self.start, self.confs, self.reason = ABSENT, began, confs, reason
            return events

        self.pending_since, self.pending_confs = None, []   # the face came back in time
        events = []
        if state != self.state:
            events = self._collect(self._close(ts)) if self.state is not None else []
            self.state, self.start, self.confs, self.reason = state, ts, [], None
        if confidence is not None:
            self.confs.append(float(confidence))
        if reason and not self.reason:
            self.reason = reason
        return events

    def finish(self, end):
        """Close the open interval when monitoring stops or is interrupted."""
        events = self._collect(self._close(end)) if self.state is not None else []
        self.state, self.start, self.confs, self.reason = None, None, [], None
        self.pending_since, self.pending_confs = None, []
        return events

    # ---- helpers ----------------------------------------------------------
    @staticmethod
    def _collect(event):
        return [event] if event else []

    def _close(self, end):
        duration = (end - self.start).total_seconds()
        if duration < MIN_INTERVAL_S:
            return None                       # a fraction of a second is noise, not evidence
        if self.state == ABSENT and duration < self.absence_threshold_s:
            return None                       # too short to count as an absence
        confidence = sum(self.confs) / len(self.confs) if self.confs else None
        uncertain = (self.state == UNAVAILABLE
                     or (confidence is not None and confidence < self.min_confidence))
        details = {"source": "presence_tracker", "samples": len(self.confs)}
        if self.reason:
            details["reason"] = self.reason
        return {
            "event_id": new_event_id(),
            "session_id": self.session_id,
            "event_type": self.state,
            "event_timestamp": self.start,
            "end_time": end,
            "duration_seconds": round(duration, 1),
            "confidence": round(confidence, 2) if confidence is not None else None,
            "status": "UNCERTAIN" if uncertain else "CONFIRMED",
            "details": details,
        }

    # ---- save and restore between HTTP requests ---------------------------
    def to_dict(self):
        return {"state": self.state, "start": _iso(self.start), "confs": self.confs,
                "reason": self.reason, "pending_since": _iso(self.pending_since),
                "pending_confs": self.pending_confs}

    @classmethod
    def from_dict(cls, session_id, data, absence_threshold_s=5.0, min_confidence=0.6):
        tracker = cls(session_id, absence_threshold_s, min_confidence)
        if data:
            tracker.state = data.get("state")
            tracker.start = _from_iso(data.get("start"))
            tracker.confs = list(data.get("confs") or [])
            tracker.reason = data.get("reason")
            tracker.pending_since = _from_iso(data.get("pending_since"))
            tracker.pending_confs = list(data.get("pending_confs") or [])
        return tracker