import uuid


def new_event_id():
    """Unique event ID, e.g. evt_9f2c41ab3d7e."""
    return "evt_" + uuid.uuid4().hex[:12]


def new_session_id():
    """Readable session ID, e.g. SESSION-A1B2C3D4."""
    return "SESSION-" + uuid.uuid4().hex[:8].upper()