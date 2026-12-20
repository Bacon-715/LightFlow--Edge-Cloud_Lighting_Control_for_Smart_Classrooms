"""Local YOLO inference. Invalid input or failed inference always raises."""

from dataclasses import dataclass
from math import isfinite
import os
from pathlib import Path
from threading import Lock
from time import perf_counter

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parents[1] / "pc" / "yolov8n.pt"
BASE_HEIGHT = 1280
BACK_BOUNDARY = 247
MIDDLE_BOUNDARY = 487


@dataclass(frozen=True, slots=True)
class Box:
    xyxy: tuple[float, float, float, float]
    confidence: float
    zone: int


@dataclass(frozen=True, slots=True)
class Detection:
    counts: tuple[int, int, int]
    boxes: tuple[Box, ...]
    inference_ms: float
    device: str


def zone_index(center_y, height):
    """0=front, 1=middle, 2=back. Use the V1.1 normalized boundaries."""
    if height <= 0 or not isfinite(center_y):
        raise ValueError("分区坐标或图像高度无效。")
    scale = height / BASE_HEIGHT
    if center_y < BACK_BOUNDARY * scale:
        return 2
    if center_y < MIDDLE_BOUNDARY * scale:
        return 1
    return 0


def decode_image(image_bytes):
    if not image_bytes:
        raise ValueError("图片为空。")
    try:
        frame = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    except (cv2.error, TypeError) as exc:
        raise ValueError("无法解码图片，请使用有效的 JPEG 或 PNG 文件。") from exc
    if frame is None:
        raise ValueError("无法解码图片，请使用有效的 JPEG 或 PNG 文件。")
    return frame


def _boxes(result):
    """Copy scalar outputs off the device so that callers retain no frames or tensors."""
    if result is None or result.boxes is None:
        raise RuntimeError("检测结果缺少人员框数据。")
    boxes = []
    for coords, conf in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist(), strict=True):
        x1, y1, x2, y2 = coords
        if not all(map(isfinite, coords)) or not 0 <= conf <= 1 or x1 >= x2 or y1 >= y2:
            raise RuntimeError("检测框坐标或置信度无效。")
        zone = zone_index((y1 + y2) / 2, result.orig_shape[0])
        boxes.append(Box((x1, y1, x2, y2), conf, zone))
    return tuple(boxes)


def _counts(boxes):
    counts = [0, 0, 0]
    for box in boxes:
        counts[box.zone] += 1
    return tuple(counts)


def count_by_zone(result):
    """Count people in one raw Ultralytics Results object."""
    return _counts(_boxes(result))


def _load(weights, device):
    os.environ.setdefault("YOLO_OFFLINE", "true")
    import torch
    from ultralytics import YOLO

    # A torch.device lets Ultralytics select the backend without rewriting
    # CUDA_VISIBLE_DEVICES, which could otherwise hide GPUs for subsequent runs.
    if device == "auto":
        device = "cuda:0" if torch.cuda.is_available() else "cpu"
    if device == "cuda:0" and not torch.cuda.is_available():
        raise RuntimeError("请求了 CUDA，但当前没有可用的显卡。")
    return YOLO(str(weights)), torch.device(device)


class Detector:
    """Create once per processing stream and reuse predict() for successive frames."""

    def __init__(self, weights=MODEL_PATH, device="auto", conf=0.20, iou=0.40, imgsz=640):
        self.weights = Path(weights).resolve()
        if not self.weights.is_file():
            raise FileNotFoundError(f"找不到本地 YOLO 权重 {self.weights}")
        if not 0 <= conf <= 1 or not 0 <= iou <= 1:
            raise ValueError("置信度和 IoU 必须在 0 到 1 之间。")
        if type(imgsz) is not int or imgsz <= 0:
            raise ValueError("模型输入边长必须是正整数。")
        target = str(device).strip().lower()
        if target == "0":
            target = "cuda:0"
        if target not in {"cpu", "cuda:0", "auto"}:
            raise ValueError("设备可选 auto、cpu、0 或 cuda:0。")
        if os.environ.get("CUDA_VISIBLE_DEVICES", "visible").strip() in {"", "-1"}:
            raise RuntimeError(
                "当前终端显式隐藏了 GPU。请在正常终端用 device='cpu' 或 'auto' 运行。"
            )
        self._lock = Lock()
        start = perf_counter()
        self.model, self._device = _load(self.weights, target)
        self.load_ms = (perf_counter() - start) * 1000
        self._params = dict(
            device=self._device,
            conf=conf,
            iou=iou,
            imgsz=imgsz,
            classes=[0],
            max_det=100,
            verbose=False,
            save=False,
        )

    @property
    def device(self):
        predictor = self.model.predictor
        return str(self._device if predictor is None else predictor.device)

    def predict_raw(self, frame):
        """Public adapter for V1.1 image tools that consume Ultralytics Results."""
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.ndim != 3
            or frame.shape[2] != 3
            or frame.size == 0
        ):
            raise ValueError("解码失败或图像无效，需要非空的 uint8 三通道 BGR 图像。")
        with self._lock:
            results = self.model(frame, **self._params)
            if not results or len(results) != 1 or results[0] is None or results[0].boxes is None:
                raise RuntimeError("模型未返回有效的检测结果。")
            return results[0]

    def predict(self, frame):
        """Return counts, boxes and processing time including postprocessing."""
        start = perf_counter()
        boxes = _boxes(self.predict_raw(frame))
        counts = _counts(boxes)
        return Detection(counts, boxes, (perf_counter() - start) * 1000, self.device)
