"""Run: python check_db.py   (checks that the database in your .env can be reached)."""
from sqlalchemy import text

from app import create_app
from database import db

app = create_app()
with app.app_context():
    try:
        db.session.execute(text("SELECT 1"))
        print("Database connected:", db.engine.url.render_as_string(hide_password=True))
    except Exception as error:
        print("Connection failed:", error)