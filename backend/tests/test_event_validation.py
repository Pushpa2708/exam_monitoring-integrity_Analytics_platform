from datetime import datetime, timedelta

import pytest

from event_validation import (check_not_future, normalize_event_type, parse_timestamp,
                              validate_event, validate_sample)


def test_valid_event():
    assert validate_event("SESSION-101", "TAB_SWITCH", {})[0] is True


def test_missing_session_id():
    assert validate_event("", "TAB_SWITCH", {})[0] is False


def test_missing_event_type():
    assert validate_event("SESSION-101", "", {})[0] is False


def test_unsupported_event_type():
    assert validate_event("SESSION-101", "HELLO", {})[0] is False


def test_details_must_be_dict():
    assert validate_event("SESSION-101", "TAB_SWITCH", "invalid")[0] is False


def test_event_type_is_normalized():
    assert normalize_event_type(" tab_switch ") == "TAB_SWITCH"
    assert validate_event("SESSION-101", "tab_switch", {})[0] is True


def test_parse_timestamp_converts_to_utc():
    assert parse_timestamp("2026-10-21T09:15:02+05:30") == datetime(2026, 10, 21, 3, 45, 2)
    assert parse_timestamp("2026-10-21T09:15:02Z") == datetime(2026, 10, 21, 9, 15, 2)


def test_parse_timestamp_rejects_text():
    with pytest.raises(ValueError):
        parse_timestamp("yesterday")


def test_future_timestamp_is_rejected_but_small_skew_is_allowed():
    now = datetime(2026, 10, 21, 9, 0, 0)
    check_not_future(now + timedelta(seconds=60), 300, now)       # allowed
    with pytest.raises(ValueError):
        check_not_future(now + timedelta(minutes=10), 300, now)   # too far ahead


def test_valid_sample_is_cleaned():
    ok, _, sample = validate_sample({"state": "face_absent", "confidence": 0.8,
                                     "timestamp": "2026-10-21T09:00:00Z"})
    assert ok and sample["state"] == "FACE_ABSENT" and sample["confidence"] == 0.8


@pytest.mark.parametrize("bad", [
    {"state": "SMILING"},
    {"state": "FACE_PRESENT", "confidence": 1.5},
    {"state": "FACE_PRESENT", "confidence": "high"},
    {"state": "FACE_PRESENT", "timestamp": "yesterday"},
    {"state": "FACE_PRESENT", "reason": "x" * 200},
])
def test_invalid_samples_are_rejected(bad):
    assert validate_sample(bad)[0] is False