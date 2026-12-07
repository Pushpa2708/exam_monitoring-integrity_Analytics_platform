import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()
BASE_DIR = Path(__file__).resolve().parent


def _database_url():
    """Use DATABASE_URL if set, else MySQL from DB_* variables, else SQLite."""
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    if os.getenv("DB_NAME") and os.getenv("DB_USER"):
        password = quote_plus(os.getenv("DB_PASSWORD", ""))
        return (f"mysql+mysqlconnector://{os.getenv('DB_USER')}:{password}"

                f"@{os.getenv('DB_HOST', 'localhost')}:{os.getenv('DB_PORT', '3306')}"
                f"/{os.getenv('DB_NAME')}")
    return f"sqlite:///{BASE_DIR / 'examguard.db'}"


class Config:
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JSON_SORT_KEYS = False

    # Face-presence rules (all configurable in .env)
    ABSENCE_THRESHOLD_S = float(os.getenv("ABSENCE_THRESHOLD_S", "5"))
    MIN_CONFIDENCE = float(os.getenv("MIN_CONFIDENCE", "0.6"))
    STALE_AFTER_S = float(os.getenv("STALE_AFTER_S", "30"))
    MAX_FUTURE_SKEW_S = float(os.getenv("MAX_FUTURE_SKEW_S", "300"))

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    TOKEN_MAX_AGE_S = int(os.getenv("TOKEN_MAX_AGE_S", "28800"))
    SEED_DEMO_DATA = os.getenv("SEED_DEMO_DATA", "true").lower() == "true"
    MAX_FRAME_BYTES = 400_000
    ENABLE_PHONE_DETECTION = os.getenv("ENABLE_PHONE_DETECTION", "false").lower() == "true"
    MIN_SIMILARITY = float(os.getenv("MIN_SIMILARITY", "0.55"))
    USE_KAFKA = os.getenv("USE_KAFKA", "false").lower() == "true"
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    LOG_TO_FILE = True
    FRONTEND_DIR = str(BASE_DIR.parent / "frontend" / "dist")


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    USE_KAFKA = True
    SEED_DEMO_DATA = False
    LOG_TO_FILE = False