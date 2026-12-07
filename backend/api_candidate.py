"""Endpoints used by the candidate during an exam. All rules are enforced here, on the server."""
import base64
import binascii
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify

import exam_service as es
import monitoring_service as ms
from api_utils import body, error, load_session
from auth import auth
from database import db
import phone_detector
import vision_service
from detector import analyze
from event_validation import validate_sample
from events import create_event, insert_event
from models import Exam, ExamSession, utcnow

bp = Blueprint("candidate", __name__)


def cfg():
    return current_app.config


def exam_dict(exam):
    return {"id": exam.id, "title": exam.title, "duration_min": exam.duration_min,
            "question_count": len(exam.questions), "max_violations": exam.max_violations,
            "absence_threshold_s": exam.absence_threshold_s,
            "require_webcam": exam.require_webcam, "require_fullscreen": exam.require_fullscreen}


def state_payload(s):
    ended = s.exam_status != "IN_PROGRESS"
    data = {"session_id": s.session_id, "exam_status": s.exam_status, "end_reason": s.end_reason,
            "monitoring_status": s.monitoring_status, "time_left_s": es.time_left(s),
            "violations": s.violation_count, "max_violations": s.exam.max_violations,
            "face_state": (s.tracker_state or {}).get("state"), "messages": s.messages or [],
            "enrolled": s.enrolled_at is not None, "ended": ended}
    if ended:
        data.update(score=s.score, total=s.total)
    return data


def resume_if_needed(s):
    """A candidate who comes back after an interruption continues; monitoring starts again."""
    if s.exam_status == "IN_PROGRESS" and s.monitoring_status != "ACTIVE":
        ms.start_monitoring(s, cfg())


@bp.get("/api/exams")
@auth()
def list_exams():
    exams = Exam.query.filter_by(active=True).all()
    out = []
    for exam in exams:
        item = exam_dict(exam)
        if g.user.role == "student":
            attempt = ExamSession.query.filter_by(user_id=g.user.id, exam_id=exam.id).first()
            if attempt:
                es.touch(attempt, cfg())
            item["my_attempt"] = ({"session_id": attempt.session_id, "exam_status": attempt.exam_status}
                                  if attempt else None)
        out.append(item)
    return {"exams": out}, 200


def decode_image(data):
    """base64 (or data URL) JPEG -> bytes. Returns (bytes, error_response)."""
    image = str(data.get("image", ""))
    image = image.split(",", 1)[1] if "," in image else image
    try:
        raw = base64.b64decode(image, validate=True)
    except (binascii.Error, ValueError):
        return None, error("image must be base64 JPEG data", 400)
    if not raw:
        return None, error("The image is empty", 400)
    if len(raw) > cfg()["MAX_FRAME_BYTES"]:
        return None, error("The image is too large", 413)
    return raw, None


def exam_payload(s):
    """Everything the candidate page needs. The correct answers are never included."""
    return {**state_payload(s), "settings": exam_dict(s.exam), "answers": s.answers or {},
            "questions": [{"id": q.id, "text": q.text, "options": q.options} for q in s.exam.questions]}


@bp.post("/api/exams/<exam_id>/prepare")
@auth("student")
def prepare_exam(exam_id):
    """Step 1: the candidate accepts the rules and the system check result is recorded."""
    exam = db.session.get(Exam, exam_id)
    if exam is None or not exam.active:
        return error("Exam not found", 404)
    data = body()
    if data.get("consent") is not True:
        return error("Consent is required to start the exam", 400)
    session, created, problem = es.prepare_attempt(g.user, exam, cfg(), data.get("checks"))
    if problem:
        return error(problem, 400)
    if not created:
        es.touch(session, cfg())
    return {**state_payload(session), "settings": exam_dict(exam)}, 201 if created else 200


@bp.post("/api/sessions/<session_id>/enroll")
@auth("student")
def enroll(session_id):
    """Step 2: capture the reference face. Needs exactly one clear face."""
    s, err = load_session(session_id, proctor_ok=False)
    if err:
        return err
    raw, err = decode_image(body())
    if err:
        return err
    ok, message = es.enroll_face(s, raw)
    return ({"enrolled": True, "message": message}, 200) if ok else error(message, 400)


@bp.post("/api/sessions/<session_id>/begin")
@auth("student")
def begin(session_id):
    """Step 3: start the timer and monitoring. Calling it again resumes an exam in progress."""
    s, err = load_session(session_id, proctor_ok=False)
    if err:
        return err
    ok, message = es.begin_exam(s, cfg())
    if not ok:
        return error(message, 409 if "already" in message else 400)
    es.touch(s, cfg())
    resume_if_needed(s)
    return exam_payload(s), 200


@bp.get("/api/sessions/<session_id>/state")
@auth()
def get_state(session_id):
    s, err = load_session(session_id)
    if err:
        return err
    if g.user.role == "student":
        resume_if_needed(s)
        s.last_seen_at = utcnow()
        db.session.commit()
    return state_payload(s), 200


@bp.put("/api/sessions/<session_id>/answers")
@auth("student")
def put_answer(session_id):
    s, err = load_session(session_id, proctor_ok=False)
    if err:
        return err
    if s.exam_status != "IN_PROGRESS":
        return error("The exam has ended. Answers can no longer be changed.", 409)
    data = body()
    ok, message = es.save_answer(s, data.get("question_id"), data.get("choice"))
    return ({"saved": True}, 200) if ok else error(message, 400)


@bp.post("/api/sessions/<session_id>/violations")
@auth("student")
def post_violation(session_id):
    s, err = load_session(session_id, proctor_ok=False)
    if err:
        return err
    data = body()
    vtype = str(data.get("type", "")).upper()
    if vtype not in es.LOGGED_VIOLATIONS:
        return error("Unknown violation type", 400)
    if s.exam_status != "IN_PROGRESS":
        return error("The exam has ended", 409)
    return es.record_violation(s, cfg(), vtype, data.get("detail", ""), data.get("duration_seconds")), 200


def apply_sample(s, sample):
    """Feed one detection sample into the presence tracker. Returns (accepted, error_response)."""
    if s.exam_status != "IN_PROGRESS":
        return False, error("The exam has ended", 409)
    resume_if_needed(s)
    accepted, _ = ms.record_sample(s, cfg(), sample)
    return accepted, None


@bp.post("/api/sessions/<session_id>/frames")
@auth("student")
def post_frame(session_id):
    """One webcam frame (base64 JPEG). OpenCV analyses it in memory; it is never stored."""
    s, err = load_session(session_id, proctor_ok=False)
    if err:
        return err
    raw, err = decode_image(body())
    if err:
        return err
    result = analyze(raw, s.face_template)
    now = utcnow()
    accepted, err = apply_sample(s, {"state": result["state"], "timestamp": now, "confidence": None,
                                     "reason": result["reason"]})
    if err:
        return err
    similarity = result["similarity"]
    phone = bool(cfg()["ENABLE_PHONE_DETECTION"] and result["state"] != "DETECTION_UNAVAILABLE"
                 and phone_detector.phone_visible(raw))
    vision_service.update(
        s, now,
        {"HEAD_TURN": result["head"] is not None, "MULTIPLE_FACES": result["faces"] > 1,
         "FACE_MISMATCH": similarity is not None and similarity < cfg()["MIN_SIMILARITY"],
         "PHONE_DETECTED": phone},
        {"MULTIPLE_FACES": {"faces": result["faces"]}})
    s.last_seen_at = now
    db.session.commit()
    return {"state": result["state"], "faces": result["faces"], "head": result["head"],
            "similarity": similarity, "phone": phone, "reason": result["reason"], "accepted": accepted}, 200


@bp.post("/api/sessions/<session_id>/samples")
@auth("student")
def post_sample(session_id):
    """A detection result from another component (or the demo controls)."""
    s, err = load_session(session_id, proctor_ok=False)
    if err:
        return err
    ok, message, sample = validate_sample(body(), cfg()["MAX_FUTURE_SKEW_S"])
    if not ok:
        return error(message, 400)
    accepted, err = apply_sample(s, sample)
    if err:
        return err
    return {"accepted": accepted, "reason": None if accepted else "duplicate_or_out_of_order",
            "current_state": (s.tracker_state or {}).get("state")}, 200


@bp.post("/api/sessions/<session_id>/submit")
@auth("student")
def post_submit(session_id):
    s, err = load_session(session_id, proctor_ok=False)
    if err:
        return err
    es.submit_exam(s, cfg(), "submitted")
    return {"submitted": True, **state_payload(s)}, 200


@bp.get("/api/sessions/<session_id>/result")
@auth()
def get_result(session_id):
    s, err = load_session(session_id)
    if err:
        return err
    if s.exam_status == "IN_PROGRESS":
        return error("The exam is still in progress", 409)
    return es.result_payload(s), 200