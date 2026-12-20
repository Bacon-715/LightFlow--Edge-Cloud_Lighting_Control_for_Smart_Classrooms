"""Persistent BGR person detector shared by image and video inputs."""

from .detector import (
    BACK_BOUNDARY,
    BASE_HEIGHT,
    MIDDLE_BOUNDARY,
    MODEL_PATH,
    Box,
    Detection,
    Detector,
    count_by_zone,
    decode_image,
    zone_index,
)

__all__ = [
    "BACK_BOUNDARY",
    "BASE_HEIGHT",
    "MIDDLE_BOUNDARY",
    "MODEL_PATH",
    "Box",
    "Detection",
    "Detector",
    "count_by_zone",
    "decode_image",
    "zone_index",
]
