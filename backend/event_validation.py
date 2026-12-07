from datetime import datetime, timedelta, timezone

from presence_tracker import SAMPLE_STATES

ALLOWED_EVENT_TYPES = {
    "TAB_SWITCH",
    "MONITORING_STARTED", "MONITORING_STOPPED", "MONITORING_INTERRUPTED",
    "FACE_PRESENT", "FACE_ABSENT", "DETECTION_UNAVAILABLE",
    "FULLSCREEN_EXIT", "COPY_PASTE", "MULTIPLE_FACES", "HEAD_TURN", "FACE_MISMATCH",
    "PROHIBITED_KEY", "NOISE", "PHONE_DETECTED",
    "EXAM_SUBMITTED", "PROCTOR_WARNING", "EXAM_TERMINATED",
}


def normalize_event_type(event_type):
    return str(event_type).strip().upper()


def parse_timestamp(value):
    """ISO text -> naive UTC datetime. Text without a timezone is treated as UTC."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        text = value.strip().replace("Z", "+00:00").replace("z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as error:
            raise ValueError("Invalid timestamp") from error
    else:
        raise ValueError("Invalid timestamp")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def check_not_future(dt, max_skew_s=300, now=None):
    """Reject times far in the future (a wrong clock). Small clock skew is allowed."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    if dt > now + timedelta(seconds=max_skew_s):
        raise ValueError("Timestamp is too far in the future")


def validate_event(session_id, event_type, details):
    if not session_id or len(str(session_id)) > 64:
        return False, "Session ID is required (max 64 characters)"
    if not event_type:
        return False, "Event type is required"
    if normalize_event_type(event_type) not in ALLOWED_EVENT_TYPES:
        return False, "Unsupported event type"
    if not isinstance(details, dict):
        return False, "Details must be a dictionary"
    return True, "Event is valid"


def validate_sample(data, max_skew_s=300, now=None):
    """Validate one detection sample from the computer-vision component.

    Returns (ok, message, cleaned). cleaned has: state, timestamp, confidence, reason.
    """
    if not isinstance(data, dict):
        return False, "Body must be a JSON object", None

    state = str(data.get("state", "")).strip().upper()
    if state not in SAMPLE_STATES:
        return False, "state must be one of: " + ", ".join(SAMPLE_STATES), None

    try:
        ts = (parse_timestamp(data["timestamp"]) if data.get("timestamp")
              else now or datetime.now(timezone.utc).replace(tzinfo=None))
        check_not_future(ts, max_skew_s, now)
    except ValueError as error:
        return False, str(error), None

    confidence = data.get("confidence")
    if confidence is not None:
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) \
                or not 0.0 <= float(confidence) <= 1.0:
            return False, "confidence must be a number between 0 and 1", None
        confidence = float(confidence)

    reason = data.get("reason")
    if reason is not None and (not isinstance(reason, str) or len(reason) > 100):
        return False, "reason must be text (max 100 characters)", None

    return True, "Sample is valid", {
        "state": state, "timestamp": ts, "confidence": confidence, "reason": reason}