import logging
import os

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import NotFound

import api_candidate
import api_proctor
from api_utils import error
from auth import auth, check_login, make_token
from config import Config
from database import db
from logging_config import setup_logging

from seed import seed_core, seed_samples

log = logging.getLogger("examguard")


def create_app(config=Config):
    app = Flask(__name__)
    app.config.from_object(config)
    setup_logging(app.config["LOG_LEVEL"], app.config["LOG_TO_FILE"])
    db.init_app(app)
    with app.app_context():
        import models  # noqa: F401  (registers the tables)
        db.create_all()
        seed_core()
        if app.config["SEED_DEMO_DATA"]:
            seed_samples()

    app.register_blueprint(api_candidate.bp)
    app.register_blueprint(api_proctor.bp)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "message": "ExamGuard backend is running"}, 200

    @app.post("/api/login")
    def login():
        data = request.get_json(silent=True) or {}
        user = check_login(data.get("username"), data.get("password"))
        if user is None:
            log.warning("Failed login for %r", str(data.get("username"))[:40])
            return error("Wrong username or password", 401)
        return {"token": make_token(user),
                "user": {"id": user.id, "name": user.name, "role": user.role}}, 200

    @app.get("/api/me")
    @auth()
    def me():
        from flask import g
        return {"id": g.user.id, "name": g.user.name, "role": g.user.role}, 200

    @app.get("/", defaults={"name": ""})
    @app.get("/<path:name>")
    def frontend(name):
        """Serve the built React app (frontend/dist). During development use `npm run dev` instead."""
        if name.startswith("api/"):
            return error("Not found", 404)
        folder = app.config["FRONTEND_DIR"]
        try:
            if name:
                return send_from_directory(folder, name)
        except NotFound:
            pass
        if os.path.exists(os.path.join(folder, "index.html")):
            return send_from_directory(folder, "index.html")
        return {"message": "ExamGuard API is running. Build the web app with: cd frontend && npm install && npm run build "
                           "(or run `npm run dev` and open http://localhost:5173)."}, 200

    @app.errorhandler(404)
    def not_found(_):
        return error("Not found", 404)

    @app.errorhandler(405)
    def method_not_allowed(_):
        return error("Method not allowed", 405)

    @app.errorhandler(500)
    def server_error(e):
        log.exception("Unhandled error: %s", e)
        return error("Server error", 500)

    return app


if __name__ == "__main__":
    create_app().run(debug=True, port=5000)