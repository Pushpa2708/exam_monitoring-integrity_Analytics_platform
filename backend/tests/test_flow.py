"""The full candidate and proctor flow, enforced by the server."""
import exam_service
from database import db
from helpers import blank_frame, face_frame
from models import AuditLog, Event, ExamSession, utcnow
from datetime import timedelta

EXAM = "py-fundamentals"
CHECKS = {"camera": True, "mic": True, "fullscreen": True}


def prepare(client, headers, **extra):
    return client.post(f"/api/exams/{EXAM}/prepare", headers=headers, json={"consent": True, "checks": CHECKS, **extra})


def begin_exam(client, headers):
    sid = prepare(client, headers).get_json()["session_id"]
    assert client.post(f"/api/sessions/{sid}/enroll", headers=headers, json={"image": face_frame()}).status_code == 200
    response = client.post(f"/api/sessions/{sid}/begin", headers=headers)
    assert response.status_code == 200
    return sid, response.get_json()


def events(client, proctor, sid):
    return client.get(f"/api/events?session_id={sid}", headers=proctor).get_json()["events"]


# ---------- login and roles ----------
def test_login_wrong_password(client):
    assert client.post("/api/login", json={"username": "priya", "password": "nope"}).status_code == 401


def test_routes_need_a_token(client):
    assert client.get("/api/exams").status_code == 401
    assert client.get("/api/proctor/sessions").status_code == 401


def test_student_cannot_use_proctor_routes(client, student):
    assert client.get("/api/proctor/sessions", headers=student).status_code == 403
    assert client.get("/api/students", headers=student).status_code == 403


# ---------- preparation: rules, system check, face enrolment ----------
def test_consent_is_required(client, student):
    response = client.post(f"/api/exams/{EXAM}/prepare", headers=student, json={"checks": CHECKS})
    assert response.status_code == 400


def test_camera_check_is_enforced_by_the_server(client, student):
    response = client.post(f"/api/exams/{EXAM}/prepare", headers=student,
                           json={"consent": True, "checks": {"camera": False}})
    assert response.status_code == 400 and "camera" in response.get_json()["error"].lower()


def test_cannot_begin_without_face_enrolment(client, student):
    sid = prepare(client, student).get_json()["session_id"]
    response = client.post(f"/api/sessions/{sid}/begin", headers=student)
    assert response.status_code == 400 and "face" in response.get_json()["error"].lower()


def test_enrolment_rejects_empty_dark_and_garbage_images(client, student):
    sid = prepare(client, student).get_json()["session_id"]
    for image, word in ((blank_frame(128), "No face"), (blank_frame(0), "dark"), ("AAAA", "could not be read")):
        response = client.post(f"/api/sessions/{sid}/enroll", headers=student, json={"image": image})
        assert response.status_code == 400 and word in response.get_json()["error"]


def test_begin_returns_questions_without_the_correct_answers(client, student):
    sid, payload = begin_exam(client, student)
    assert payload["time_left_s"] > 0 and len(payload["questions"]) == 8
    assert "correct_index" not in str(payload) and "correct" not in payload["questions"][0]
    assert payload["exam_status"] == "IN_PROGRESS" and payload["monitoring_status"] == "ACTIVE"


def test_begin_twice_resumes_and_a_second_prepare_returns_the_same_session(client, student):
    sid, _ = begin_exam(client, student)
    assert client.post(f"/api/sessions/{sid}/begin", headers=student).status_code == 200
    assert prepare(client, student).get_json()["session_id"] == sid


# ---------- ownership ----------
def test_candidate_cannot_use_another_candidates_session(client, student, other_student):
    sid, _ = begin_exam(client, student)
    for method, path, body in (("get", "state", None), ("put", "answers", {"question_id": 1, "choice": 0}),
                               ("post", "violations", {"type": "TAB_SWITCH"}),
                               ("post", "frames", {"image": face_frame()}), ("post", "submit", None)):
        response = getattr(client, method)(f"/api/sessions/{sid}/{path}", headers=other_student, json=body)
        assert response.status_code == 403, path


# ---------- answers, scoring and the timer ----------
def test_scoring_happens_on_the_server(client, student, app):
    sid, payload = begin_exam(client, student)
    with app.app_context():
        answers = {q.id: q.correct_index for q in db.session.get(ExamSession, sid).exam.questions}
    for q in payload["questions"][:5]:
        assert client.put(f"/api/sessions/{sid}/answers", headers=student,
                          json={"question_id": q["id"], "choice": answers[q["id"]]}).status_code == 200
    client.put(f"/api/sessions/{sid}/answers", headers=student,
               json={"question_id": payload["questions"][5]["id"], "choice": (answers[payload["questions"][5]["id"]] + 1) % 4})
    done = client.post(f"/api/sessions/{sid}/submit", headers=student).get_json()
    assert done["score"] == 5 and done["total"] == 8 and done["exam_status"] == "SUBMITTED"
    result = client.get(f"/api/sessions/{sid}/result", headers=student).get_json()
    assert result["outcome"] == {"result": "PASS", "integrity": "CLEAR"}


def test_bad_answers_are_rejected_and_answers_lock_after_submit(client, student):
    sid, payload = begin_exam(client, student)
    qid = payload["questions"][0]["id"]
    assert client.put(f"/api/sessions/{sid}/answers", headers=student, json={"question_id": qid, "choice": 9}).status_code == 400
    assert client.put(f"/api/sessions/{sid}/answers", headers=student, json={"question_id": 9999, "choice": 0}).status_code == 400
    client.post(f"/api/sessions/{sid}/submit", headers=student)
    assert client.put(f"/api/sessions/{sid}/answers", headers=student, json={"question_id": qid, "choice": 0}).status_code == 409
    assert client.post(f"/api/exams/{EXAM}/prepare", headers=student, json={"consent": True, "checks": CHECKS}).status_code in (200, 201)


def test_deadline_is_enforced_by_the_server(client, student, app):
    sid, _ = begin_exam(client, student)
    with app.app_context():
        session = db.session.get(ExamSession, sid)
        session.deadline = utcnow() - timedelta(seconds=5)
        db.session.commit()
    state = client.get(f"/api/sessions/{sid}/state", headers=student).get_json()
    assert state["ended"] and state["end_reason"] == "time_up" and state["exam_status"] == "SUBMITTED"


def test_face_photo_is_deleted_when_the_exam_ends(client, student, app):
    sid, _ = begin_exam(client, student)
    with app.app_context():
        assert db.session.get(ExamSession, sid).face_template is not None
    client.post(f"/api/sessions/{sid}/submit", headers=student)
    with app.app_context():
        assert db.session.get(ExamSession, sid).face_template is None


# ---------- violations and the automatic submit ----------
def test_violations_warn_then_submit_at_the_limit(client, student, proctor):
    sid, _ = begin_exam(client, student)
    first = client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": "TAB_SWITCH"}).get_json()
    assert first["violations"] == 1 and "Warning 1 of 3" in first["message"] and not first["ended"]
    client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": "FULLSCREEN_EXIT"})
    last = client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": "TAB_SWITCH"}).get_json()
    assert last["ended"] and "submitted automatically" in last["message"]
    state = client.get(f"/api/sessions/{sid}/state", headers=student).get_json()
    assert state["exam_status"] == "AUTO_SUBMITTED" and state["end_reason"] == "violation_limit"
    assert client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": "TAB_SWITCH"}).status_code == 409


def test_blocked_keys_are_logged_but_do_not_count_towards_the_limit(client, student, proctor):
    sid, _ = begin_exam(client, student)
    for vtype in ("COPY_PASTE", "PROHIBITED_KEY", "COPY_PASTE", "PROHIBITED_KEY"):
        client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": vtype})
    state = client.get(f"/api/sessions/{sid}/state", headers=student).get_json()
    assert state["violations"] == 0 and not state["ended"]
    assert [e["event_type"] for e in events(client, proctor, sid)].count("PROHIBITED_KEY") == 2


def test_noise_violation_keeps_its_duration(client, student, proctor):
    sid, _ = begin_exam(client, student)
    client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": "NOISE", "duration_seconds": 6})
    noise = [e for e in events(client, proctor, sid) if e["event_type"] == "NOISE"][0]
    assert noise["duration_seconds"] == 6 and noise["end_time"] > noise["event_timestamp"]


def test_unknown_violation_type_is_rejected(client, student):
    sid, _ = begin_exam(client, student)
    assert client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": "SMILING"}).status_code == 400


# ---------- camera frames (OpenCV on the server) ----------
def test_frames_detect_face_absence_and_poor_light(client, student):
    sid, _ = begin_exam(client, student)
    present = client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": face_frame()}).get_json()
    assert present["state"] == "FACE_PRESENT" and present["faces"] == 1 and present["similarity"] > 0.9
    absent = client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": blank_frame(128)}).get_json()
    assert absent["state"] == "FACE_ABSENT"
    dark = client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": blank_frame(0)}).get_json()
    assert dark["state"] == "DETECTION_UNAVAILABLE" and dark["reason"] == "low_light"


def test_bad_frames_are_rejected(client, student):
    sid, _ = begin_exam(client, student)
    assert client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": "%%%"}).status_code == 400
    assert client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": ""}).status_code == 400
    too_big = "A" * 600_000
    assert client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": too_big}).status_code == 413


def test_frames_are_never_stored(client, student, app):
    sid, _ = begin_exam(client, student)
    client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": face_frame()})
    with app.app_context():
        text = " ".join(str(e.details) for e in Event.query.all())
        assert "base64" not in text and "/9j/" not in text          # no image data in any event


# ---------- the face-presence flow through the samples endpoint ----------
def sample(client, headers, sid, base, seconds, state, **extra):
    return client.post(f"/api/sessions/{sid}/samples", headers=headers,
                       json={"state": state, "timestamp": (base + timedelta(seconds=seconds)).isoformat() + "Z", **extra})


def test_long_absence_is_one_event_not_one_per_sample(client, student, proctor, app, base_time):
    sid, _ = begin_exam(client, student)
    with app.app_context():                                   # make the demo clock start before our samples
        session = db.session.get(ExamSession, sid)
        session.last_sample_at = None
        db.session.commit()
    plan = [(0, "FACE_PRESENT")] + [(s, "FACE_ABSENT") for s in range(1, 8)] + [(8, "FACE_PRESENT")]
    for seconds, state in plan:
        assert sample(client, student, sid, base_time, seconds, state).status_code == 200
    absent = [e for e in events(client, proctor, sid) if e["event_type"] == "FACE_ABSENT"]
    assert len(absent) == 1 and absent[0]["duration_seconds"] == 7.0 and absent[0]["status"] == "CONFIRMED"


def test_detection_failure_is_separate_from_absence(client, student, proctor, base_time):
    sid, _ = begin_exam(client, student)
    sample(client, student, sid, base_time, 0, "FACE_PRESENT")
    for seconds in (1, 2, 3, 4):
        sample(client, student, sid, base_time, seconds, "DETECTION_UNAVAILABLE", reason="camera_unavailable")
    sample(client, student, sid, base_time, 5, "FACE_PRESENT")
    timeline = client.get(f"/api/sessions/{sid}/timeline", headers=proctor).get_json()
    assert len(timeline["detection_errors"]) == 1 and timeline["detection_errors"][0]["status"] == "UNCERTAIN"
    assert all(e["event_type"] != "FACE_ABSENT" for e in timeline["face_events"])


def test_duplicate_and_out_of_order_samples_are_ignored(client, student, base_time):
    sid, _ = begin_exam(client, student)
    assert sample(client, student, sid, base_time, 5, "FACE_PRESENT").get_json()["accepted"] is True
    assert sample(client, student, sid, base_time, 5, "FACE_PRESENT").get_json()["accepted"] is False
    assert sample(client, student, sid, base_time, 2, "FACE_ABSENT").get_json()["accepted"] is False
    assert sample(client, student, sid, base_time, 6, "SMILING").status_code == 400


# ---------- interrupted sessions ----------
def test_silent_candidate_is_interrupted_then_resumes(client, student, proctor, app):
    sid, _ = begin_exam(client, student)
    app.config["STALE_AFTER_S"] = 0.01
    import time
    time.sleep(0.05)
    row = [s for s in client.get("/api/proctor/sessions", headers=proctor).get_json()["sessions"] if s["session_id"] == sid][0]
    assert row["monitoring_status"] == "INTERRUPTED" and row["exam_status"] == "IN_PROGRESS"
    assert "MONITORING_INTERRUPTED" in [e["event_type"] for e in events(client, proctor, sid)]
    app.config["STALE_AFTER_S"] = 30
    state = client.get(f"/api/sessions/{sid}/state", headers=student).get_json()      # candidate returns
    assert state["monitoring_status"] == "ACTIVE" and state["exam_status"] == "IN_PROGRESS"


# ---------- proctor actions ----------
def test_proctor_warning_reaches_the_candidate(client, student, proctor):
    sid, _ = begin_exam(client, student)
    assert client.post(f"/api/sessions/{sid}/warn", headers=proctor, json={"message": "Please face the camera"}).status_code == 200
    messages = client.get(f"/api/sessions/{sid}/state", headers=student).get_json()["messages"]
    assert messages[-1]["text"] == "Please face the camera"
    assert client.post(f"/api/sessions/{sid}/warn", headers=student, json={"message": "x"}).status_code == 403


def test_proctor_can_terminate_and_it_is_audited(client, student, proctor, app):
    sid, _ = begin_exam(client, student)
    assert client.post(f"/api/sessions/{sid}/terminate", headers=proctor, json={"reason": "Another person in the room"}).status_code == 200
    state = client.get(f"/api/sessions/{sid}/state", headers=student).get_json()
    assert state["exam_status"] == "TERMINATED" and state["ended"]
    assert client.post(f"/api/sessions/{sid}/terminate", headers=proctor, json={}).status_code == 409
    audit = client.get(f"/api/sessions/{sid}/timeline", headers=proctor).get_json()["audit"]
    assert any(a["action"] == "TERMINATE" and "Another person" in a["detail"] for a in audit)


def test_review_decision_is_saved_in_the_audit_trail(client, student, proctor):
    sid, _ = begin_exam(client, student)
    client.post(f"/api/sessions/{sid}/submit", headers=student)
    assert client.post(f"/api/sessions/{sid}/review", headers=proctor, json={"decision": "Guilty"}).status_code == 400
    assert client.post(f"/api/sessions/{sid}/review", headers=proctor,
                       json={"decision": "No issue found", "note": "Checked the timeline"}).status_code == 200
    row = [s for s in client.get("/api/proctor/sessions", headers=proctor).get_json()["sessions"] if s["session_id"] == sid][0]
    assert row["review"] == "No issue found: Checked the timeline"


def test_trust_score_and_review_flag(client, student, proctor):
    sid, _ = begin_exam(client, student)
    for vtype in ("COPY_PASTE", "PROHIBITED_KEY"):
        client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": vtype})
    row = [s for s in client.get("/api/proctor/sessions", headers=proctor).get_json()["sessions"] if s["session_id"] == sid][0]
    assert row["risk"]["marks"] == 2.5 and row["risk"]["trust_score"] == 97.5 and row["risk"]["level"] == "Low"


def test_sample_sessions_appear_on_the_dashboard_only_when_enabled(app, client, proctor):
    assert client.get("/api/proctor/sessions", headers=proctor).get_json()["sessions"] == []


# ---------- students (create, read, update, delete) ----------
def test_student_management(client, proctor, student):
    created = client.post("/api/students", headers=proctor, json={"username": "Neha", "name": "Neha Rao", "password": "secret1"})
    assert created.status_code == 201 and created.get_json()["username"] == "neha"
    assert client.post("/api/students", headers=proctor, json={"username": "neha", "name": "X", "password": "secret1"}).status_code == 409
    assert client.post("/api/students", headers=proctor, json={"username": "n!", "name": "X", "password": "secret1"}).status_code == 400
    assert client.post("/api/students", headers=proctor, json={"username": "ok_name", "name": "X", "password": "123"}).status_code == 400
    uid = created.get_json()["id"]
    assert client.put(f"/api/students/{uid}", headers=proctor, json={"name": "Neha R."}).get_json()["name"] == "Neha R."
    assert client.post("/api/login", json={"username": "neha", "password": "secret1"}).status_code == 200
    assert client.delete(f"/api/students/{uid}", headers=proctor).status_code == 200
    assert client.post("/api/login", json={"username": "neha", "password": "secret1"}).status_code == 401


def test_student_with_exam_records_cannot_be_deleted(client, proctor, student):
    begin_exam(client, student)
    uid = [s for s in client.get("/api/students", headers=proctor).get_json()["students"] if s["username"] == "priya"][0]["id"]
    assert client.delete(f"/api/students/{uid}", headers=proctor).status_code == 409


# ---------- exams and analytics ----------
def test_exam_settings_and_creation(client, proctor):
    assert client.patch(f"/api/exams/{EXAM}", headers=proctor, json={"max_violations": 5, "duration_min": 20}).status_code == 200
    assert client.patch(f"/api/exams/{EXAM}", headers=proctor, json={"max_violations": 99}).status_code == 400
    bad = client.post("/api/exams", headers=proctor, json={"title": "Quiz", "questions": [{"text": "Q", "options": ["a"], "correct_index": 0}]})
    assert bad.status_code == 400
    good = client.post("/api/exams", headers=proctor, json={"title": "Quick Quiz", "questions": [{"text": "2+2?", "options": ["3", "4"], "correct_index": 1}]})
    assert good.status_code == 201 and good.get_json()["created"] == "quick-quiz"
    assert client.post("/api/exams", headers=proctor, json={"title": "Quick Quiz", "questions": [{"text": "2+2?", "options": ["3", "4"], "correct_index": 1}]}).status_code == 409


def test_analytics(client, proctor, student):
    sid, _ = begin_exam(client, student)
    client.post(f"/api/sessions/{sid}/violations", headers=student, json={"type": "TAB_SWITCH"})
    data = client.get("/api/analytics", headers=proctor).get_json()
    assert data["sessions"] == 1 and data["live"] == 1 and data["events_by_type"]["TAB_SWITCH"] == 1


def test_root_and_unknown_api_paths(client):
    assert client.get("/").status_code == 200
    assert client.get("/some/page").status_code == 200            # the React app handles its own pages
    missing = client.get("/api/does-not-exist")
    assert missing.status_code == 404 and "error" in missing.get_json()


# ---------- optional phone detection ----------
def test_phone_detection_is_off_by_default_and_never_called(client, student, monkeypatch):
    import phone_detector
    calls = []
    monkeypatch.setattr(phone_detector, "phone_visible", lambda raw: calls.append(1) or True)
    sid, _ = begin_exam(client, student)
    client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": face_frame()})
    assert calls == []


def test_phone_detection_starts_tracking_when_enabled(client, student, app, monkeypatch):
    import phone_detector
    app.config["ENABLE_PHONE_DETECTION"] = True
    monkeypatch.setattr(phone_detector, "phone_visible", lambda raw: True)
    sid, _ = begin_exam(client, student)
    response = client.post(f"/api/sessions/{sid}/frames", headers=student, json={"image": face_frame()}).get_json()
    assert response["phone"] is True
    with app.app_context():
        assert db.session.get(ExamSession, sid).vision_state["PHONE_DETECTED"]["start"] is not None


def test_phone_detection_switches_itself_off_without_the_model(monkeypatch):
    import phone_detector
    monkeypatch.setattr(phone_detector, "_disabled", False)
    monkeypatch.setattr(phone_detector, "MODEL_PATH", "/nonexistent/yolo.pt")
    assert phone_detector.phone_visible(b"x") is None and phone_detector._disabled is True


def test_a_finished_exam_can_never_restart_monitoring(client, student, proctor, app):
    import monitoring_service
    sid, _ = begin_exam(client, student)
    client.post(f"/api/sessions/{sid}/submit", headers=student)
    for _ in range(3):
        client.get(f"/api/sessions/{sid}/state", headers=student)
    kinds = [e["event_type"] for e in events(client, proctor, sid)]
    assert kinds.count("MONITORING_STARTED") == 1 and kinds[-1] == "EXAM_SUBMITTED"
    with app.app_context():
        session = db.session.get(ExamSession, sid)
        assert session.exam_status == "SUBMITTED" and session.monitoring_status == "STOPPED"
        assert monitoring_service.start_monitoring(session, app.config) is False