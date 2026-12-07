"""Marks, trust score and review priority. These are leads for a human, never proof of cheating."""

MARKS = {"TAB_SWITCH": 3, "FULLSCREEN_EXIT": 3, "PROHIBITED_KEY": 1.5, "COPY_PASTE": 1, "NOISE": 2}
REVIEW_FROM_MARKS = 30          # at 30 marks or more the session is flagged for a human reviewer


def event_marks(e):
    t, seconds = e["event_type"], e.get("duration_seconds") or 0
    if t in MARKS:
        return MARKS[t]
    if e.get("status") != "CONFIRMED":
        return 0                 # uncertain leads and detection failures are listed, not scored
    if t == "FACE_ABSENT":
        return 2 + min(6, int(seconds // 5))
    if t == "HEAD_TURN":
        return 1 + min(4, int(seconds // 10))
    if t == "MULTIPLE_FACES":
        return 4
    if t == "PHONE_DETECTED":
        return 5
    return 0


def risk(events):
    marks = sum(event_marks(e) for e in events)
    counts = {}
    for e in events:
        counts[e["event_type"]] = counts.get(e["event_type"], 0) + 1
    absent = sum((e.get("duration_seconds") or 0) for e in events
                 if e["event_type"] == "FACE_ABSENT" and e.get("status") == "CONFIRMED")
    level = "High" if marks >= REVIEW_FROM_MARKS else "Medium" if marks >= 10 else "Low"
    return {"marks": round(marks, 1), "trust_score": round(max(0.0, 100 - marks), 1), "level": level,
            "needs_review": marks >= REVIEW_FROM_MARKS, "absent_seconds": round(absent, 1),
            "detection_errors": counts.get("DETECTION_UNAVAILABLE", 0), "counts": counts}