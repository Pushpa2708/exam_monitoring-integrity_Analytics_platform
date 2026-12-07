"""Endpoints for proctors: live monitoring, evidence review, actions, exams, analytics."""
import re

from flask import Blueprint, current_app, g, request

import exam_service as es
from api_utils import body, error, iso, load_session
from auth import auth
from database import db
from events import create_event, event_to_dict, insert_event
from auth import hash_password
from models import AuditLog, Event, Exam, ExamSession, Question, User
from scoring import event_marks, risk

bp = Blueprint("proctor", __name__)
FACE_TYPES = ("FACE_PRESENT", "FACE_ABSENT")
DECISIONS = ("No issue found", "Needs follow-up", "Technical problem")


def _events_by_session(session_ids=None):
    query = Event.query.order_by(Event.event_timestamp.asc(), Event.received_at.asc(), Event.event_id.asc())
    if session_ids is not None:
        query = query.filter(Event.session_id.in_(session_ids))
    grouped = {}
    for row in query.all():
        grouped.setdefault(row.session_id, []).append(event_to_dict(row))
    return grouped


def _session_dict(s, events, review=None):
    r = risk(events)
    return {"session_id": s.session_id, "student": s.user.name if s.user else "Unknown",
            "exam": s.exam.title if s.exam else s.exam_id, "exam_status": s.exam_status,
            "end_reason": s.end_reason, "monitoring_status": s.monitoring_status,
            "time_left_s": es.time_left(s) if s.exam_status == "IN_PROGRESS" else 0,
            "violations": s.violation_count, "max_violations": s.exam.max_violations if s.exam else None,
            "face_state": (s.tracker_state or {}).get("state"), "event_count": len(events),
            "risk": r, "outcome": es.outcome(s, r), "score": s.score, "total": s.total, "review": review,
            "started_at": iso(s.consent_at or s.created_at), "submitted_at": iso(s.submitted_at)}


@bp.get("/api/proctor/sessions")
@auth("proctor")
def list_sessions():
    sessions = ExamSession.query.order_by(ExamSession.created_at.desc()).all()
    for s in sessions:
        es.touch(s, current_app.config)
    grouped = _events_by_session()
    reviews = {}
    for row in AuditLog.query.filter_by(action="REVIEW").order_by(AuditLog.id.asc()).all():
        reviews[row.session_id] = row.detail                  # the latest decision wins
    return {"sessions": [_session_dict(s, grouped.get(s.session_id, []), reviews.get(s.session_id))
                         for s in sessions]}, 200


@bp.get("/api/sessions/<session_id>/timeline")
@auth("proctor")
def timeline(session_id):
    s, err = load_session(session_id)
    if err:
        return err
    events = _events_by_session([session_id]).get(session_id, [])
    for e in events:
        e["marks"] = event_marks(e)
    audit_rows = AuditLog.query.filter_by(session_id=session_id).order_by(AuditLog.id.asc()).all()
    audit = [{"at": iso(a.at), "actor": a.actor, "action": a.action, "detail": a.detail} for a in audit_rows]
    review = next((a["detail"] for a in reversed(audit) if a["action"] == "REVIEW"), None)
    return {"session": _session_dict(s, events, review),
            "face_events": [e for e in events if e["event_type"] in FACE_TYPES],
            "detection_errors": [e for e in events if e["event_type"] == "DETECTION_UNAVAILABLE"],
            "other_events": [e for e in events if e["event_type"] not in FACE_TYPES + ("DETECTION_UNAVAILABLE",)],
            "all_events": events, "audit": audit, "messages": s.messages or []}, 200


@bp.get("/api/events")
@auth("proctor")
def get_events():
    query = Event.query
    if request.args.get("session_id"):
        query = query.filter(Event.session_id == request.args["session_id"])
    if request.args.get("type"):
        query = query.filter(Event.event_type == request.args["type"].upper())
    if request.args.get("status"):
        query = query.filter(Event.status == request.args["status"].upper())
    rows = query.order_by(Event.event_timestamp.asc(), Event.received_at.asc(), Event.event_id.asc()).all()
    return {"events": [event_to_dict(r) for r in rows]}, 200


@bp.post("/api/sessions/<session_id>/warn")
@auth("proctor")
def warn(session_id):
    s, err = load_session(session_id)
    if err:
        return err
    text = str(body().get("message", "")).strip()[:200]
    if not text:
        return error("message is required", 400)
    if s.exam_status != "IN_PROGRESS":
        return error("The exam has already ended", 409)
    s.messages = list(s.messages or []) + [{"at": iso(es.utcnow()), "from": g.user.name, "text": text}]
    event = create_event(s.session_id, "PROCTOR_WARNING", {"message": text, "by": g.user.name}, status="CONFIRMED")
    insert_event(event, commit=False)
    es.audit(g.user.username, "WARN", s.session_id, text)
    db.session.commit()
    return {"sent": True}, 200


@bp.post("/api/sessions/<session_id>/terminate")
@auth("proctor")
def terminate(session_id):
    s, err = load_session(session_id)
    if err:
        return err
    reason = str(body().get("reason", "")).strip()[:200] or "No reason given"
    if s.exam_status != "IN_PROGRESS":
        return error("The exam has already ended", 409)
    event = create_event(s.session_id, "EXAM_TERMINATED", {"reason": reason, "by": g.user.name}, status="CONFIRMED")
    insert_event(event, commit=False)
    es.audit(g.user.username, "TERMINATE", s.session_id, reason)
    es.submit_exam(s, current_app.config, "proctor")
    return {"terminated": True, "exam_status": s.exam_status}, 200


@bp.post("/api/sessions/<session_id>/review")
@auth("proctor")
def review(session_id):
    s, err = load_session(session_id)
    if err:
        return err
    data = body()
    decision = data.get("decision")
    if decision not in DECISIONS:
        return error("decision must be one of: " + ", ".join(DECISIONS), 400)
    note = str(data.get("note", "")).strip()[:300]
    detail = decision + (": " + note if note else "")
    es.audit(g.user.username, "REVIEW", s.session_id, detail)
    db.session.commit()
    return {"saved": True, "review": detail}, 200


@bp.get("/api/analytics")
@auth("proctor")
def analytics():
    sessions = ExamSession.query.all()
    grouped = _events_by_session()
    by_type, levels, scores = {}, {"Low": 0, "Medium": 0, "High": 0}, []
    for s in sessions:
        events = grouped.get(s.session_id, [])
        levels[risk(events)["level"]] += 1
        if s.score is not None and s.total:
            scores.append(s.score / s.total * 100)
        for e in events:
            by_type[e["event_type"]] = by_type.get(e["event_type"], 0) + 1
    return {"sessions": len(sessions), "live": sum(1 for s in sessions if s.exam_status == "IN_PROGRESS"),
            "average_score_percent": round(sum(scores) / len(scores), 1) if scores else None,
            "events_by_type": by_type, "sessions_by_priority": levels}, 200


def _clean_settings(data, exam):
    """Apply and validate exam settings. Returns an error message or None."""
    rules = {"duration_min": (1, 240, int), "max_violations": (1, 10, int),
             "absence_threshold_s": (1, 60, float)}
    for key, (low, high, kind) in rules.items():
        if key in data:
            value = data[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                return f"{key} must be a number between {low} and {high}"
            setattr(exam, key, kind(value))
    for key in ("require_webcam", "require_fullscreen", "active"):
        if key in data:
            if not isinstance(data[key], bool):
                return f"{key} must be true or false"
            setattr(exam, key, data[key])
    return None


@bp.patch("/api/exams/<exam_id>")
@auth("proctor")
def update_exam(exam_id):
    exam = db.session.get(Exam, exam_id)
    if exam is None:
        return error("Exam not found", 404)
    problem = _clean_settings(body(), exam)
    if problem:
        db.session.rollback()
        return error(problem, 400)
    db.session.commit()
    return {"updated": True}, 200


@bp.post("/api/exams")
@auth("proctor")
def create_exam():
    data = body()
    title = str(data.get("title", "")).strip()
    questions = data.get("questions")
    if not title or not isinstance(questions, list) or not questions:
        return error("title and at least one question are required", 400)
    parsed = []
    for i, q in enumerate(questions):
        options = q.get("options") if isinstance(q, dict) else None
        if (not isinstance(options, list) or not 2 <= len(options) <= 6
                or not all(isinstance(o, str) and o.strip() for o in options)
                or not str(q.get("text", "")).strip()):
            return error(f"Question {i + 1} needs text and 2 to 6 options", 400)
        correct = q.get("correct_index")
        if isinstance(correct, bool) or not isinstance(correct, int) or not 0 <= correct < len(options):
            return error(f"Question {i + 1} needs a valid correct_index", 400)
        parsed.append(Question(position=i, text=q["text"].strip(), options=options, correct_index=correct))
    exam_id = re.sub(r"[^a-z0-9]+", "-", str(data.get("id") or title).lower()).strip("-")[:40]
    if not exam_id or db.session.get(Exam, exam_id):
        return error("An exam with this id already exists", 409)
    exam = Exam(id=exam_id, title=title)
    problem = _clean_settings(data, exam)
    if problem:
        return error(problem, 400)
    exam.questions = parsed
    db.session.add(exam)
    db.session.commit()
    return {"created": exam_id}, 201


# ---------- students (create, read, update, delete) ----------
USERNAME = re.compile(r"^[a-z0-9_]{3,30}$")


def _student_dict(u):
    return {"id": u.id, "username": u.username, "name": u.name,
            "attempts": ExamSession.query.filter_by(user_id=u.id).count()}


@bp.get("/api/students")
@auth("proctor")
def list_students():
    return {"students": [_student_dict(u) for u in User.query.filter_by(role="student").order_by(User.name).all()]}, 200


@bp.post("/api/students")
@auth("proctor")
def add_student():
    data = body()
    username, name, password = (str(data.get(k, "")).strip() for k in ("username", "name", "password"))
    username = username.lower()
    if not USERNAME.match(username):
        return error("Username must be 3 to 30 letters, numbers or underscores", 400)
    if not name or len(name) > 80:
        return error("Name is required (max 80 characters)", 400)
    if len(password) < 6:
        return error("Password must be at least 6 characters", 400)
    if User.query.filter_by(username=username).first():
        return error("This username is already taken", 409)
    user = User(username=username, name=name, role="student", password_hash=hash_password(password))
    db.session.add(user)
    es.audit(g.user.username, "STUDENT_ADDED", None, username)
    db.session.commit()
    return _student_dict(user), 201


@bp.put("/api/students/<int:user_id>")
@auth("proctor")
def edit_student(user_id):
    user = db.session.get(User, user_id)
    if user is None or user.role != "student":
        return error("Student not found", 404)
    data = body()
    if "name" in data:
        name = str(data["name"]).strip()
        if not name or len(name) > 80:
            return error("Name is required (max 80 characters)", 400)
        user.name = name
    if data.get("password"):
        if len(str(data["password"])) < 6:
            return error("Password must be at least 6 characters", 400)
        user.password_hash = hash_password(str(data["password"]))
    es.audit(g.user.username, "STUDENT_EDITED", None, user.username)
    db.session.commit()
    return _student_dict(user), 200


@bp.delete("/api/students/<int:user_id>")
@auth("proctor")
def delete_student(user_id):
    user = db.session.get(User, user_id)
    if user is None or user.role != "student":
        return error("Student not found", 404)
    if ExamSession.query.filter_by(user_id=user.id).count():
        return error("This student has exam records, so they cannot be deleted", 409)
    es.audit(g.user.username, "STUDENT_DELETED", None, user.username)
    db.session.delete(user)
    db.session.commit()
    return {"deleted": True}, 200