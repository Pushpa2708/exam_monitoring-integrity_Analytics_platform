"""Demo data: users, one exam, and a few finished sample sessions."""
from datetime import timedelta

from auth import hash_password
from database import db
from ids import new_event_id
from models import Event, Exam, ExamSession, Question, User, utcnow

QUESTIONS = [
    ("Which keyword defines a function in Python?", ["def", "func", "lambda", "define"], 0),
    ("What does HTTP status 404 mean?", ["Server error", "Not found", "Unauthorized", "Redirect"], 1),
    ("Which SQL command reads rows from a table?", ["INSERT", "UPDATE", "SELECT", "DROP"], 2),
    ("Which data structure follows LIFO order?", ["Queue", "Stack", "Array", "Graph"], 1),
    ("Which list method adds an item at the end?", ["push", "add", "append", "insert"], 2),
    ("What does JSON stand for?", ["Java Syntax Object Notation", "JavaScript Object Notation",
                                   "Joined Server Output Node", "Java Standard Object Name"], 1),
    ("Which HTTP method is normally used to create a new resource?", ["GET", "DELETE", "POST", "HEAD"], 2),
    ("What is the time complexity of binary search?", ["O(n)", "O(log n)", "O(n log n)", "O(1)"], 1),
]
USERS = [("proctor", "proctor123", "Dr. Rao", "proctor"), ("priya", "priya123", "Priya Sharma", "student"),
         ("aarav", "aarav123", "Aarav Mehta", "student"), ("meera", "meera123", "Meera Nair", "student"),
         ("rohan", "rohan123", "Rohan Das", "student")]


def seed_core():
    """Create users and the demo exam if the database is empty."""
    if User.query.count() == 0:
        for username, password, name, role in USERS:
            db.session.add(User(username=username, password_hash=hash_password(password), name=name, role=role))
    if db.session.get(Exam, "py-fundamentals") is None:
        exam = Exam(id="py-fundamentals", title="Python & Web Fundamentals", duration_min=10)
        exam.questions = [Question(position=i, text=t, options=o, correct_index=c)
                          for i, (t, o, c) in enumerate(QUESTIONS)]
        db.session.add(exam)
    db.session.commit()


def seed_samples():
    """Three finished sample sessions so the proctor dashboard is not empty."""
    if ExamSession.query.count():
        return
    base = utcnow() - timedelta(hours=1)
    plan = {
        "aarav": (3, [("TAB_SWITCH", 40, 6, "CONFIRMED"), ("TAB_SWITCH", 95, 11, "CONFIRMED"),
                      ("FACE_ABSENT", 120, 24, "CONFIRMED"), ("COPY_PASTE", 60, 0, "CONFIRMED"), ("HEAD_TURN", 150, 8, "CONFIRMED"),
                      ("TAB_SWITCH", 200, 9, "CONFIRMED")]),
        "meera": (8, []),
        "rohan": (5, [("TAB_SWITCH", 70, 5, "CONFIRMED"), ("DETECTION_UNAVAILABLE", 100, 14, "UNCERTAIN"),
                      ("FACE_ABSENT", 210, 9, "CONFIRMED")]),
    }
    for username, (score, events) in plan.items():
        user = User.query.filter_by(username=username).first()
        sid = "SAMPLE-" + username.upper()
        db.session.add(ExamSession(
            session_id=sid, user_id=user.id, exam_id="py-fundamentals", created_at=base,
            consent_at=base, deadline=base + timedelta(minutes=10), exam_status="SUBMITTED",
            end_reason="submitted", submitted_at=base + timedelta(minutes=9), score=score, total=8,
            answers={}, messages=[], monitoring_status="STOPPED", monitoring_started_at=base,
            monitoring_stopped_at=base + timedelta(minutes=9),
            violation_count=sum(1 for e in events if e[0] == "TAB_SWITCH")))
        db.session.flush()
        for etype, offset, duration, status in events:
            start = base + timedelta(seconds=offset)
            db.session.add(Event(
                event_id=new_event_id(), session_id=sid, event_type=etype, event_timestamp=start,
                received_at=start, end_time=start + timedelta(seconds=duration) if duration else None,
                duration_seconds=duration or None, status=status, details={"sample": True}))
    db.session.commit()