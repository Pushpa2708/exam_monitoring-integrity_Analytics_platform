from datetime import datetime, timedelta

from presence_tracker import PresenceTracker

T0 = datetime(2026, 10, 21, 9, 0, 0)


def t(seconds):
    return T0 + timedelta(seconds=seconds)


def run(samples, tracker=None, confidence=0.9):
    tracker = tracker or PresenceTracker("SESSION-T", absence_threshold_s=5, min_confidence=0.6)
    events = []
    for seconds, state in samples:
        events += tracker.add_sample(state, t(seconds), confidence)
    return tracker, events


def test_short_absence_is_ignored():
    _, events = run([(0, "FACE_PRESENT"), (1, "FACE_ABSENT"), (2, "FACE_PRESENT"), (3, "FACE_PRESENT")])
    assert events == []


def test_long_absence_becomes_one_event_with_duration():
    _, events = run([(0, "FACE_PRESENT"), (1, "FACE_ABSENT"), (3, "FACE_ABSENT"),
                     (7, "FACE_ABSENT"), (9, "FACE_PRESENT")])
    absent = [e for e in events if e["event_type"] == "FACE_ABSENT"]
    assert len(absent) == 1
    assert absent[0]["event_timestamp"] == t(1)          # absence began at the first absent sample
    assert absent[0]["end_time"] == t(9)
    assert absent[0]["duration_seconds"] == 8.0
    assert absent[0]["status"] == "CONFIRMED"


def test_no_event_per_sample():
    tracker, events = run([(i, "FACE_PRESENT") for i in range(200)])
    events += tracker.finish(t(200))
    assert len(events) == 1                              # one interval for 200 samples
    assert events[0]["duration_seconds"] == 200.0


def test_low_confidence_is_uncertain():
    _, events = run([(0, "FACE_PRESENT"), (10, "FACE_ABSENT")], confidence=0.4)
    tracker, events = run([(0, "FACE_PRESENT")], confidence=0.4)
    events += tracker.finish(t(5))
    assert events[0]["status"] == "UNCERTAIN"
    assert events[0]["confidence"] == 0.4


def test_detection_unavailable_is_separate_and_uncertain():
    tracker = PresenceTracker("SESSION-T")
    events = []
    events += tracker.add_sample("FACE_PRESENT", t(0), 0.9)
    events += tracker.add_sample("DETECTION_UNAVAILABLE", t(2), None, "camera_unavailable")
    events += tracker.add_sample("DETECTION_UNAVAILABLE", t(4), None)
    events += tracker.add_sample("FACE_PRESENT", t(6), 0.9)
    unavailable = [e for e in events if e["event_type"] == "DETECTION_UNAVAILABLE"]
    assert len(unavailable) == 1
    assert unavailable[0]["status"] == "UNCERTAIN"
    assert unavailable[0]["details"]["reason"] == "camera_unavailable"
    assert not [e for e in events if e["event_type"] == "FACE_ABSENT"]   # never a fake absence


def test_finish_closes_the_open_interval():
    tracker, events = run([(0, "FACE_PRESENT"), (1, "FACE_ABSENT"), (3, "FACE_ABSENT"), (7, "FACE_ABSENT")])
    events += tracker.finish(t(10))
    assert [e["event_type"] for e in events] == ["FACE_PRESENT", "FACE_ABSENT"]
    assert events[-1]["duration_seconds"] == 9.0


def test_short_absence_at_the_very_start_is_dropped():
    tracker, events = run([(0, "FACE_ABSENT"), (1, "FACE_PRESENT"), (2, "FACE_PRESENT")])
    events += tracker.finish(t(3))
    assert [e["event_type"] for e in events] == ["FACE_PRESENT"]


def test_state_survives_save_and_restore():
    first = PresenceTracker("SESSION-T")
    run([(0, "FACE_PRESENT"), (1, "FACE_ABSENT"), (3, "FACE_ABSENT")], first)
    restored = PresenceTracker.from_dict("SESSION-T", first.to_dict())
    _, events = run([(7, "FACE_ABSENT"), (9, "FACE_PRESENT")], restored)
    assert [e["event_type"] for e in events] == ["FACE_PRESENT", "FACE_ABSENT"]
    assert events[-1]["duration_seconds"] == 8.0


def test_unknown_state_raises():
    import pytest
    with pytest.raises(ValueError):
        PresenceTracker("SESSION-T").add_sample("SMILING", t(0))