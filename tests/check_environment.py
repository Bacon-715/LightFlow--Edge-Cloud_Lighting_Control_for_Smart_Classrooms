"""通过项目原有单图入口验证运行环境及模型实际使用的设备。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import sys


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-cuda", action="store_true", help="未使用 CUDA 时返回错误")
    args = parser.parse_args()

    # On this Windows installation querying the CUDA runtime with all devices
    # hidden can terminate Python before it can report the configuration error.
    visible_devices = os.environ.get("CUDA_VISIBLE_DEVICES")
    if visible_devices is not None and visible_devices.strip() in ("", "-1"):
        parser.exit(1, "CUDA_VISIBLE_DEVICES 已隐藏全部显卡。请在显卡可见的终端运行自检。\n")

    os.environ["YOLO_OFFLINE"] = "true"
    sys.path.insert(0, str(ROOT / "pc"))
    import cv2
    import numpy
    import torch
    import torchvision
    import ultralytics
    import detect

    if args.require_cuda and not torch.cuda.is_available():
        parser.exit(1, f"CUDA 不可用，请检查解释器和 PyTorch 版本。当前解释器为 {sys.executable}\n")

    image = ROOT / "data" / "test.jpg"
    for path in (detect.MODEL_PATH, image):
        if not path.is_file():
            parser.exit(1, f"缺少本地文件 {path}\n")

    front, middle, back = detect.detect_people(image)
    model = detect._model
    device = model.predictor.device
    weights_device = next(model.model.parameters()).device
    if device != weights_device or (args.require_cuda and device.type != "cuda"):
        parser.exit(1, f"推理设备检查失败，推理器在 {device}，权重在 {weights_device}。\n")

    report = {
        "python": platform.python_version(),
        "interpreter": sys.executable,
        "torch": torch.__version__,
        "torchvision": torchvision.__version__,
        "ultralytics": ultralytics.__version__,
        "ultralytics_source": ultralytics.__file__,
        "opencv": cv2.__version__,
        "numpy": numpy.__version__,
        "torch_cuda": torch.version.cuda,
        "gpu": torch.cuda.get_device_name(device) if device.type == "cuda" else None,
        "predictor_device": str(device),
        "weights_device": str(weights_device),
        "weights_sha256": hashlib.sha256(detect.MODEL_PATH.read_bytes()).hexdigest(),
        "image": image.relative_to(ROOT).as_posix(),
        "predictions": {"front": front, "middle": middle, "back": back},
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
