import base64
from datetime import timedelta

import cv2
import numpy as np


def iso(dt):
    return dt.isoformat() + "Z"


def at(base, seconds):
    return base + timedelta(seconds=seconds)


def jpeg(image):
    return base64.b64encode(cv2.imencode(".jpg", image)[1].tobytes()).decode()


def face_frame():
    """A real photo of one face (scikit-image sample), as base64 JPEG."""
    from skimage import data
    return jpeg(cv2.cvtColor(data.astronaut(), cv2.COLOR_RGB2BGR))


def blank_frame(value):
    return jpeg(np.full((240, 320, 3), value, np.uint8))