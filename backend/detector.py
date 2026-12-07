"""OpenCV vision for ONE camera frame. Frames are decoded in memory and never stored.

analyze() returns a dict:
  state       FACE_PRESENT / FACE_ABSENT / DETECTION_UNAVAILABLE
  faces       number of frontal faces found
  head        "sideways" when only a side (profile) face is found, else None
  similarity  0..1 match with the enrolled face, or None
  reason      why detection was unavailable (low_light, bad_frame, ...)
Poor light or a broken frame gives DETECTION_UNAVAILABLE, never FACE_ABSENT, so a technical
problem is not mistaken for a confirmed absence.
"""
PRESENT, ABSENT, UNAVAILABLE = "FACE_PRESENT", "FACE_ABSENT", "DETECTION_UNAVAILABLE"
MIN_BRIGHTNESS = 35            # 0-255; darker frames are too dark to judge
FACE_SIZE = 100                # enrolled faces are stored as 100x100 grayscale
_cascades = {}


def _cv():
    import cv2
    import numpy as np
    return cv2, np


def _cascade(cv2, name):
    if name not in _cascades:
        _cascades[name] = cv2.CascadeClassifier(cv2.data.haarcascades + name)
    return _cascades[name]


def _gray(data):
    cv2, np = _cv()
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    return image if image is not None and image.size else None


def _frontal(cv2, gray):
    cascade = _cascade(cv2, "haarcascade_frontalface_default.xml")
    if cascade.empty():
        return None
    size = _min_face(gray)
    return cascade.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.1, minNeighbors=6,
                                    minSize=(size, size))


def _min_face(gray):
    """Smallest face to accept: 12% of the frame width. Stops small false detections."""
    return max(40, int(gray.shape[1] * 0.12))


def _normalise(cv2, gray, box):
    x, y, w, h = [int(v) for v in box]
    crop = cv2.resize(gray[y:y + h, x:x + w], (FACE_SIZE, FACE_SIZE))
    return cv2.equalizeHist(crop)


def similarity(cv2, np, a, b):
    """Normalised correlation of two same-size face crops, mapped to 0..1."""
    value = float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0][0])
    return max(0.0, min(1.0, (value + 1.0) / 2.0)) if value == value else 0.0


def analyze(data, template_png=None):
    result = {"state": UNAVAILABLE, "faces": 0, "head": None, "similarity": None, "reason": None}
    try:
        cv2, np = _cv()
    except ImportError:
        result["reason"] = "opencv_not_installed"
        return result
    if not hasattr(cv2, "CascadeClassifier"):        # OpenCV 5 removed it: use opencv-python-headless<5
        result["reason"] = "opencv_version_unsupported"
        return result
    gray = _gray(data)
    if gray is None:
        result["reason"] = "bad_frame"
        return result
    if float(gray.mean()) < MIN_BRIGHTNESS:
        result["reason"] = "low_light"
        return result
    faces = _frontal(cv2, gray)
    if faces is None:
        result["reason"] = "cascade_missing"
        return result
    result["faces"] = len(faces)
    if len(faces):
        result["state"] = PRESENT
        if len(faces) == 1 and template_png:
            template = _gray(template_png)
            if template is not None and template.shape == (FACE_SIZE, FACE_SIZE):
                result["similarity"] = round(similarity(cv2, np, _normalise(cv2, gray, faces[0]), template), 2)
        return result
    # No frontal face: a side (profile) face means the head is turned, not that the student left.
    profile = _cascade(cv2, "haarcascade_profileface.xml")
    equalised = cv2.equalizeHist(gray)
    size = (_min_face(gray), _min_face(gray))
    sideways = (not profile.empty()) and (
        len(profile.detectMultiScale(equalised, 1.1, 6, minSize=size))
        or len(profile.detectMultiScale(cv2.flip(equalised, 1), 1.1, 6, minSize=size)))
    result["state"] = PRESENT if sideways else ABSENT
    result["head"] = "sideways" if sideways else None
    return result


def extract_face(data):
    """For enrolment. Returns (ok, message, template_png). Needs exactly one clear frontal face."""
    try:
        cv2, np = _cv()
    except ImportError:
        return False, "OpenCV is not installed on the server", None
    if not hasattr(cv2, "CascadeClassifier"):
        return False, "This OpenCV version has no face detector. Install opencv-python-headless<5 (see requirements.txt).", None
    gray = _gray(data)
    if gray is None:
        return False, "The photo could not be read", None
    if float(gray.mean()) < MIN_BRIGHTNESS:
        return False, "The photo is too dark. Improve the lighting and try again.", None
    faces = _frontal(cv2, gray)
    if faces is None:
        return False, "Face detector is not available on the server", None
    if len(faces) == 0:
        return False, "No face found. Look straight at the camera.", None
    if len(faces) > 1:
        return False, "More than one face found. Only the candidate should be visible.", None
    ok, png = cv2.imencode(".png", _normalise(cv2, gray, faces[0]))
    return (True, "Face captured", png.tobytes()) if ok else (False, "Could not save the face", None)