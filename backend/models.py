from datetime import datetime, timezone

from sqlalchemy import Index
from sqlalchemy.dialects import mysql

from database import db

# DATETIME(3) on MySQL keeps milliseconds, so events in the same second sort correctly.
DT = db.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql")


def utcnow():
    """Current UTC time as a naive datetime. All stored times are UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(40), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    role = db.Column(db.String(12), nullable=False)          # student / proctor


class Exam(db.Model):
    __tablename__ = "exams"
    id = db.Column(db.String(40), primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    duration_min = db.Column(db.Integer, default=10, nullable=False)
    max_violations = db.Column(db.Integer, default=3, nullable=False)   # the Nth violation ends the test
    absence_threshold_s = db.Column(db.Float, default=5.0, nullable=False)
    require_webcam = db.Column(db.Boolean, default=True, nullable=False)
    require_fullscreen = db.Column(db.Boolean, default=True, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    questions = db.relationship("Question", backref="exam", order_by="Question.position",
                                cascade="all, delete-orphan")


class Question(db.Model):
    __tablename__ = "questions"
    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.String(40), db.ForeignKey("exams.id"), nullable=False)
    position = db.Column(db.Integer, default=0)
    text = db.Column(db.Text, nullable=False)
    options = db.Column(db.JSON, nullable=False)
    correct_index = db.Column(db.Integer, nullable=False)    # never sent to candidates


class ExamSession(db.Model):
    __tablename__ = "exam_sessions"
    session_id = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    exam_id = db.Column(db.String(64), db.ForeignKey("exams.id"))
    exam = db.relationship("Exam")
    user = db.relationship("User")
    created_at = db.Column(DT, default=utcnow, nullable=False)
    consent_at = db.Column(DT)
    deadline = db.Column(DT)
    # READY, IN_PROGRESS, SUBMITTED, AUTO_SUBMITTED, TERMINATED
    exam_status = db.Column(db.String(16), default="READY", nullable=False)
    end_reason = db.Column(db.String(24))
    submitted_at = db.Column(DT)
    violation_count = db.Column(db.Integer, default=0, nullable=False)
    answers = db.Column(db.JSON)                              # {"question_id": choice_index}
    score = db.Column(db.Integer)
    total = db.Column(db.Integer)
    messages = db.Column(db.JSON)                             # warnings sent by proctors
    # NOT_STARTED, ACTIVE, STOPPED, INTERRUPTED
    monitoring_status = db.Column(db.String(20), default="NOT_STARTED", nullable=False)
    monitoring_started_at = db.Column(DT)
    monitoring_stopped_at = db.Column(DT)
    last_sample_at = db.Column(DT)
    last_seen_at = db.Column(DT)
    last_multi_at = db.Column(DT)
    tracker_state = db.Column(db.JSON)                        # presence tracker between requests
    vision_state = db.Column(db.JSON)                         # head-turn / multiple-faces / mismatch trackers
    enrolled_at = db.Column(DT)
    face_template = db.Column(db.LargeBinary)                 # 100x100 face crop, deleted when the exam ends


class Event(db.Model):
    __tablename__ = "events"
    event_id = db.Column(db.String(40), primary_key=True)     # unique: blocks duplicates
    session_id = db.Column(db.String(64), db.ForeignKey("exam_sessions.session_id"), nullable=False)
    event_type = db.Column(db.String(40), nullable=False)
    event_timestamp = db.Column(DT, nullable=False)           # when it started (UTC)
    received_at = db.Column(DT, nullable=False)               # when the server stored it (UTC)
    end_time = db.Column(DT)
    duration_seconds = db.Column(db.Float)
    confidence = db.Column(db.Float)
    status = db.Column(db.String(12))                         # CONFIRMED / UNCERTAIN / None
    details = db.Column(db.JSON)
    __table_args__ = (Index("idx_events_session_time", "session_id", "event_timestamp"),)


class MonitoringSummary(db.Model):
    __tablename__ = "monitoring_summaries"
    session_id = db.Column(db.String(64), db.ForeignKey("exam_sessions.session_id"), primary_key=True)
    end_reason = db.Column(db.String(20))
    total_events = db.Column(db.Integer, default=0)
    face_absent_count = db.Column(db.Integer, default=0)
    face_absent_seconds = db.Column(db.Float, default=0.0)
    face_present_seconds = db.Column(db.Float, default=0.0)
    detection_unavailable_count = db.Column(db.Integer, default=0)
    detection_unavailable_seconds = db.Column(db.Float, default=0.0)
    uncertain_count = db.Column(db.Integer, default=0)
    generated_at = db.Column(DT, default=utcnow)


class AuditLog(db.Model):
    """Append-only record of who did what. The app never updates or deletes rows."""
    __tablename__ = "audit_log"
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(DT, default=utcnow, nullable=False)
    actor = db.Column(db.String(80), nullable=False)
    action = db.Column(db.String(40), nullable=False)
    session_id = db.Column(db.String(64), index=True)
    detail = db.Column(db.Text)