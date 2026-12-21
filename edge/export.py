"""Static YOLOv8n split heads for the CV181x compiler, no edits to Ultralytics."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
from types import MethodType

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STRIDES = (8, 16, 32)
HEADS = [f"{name}_s{s}" for s in STRIDES for name in ("box", "cls")]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, obj):
    path.write_text(
        json.dumps(obj, indent=2, allow_nan=False, ensure_ascii=False) + "\n", encoding="utf8"
    )


def inputs(frame, h, w):
    """Pad equally, odd remainder on right/bottom, RGB NCHW in [0,1]."""
    if (
        frame is None
        or frame.ndim != 3
        or frame.size == 0
        or frame.shape[2] != 3
        or frame.dtype != np.uint8
    ):
        raise ValueError("需要非空 8 位三通道图像")
    ih, iw = frame.shape[:2]
    scale = min(w / iw, h / ih)
    fw, fh = max(1, round(iw * scale)), max(1, round(ih * scale))
    left, top = (w - fw) // 2, (h - fh) // 2
    rgb = np.full((h, w, 3), 114, dtype=np.uint8)
    rgb[top : top + fh, left : left + fw] = cv2.resize(frame, (fw, fh))[:, :, ::-1]
    return np.ascontiguousarray(rgb.transpose(2, 0, 1)[None], dtype=np.float32) / 255, [
        left,
        top,
        fw,
        fh,
    ]


def split(head, features):
    return tuple(v for i, x in enumerate(features) for v in (head.cv2[i](x), head.cv3[i](x)))


def export(weights, dest, shape):
    os.environ["YOLO_OFFLINE"] = "true"
    os.environ["YOLO_AUTOINSTALL"] = "False"
    import onnx
    import onnxruntime as ort
    import torch
    from ultralytics import YOLO

    torch.set_num_threads(2)
    model = YOLO(str(weights)).model.cpu().float().eval()
    model.fuse(verbose=False)
    head = model.model[-1]
    if (
        head.nc != 80
        or head.reg_max != 16
        or model.names[0] != "person"
        or tuple(head.stride.tolist()) != STRIDES
    ):
        raise ValueError("需要 COCO YOLOv8n，步长 8/16/32，DFL 16 桶，person 类别 0")
    dummy = torch.rand((1, 3, *shape), generator=torch.Generator().manual_seed(20))
    with torch.no_grad():
        orig = model(dummy)[0].numpy()
        head.forward = MethodType(split, head)
        ref = model(dummy)
        dest.mkdir(parents=True, exist_ok=False)
        target = dest / "lightflow.onnx"
        torch.onnx.export(
            model,
            dummy,
            str(target),
            input_names=["images"],
            output_names=HEADS,
            opset_version=13,
            dynamo=False,
            do_constant_folding=True,
        )
    onnx.checker.check_model(str(target), full_check=True)
    session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
    heads = session.run(HEADS, {"images": dummy.numpy()})
    errors = []
    for k, (pred, v) in enumerate(zip(heads, ref, strict=True)):
        s = STRIDES[k // 2]
        if pred.shape != (1, 80 if k % 2 else 64, shape[0] // s, shape[1] // s):
            raise ValueError(f"分支形状不符 {pred.shape}")
        np.testing.assert_allclose(pred, v.numpy(), rtol=3e-4, atol=2e-4)
        errors.append(float(np.max(np.abs(pred - v.numpy()))))
    from edge.post import decode_dense

    restored = decode_dense(heads)
    np.testing.assert_allclose(restored, orig[0], atol=0.004, rtol=0.0001)
    details = dict(
        weights_sha256=sha(weights),
        onnx_sha256=sha(target),
        opset=13,
        chip="cv181x",
        versions={
            x: metadata.version(x) for x in ("ultralytics", "torch", "numpy", "onnx", "onnxruntime")
        },
        input=dict(name="images", shape=list(dummy.shape), format="RGB NCHW float32 /255", pad=114),
        classes=80,
        person=0,
        reg_max=16,
        strides=STRIDES,
        outputs={k: list(a.shape) for k, a in zip(HEADS, heads)},
        pt_ort_raw_max_abs=errors,
        pt_ort_boxes_max_abs=float(np.max(abs(orig[0, :4] - restored[:4]))),
        pt_ort_scores_max_abs=float(np.max(abs(orig[0, 4:] - restored[4:]))),
    )
    dump(dest / "model.json", details)
    print("ONNX checked", details["onnx_sha256"], details["pt_ort_boxes_max_abs"])


def samples(video, folder, dest, shape, count):
    model = json.loads((dest / "model.json").read_text(encoding="utf8"))
    if (
        model["input"]["shape"][2:] != list(shape)
        or sha(dest / "lightflow.onnx") != model["onnx_sha256"]
    ):
        raise ValueError("模型与说明不匹配")
    if count < 1:
        raise ValueError("至少需要一帧")
    cap = cv2.VideoCapture(str(video))
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not cap.isOpened() or n < count:
            raise ValueError("视频不可用或帧数不足")
        calib = dest / "calibration"
        calib.mkdir(exist_ok=False)
        frames = []
        seen = set()
        order = np.linspace(0, n - 1, min(n, count * 3), dtype=int)
        for idx in np.concatenate([order[k::3] for k in range(3)]):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
            ok, f = cap.read()
            if not ok:
                continue
            v, rect = inputs(f, *shape)
            key = hashlib.sha256(v.tobytes()).hexdigest()
            if key in seen:
                continue
            seen.add(key)
            np.savez(calib / f"frame_{len(frames):03}.npz", images=v)
            frames.append(dict(frame=int(idx), sha256=key, rect=rect))
            if len(frames) == count:
                break
        if len(frames) < count:
            raise ValueError(f"不同输入数量不足 {len(frames)}/{count}")
    finally:
        cap.release()
    holdout = dest / "checks"
    holdout.mkdir(exist_ok=False)
    checks = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp"}:
            v, rect = inputs(cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1), *shape)
            key = hashlib.sha256(v.tobytes()).hexdigest()
            if key in seen:
                continue
            seen.add(key)
            np.savez(holdout / f"check_{len(checks):03}.npz", images=v)
            checks.append(dict(sha256=key, rect=rect))
    if not checks:
        raise ValueError("需要与校准输入不同的检验图片")
    dump(dest / "samples.json", dict(frames=frames, checks=checks, video_sha256=sha(video)))
    print("Distinct calibration and check inputs", len(frames), len(checks))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--weights", type=Path, default=ROOT / "pc/yolov8n.pt")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--size", type=int, nargs=2, metavar=("HEIGHT", "WIDTH"), default=(640, 640))
    p.add_argument("--video", type=Path)
    p.add_argument("--samples-only", action="store_true")
    p.add_argument("--images", type=Path, default=ROOT / "data")
    p.add_argument("--count", type=int, default=48)
    a = p.parse_args()
    if any(x % 32 or not 160 <= x <= 1280 for x in a.size):
        p.error("高宽应为 160～1280 之间的 32 倍数")
    if a.samples_only and not a.video:
        p.error("需要 --video")
    if not a.samples_only:
        export(a.weights, a.out, a.size)
    if a.video:
        samples(a.video, a.images, a.out, a.size, a.count)
