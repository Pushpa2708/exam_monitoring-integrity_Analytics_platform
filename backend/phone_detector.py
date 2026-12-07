"""Optional phone detection with YOLO (the same idea as the reference project).

Off by default. To turn it on:  pip install ultralytics  ->  put yolov8n.pt in the backend folder
(or set YOLO_MODEL_PATH)  ->  ENABLE_PHONE_DETECTION=true in .env.
If anything is missing, the feature switches itself off and the exam continues normally.
The frame is analysed in memory and never stored.
"""
import logging
import os

log = logging.getLogger("examguard")
MODEL_PATH = os.getenv("YOLO_MODEL_PATH", "yolov8n.pt")
PHONE_CLASS = 67            # "cell phone" in the COCO labels
_model = None
_disabled = False


def phone_visible(jpeg_bytes):
    """True if a phone is seen, False if not, None if detection is not available."""
    global _model, _disabled
    if _disabled:
        return None
    try:
        import cv2
        import numpy as np
        if _model is None:
            from ultralytics import YOLO
            if not os.path.exists(MODEL_PATH):
                raise FileNotFoundError(MODEL_PATH)
            _model = YOLO(MODEL_PATH)
        image = cv2.imdecode(np.frombuffer(jpeg_bytes, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return None
        results = _model.predict(image, classes=[PHONE_CLASS], conf=0.5, verbose=False)
        return any(len(r.boxes) for r in results)
    except Exception as error:          # missing package, missing model file, runtime error
        _disabled = True
        log.warning("Phone detection turned off: %s", error)
        return None