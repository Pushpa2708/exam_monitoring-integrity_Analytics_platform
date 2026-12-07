"""Login, tokens and role checks."""
from functools import wraps

from flask import current_app, g, jsonify, request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from database import db
from models import User


def hash_password(password):
    return generate_password_hash(password)


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="examguard-token")


def make_token(user):
    return _serializer().dumps({"uid": user.id, "role": user.role})


def check_login(username, password):
    user = User.query.filter_by(username=str(username or "").strip().lower()).first()
    if user and check_password_hash(user.password_hash, str(password or "")):
        return user
    return None


def _user_from_request():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        data = _serializer().loads(header[7:], max_age=current_app.config["TOKEN_MAX_AGE_S"])
    except BadSignature:
        return None
    return db.session.get(User, data["uid"])


def auth(*roles):
    """Require a valid token. If roles are given, the user must have one of them."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = _user_from_request()
            if user is None:
                return jsonify(error="Login required"), 401
            if roles and user.role not in roles:
                return jsonify(error="You are not allowed to do this"), 403
            g.user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator