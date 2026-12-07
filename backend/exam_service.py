"""Exam rules that run on the server: preparation, timer, scoring, violations, deadline, audit."""
import logging
from datetime import timedelta

import detector
import monitoring_service as monitoring
from database import db
from events import create_event, insert_event, publish_event
from ids import new_session_id
from models import AuditLog, Event, ExamSession, utcnow
from scoring import risk

log = logging.getLogger("examguard")

COUNTED_VIOLATIONS = {"TAB_SWITCH", "FULLSCREEN_EXIT"}                 # these count towards the limit
LOGGED_VIOLATIONS = COUNTED_VIOLATIONS | {"COPY_PASTE", "PROHIBITED_KEY", "NOISE"}
FINAL_STATUS = {"submitted": "SUBMITTED", "time_up": "SUBMITTED",
                "violation_limit": "AUTO_SUBMITTED", "proctor": "TERMINATED"}
WARNING_TEXT = {"TAB_SWITCH": "You left the exam tab.", "FULLSCREEN_EXIT": "You left full-screen mode.",
                "COPY_PASTE": "Copy, paste and right-click are not allowed.",
                "PROHIBITED_KEY": "That key combination is not allowed during the exam.",
                "NOISE": "Loud noise was detected. Please keep the room quiet."}


def audit(actor, action, session_id=None, detail=""):
    """Add an audit row. The caller commits."""
    db.session.add(AuditLog(actor=actor, action=action, session_id=session_id, detail=detail))


def time_left(session, now=None):
    if not session.deadline:
        return 0
    return max(0, int((session.deadline - (now or utcnow())).total_seconds()))


def prepare_attempt(user, exam, cfg, checks, now=None):
    """Step 1: consent and system check. One attempt per candidate per exam.
    Returns (session, created, error_message)."""
    existing = ExamSession.query.filter_by(user_id=user.id, exam_id=exam.id).first()
    if existing:
        return existing, False, None
    checks = checks if isinstance(checks, dict) else {}
    if exam.require_webcam and checks.get("camera") is not True:
        return None, False, "A working camera is required for this exam"
    now = now or utcnow()
    session = ExamSession(session_id=new_session_id(), user_id=user.id, exam_id=exam.id, consent_at=now,
                          exam_status="READY", answers={}, messages=[], last_seen_at=now)
    db.session.add(session)
    audit(user.username, "CONSENT_AND_CHECK", session.session_id,
          "camera=%s mic=%s fullscreen=%s" % (checks.get("camera"), checks.get("mic"), checks.get("fullscreen")))
    db.session.commit()
    return session, True, None


def enroll_face(session, image_bytes):
    """Step 2: store one clear face as the reference for this exam. Returns (ok, message)."""
    if session.exam_status != "READY":
        return False, "Enrollment is only possible before the exam starts"
    ok, message, template = detector.extract_face(image_bytes)
    if not ok:
        return False, message
    session.face_template = template
    session.enrolled_at = utcnow()
    audit(session.user.username, "FACE_ENROLLED", session.session_id, "reference photo captured")
    db.session.commit()
    return True, message


def begin_exam(session, cfg, now=None):
    """Step 3: start the timer and monitoring. Returns (ok, message). Calling it again resumes."""
    if session.exam_status == "IN_PROGRESS":
        return True, "Resumed"
    if session.exam_status != "READY":
        return False, "You have already taken this exam"
    if session.exam.require_webcam and session.face_template is None:
        return False, "Capture your face photo before starting the exam"
    now = now or utcnow()
    session.exam_status = "IN_PROGRESS"
    session.deadline = now + timedelta(minutes=session.exam.duration_min)
    session.last_seen_at = now
    audit(session.user.username, "EXAM_BEGUN", session.session_id, "")
    db.session.commit()
    monitoring.start_monitoring(session, cfg, now)
    return True, "Started"


def save_answer(session, question_id, choice):
    """Returns (ok, message)."""
    questions = {q.id: q for q in session.exam.questions}
    if question_id not in questions:
        return False, "Unknown question"
    if (isinstance(choice, bool) or not isinstance(choice, int)
            or not 0 <= choice < len(questions[question_id].options)):
        return False, "Invalid choice"
    answers = dict(session.answers or {})
    answers[str(question_id)] = choice
    session.answers = answers
    session.last_seen_at = utcnow()
    db.session.commit()
    return True, "Saved"


def submit_exam(session, cfg, reason, now=None):
    """End the exam: close monitoring, score it on the server, delete the face photo."""
    if session.exam_status != "IN_PROGRESS":
        return False
    now = now or utcnow()
    questions = session.exam.questions
    answers = session.answers or {}
    # Set the final state first, so stopping monitoring commits it all together. A reader can then
    # never see "monitoring stopped" while the exam still looks in progress.
    session.score = sum(1 for q in questions if answers.get(str(q.id)) == q.correct_index)
    session.total = len(questions)
    session.exam_status = FINAL_STATUS[reason]
    session.end_reason = reason
    session.submitted_at = now
    session.face_template = None                      # privacy: the reference photo is not kept
    if session.monitoring_status == "ACTIVE":
        monitoring.stop_monitoring(session, cfg, now)
    event = create_event(session.session_id, "EXAM_SUBMITTED", {"reason": reason}, timestamp=now)
    insert_event(event, commit=False)
    actor = {"submitted": session.user.username if session.user else "candidate"}.get(reason, "proctor" if reason == "proctor" else "system")
    audit(actor, "EXAM_ENDED", session.session_id, reason)
    db.session.commit()
    publish_event(event)
    log.info("Exam ended (%s): %s score %s/%s", reason, session.session_id, session.score, session.total)
    return True


def record_violation(session, cfg, vtype, detail="", duration=None):
    """Log a rule violation. The Nth counted violation submits the exam automatically."""
    now = utcnow()
    seconds = float(duration) if isinstance(duration, (int, float)) and not isinstance(duration, bool) \
        and 0 < duration <= 600 else None
    event = create_event(session.session_id, vtype, {"detail": str(detail)[:200]}, status="CONFIRMED",
                         timestamp=now - timedelta(seconds=seconds) if seconds else now,
                         end_time=now if seconds else None, duration_seconds=seconds)
    insert_event(event, commit=False)
    counted = vtype in COUNTED_VIOLATIONS
    if counted:
        session.violation_count += 1
    session.last_seen_at = now
    db.session.commit()
    publish_event(event)
    limit = session.exam.max_violations
    ended = counted and session.violation_count >= limit and submit_exam(session, cfg, "violation_limit")
    if ended:
        message = f"Violation {session.violation_count} of {limit}. Your test was submitted automatically."
    elif counted:
        message = (f"Warning {session.violation_count} of {limit}: {WARNING_TEXT[vtype]} "
                   f"Your test will be submitted automatically at violation {limit}.")
    else:
        message = WARNING_TEXT[vtype]
    return {"violations": session.violation_count, "max_violations": limit,
            "message": message, "ended": bool(ended)}


def touch(session, cfg):
    """Apply time rules before any read: interrupted sessions first, then the deadline."""
    monitoring.interrupt_if_stale(session, cfg)
    if session.exam_status == "IN_PROGRESS" and time_left(session) == 0:
        submit_exam(session, cfg, "time_up", now=session.deadline)


def session_risk(session):
    rows = (Event.query.filter_by(session_id=session.session_id).all())
    return risk([{"event_type": r.event_type, "status": r.status,
                  "duration_seconds": r.duration_seconds} for r in rows])


def outcome(session, marks_info=None):
    """PASS or FAIL from the score; integrity is separate: CLEAR or NEEDS_REVIEW."""
    if session.score is None or not session.total:
        return None
    info = marks_info or session_risk(session)
    return {"result": "PASS" if session.score / session.total >= 0.5 else "FAIL",
            "integrity": "NEEDS_REVIEW" if info["needs_review"] else "CLEAR"}


def result_payload(session):
    answers = session.answers or {}
    review = []
    for q in session.exam.questions:
        choice = answers.get(str(q.id))
        review.append({"question": q.text, "your_answer": None if choice is None else q.options[choice],
                       "correct_answer": q.options[q.correct_index], "correct": choice == q.correct_index})
    return {"score": session.score, "total": session.total, "status": session.exam_status,
            "reason": session.end_reason, "outcome": outcome(session), "review": review}