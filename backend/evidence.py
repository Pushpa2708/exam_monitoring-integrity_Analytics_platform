from pathlib import Path
from uuid import uuid4
from werkzeug.utils import secure_filename

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB


def validate_evidence_file(file):
    if file is None or not file.filename:
        return False, "No evidence file provided"

    safe_name = secure_filename(file.filename)

    if not safe_name:
        return False, "Invalid filename"

    extension = Path(safe_name).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        return False, "Only PNG, JPG and WEBP files are allowed"

    file.stream.seek(0, 2)
    file_size = file.stream.tell()
    file.stream.seek(0)

    if file_size == 0:
        return False, "Empty files are not allowed"

    if file_size > MAX_FILE_SIZE:
        return False, "Maximum evidence file size is 5 MB"

    stored_name = f"{uuid4().hex}{extension}"

    return True, {
        "original_filename": safe_name,
        "stored_filename": stored_name,
        "size_bytes": file_size,
        "content_type": file.mimetype,
    }