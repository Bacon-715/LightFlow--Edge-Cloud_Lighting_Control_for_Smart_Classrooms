"""Run YOLOv8n locally and count people in the front, middle and back zones."""

from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO


MODEL_PATH = Path(__file__).with_name("yolov8n.pt")
BASE_HEIGHT = 1280
BACK_BOUNDARY = 247
MIDDLE_BOUNDARY = 487
_model = None


def detect_people(image_path):
    """Read an image from a local path, including paths with non-ASCII names."""
    return detect_image_bytes(Path(image_path).read_bytes())


def detect_image_bytes(image_bytes):
    """Decode an image in memory and return (front, middle, back) counts."""
    global _model

    if not image_bytes:
        raise ValueError("图片为空。")
    try:
        image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as error:
        raise ValueError("无法解码图片，请使用有效的 JPEG 或 PNG 文件。") from error
    if image is None:
        raise ValueError("无法解码图片，请使用有效的 JPEG 或 PNG 文件。")

    if _model is None:
        if not MODEL_PATH.is_file():
            raise FileNotFoundError("请将 YOLOv8n 权重 yolov8n.pt 放在 pc/ 目录。")
        _model = YOLO(str(MODEL_PATH))

    scale = image.shape[0] / BASE_HEIGHT
    back_line = BACK_BOUNDARY * scale
    middle_line = MIDDLE_BOUNDARY * scale
    results = _model(
        image, classes=[0], conf=0.20, iou=0.40, max_det=100, verbose=False, save=False
    )

    front = middle = back = 0
    for result in results:
        if result.boxes is None:
            continue
        for _, top, _, bottom in result.boxes.xyxy.tolist():
            center_y = (top + bottom) / 2
            if center_y < back_line:
                back += 1
            elif center_y < middle_line:
                middle += 1
            else:
                front += 1
    return front, middle, back
