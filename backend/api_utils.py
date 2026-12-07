from flask import current_app, g, jsonify, request

import exam_service
from database import db
from models import ExamSession


def iso(dt):
    return dt.isoformat(timespec="milliseconds") + "Z" if dt else None


def error(message, status):
    return jsonify(error=message), status


def body():
    return request.get_json(silent=True) or {}


def load_session(session_id, proctor_ok=True):
    """Load a session the logged-in user may use. Candidates may only use their own.
    Returns (session, error_response)."""
    session = db.session.get(ExamSession, session_id)
    if session is None:
        return None, error("Session not found", 404)
    user = g.user
    if user.role == "student" and session.user_id != user.id:
        return None, error("This session belongs to another candidate", 403)
    if user.role == "proctor" and not proctor_ok:
        return None, error("Only the candidate can do this", 403)
    exam_service.touch(session, current_app.config)
    return session, None