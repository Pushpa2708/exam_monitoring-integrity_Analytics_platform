from kafka_client import send_event

event = {
    "event_id": "TEST-002",
    "session_id": "SESSION-101",
    "event_type": "TAB_SWITCH",
    "details": {
        "message": "Testing ExamGuard Python Producer"
    }
}

result = send_event(event)

print("Kafka message sent:", result)