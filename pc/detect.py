"""V1.1 single-image compatibility layer over the shared V1.2 detector."""

from pathlib import Path
import sys
from threading import Lock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vision import (
    BACK_BOUNDARY,
    BASE_HEIGHT,
    MIDDLE_BOUNDARY,
    MODEL_PATH,
    Detector,
    count_by_zone,
    decode_image,
    zone_index,
)

_detector = None
_init_lock = Lock()
# Used by the original hardware/environment reports to inspect the active device.
_model = None


def detect_people(image_path):
    """Read an image from a local path, including paths with non-ASCII names."""
    return detect_image_bytes(Path(image_path).read_bytes())


def detect_image_bytes(image_bytes):
    """Decode an image in memory and return (front, middle, back) counts."""
    result = predict_image_bytes(image_bytes)
    return count_by_zone(result)


def predict_image_bytes(image_bytes):
    """Run one image with the same parameters for the UI and the evaluation script."""
    global _model, _detector
    image = decode_image(image_bytes)
    with _init_lock:
        if _detector is None:
            _detector = Detector(weights=MODEL_PATH)
            _model = _detector.model
    return _detector.predict_raw(image)
