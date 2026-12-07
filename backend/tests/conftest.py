from datetime import timedelta

import pytest

from app import create_app
from config import TestConfig
from database import db
from models import utcnow


@pytest.fixture
def app():
    app = create_app(TestConfig)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def base_time():
    """Starts 15 seconds ago, so samples up to +10 s are never in the future."""
    return utcnow() - timedelta(seconds=15)


def _login(client, username, password):
    response = client.post("/api/login", json={"username": username, "password": password})
    return {"Authorization": "Bearer " + response.get_json()["token"]}


@pytest.fixture
def student(client):
    return _login(client, "priya", "priya123")


@pytest.fixture
def other_student(client):
    return _login(client, "aarav", "aarav123")


@pytest.fixture
def proctor(client):
    return _login(client, "proctor", "proctor123")