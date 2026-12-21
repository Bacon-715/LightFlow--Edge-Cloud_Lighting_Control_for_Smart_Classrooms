"""Compare an exported model with the CV181x PC simulator. No images in the report."""

import argparse
import json
from pathlib import Path

import numpy as np

from edge.export import HEADS, dump, sha
from edge.post import people
from spatial.layout import load_layout
from spatial.projection import Sensor


def match(a, b):
    candidates = []
    for i, (x, y, u, v, _) in enumerate(a):
        for j, (r, s, t, w, _) in enumerate(b):
            area = max(0, min(u, t) - max(x, r)) * max(0, min(v, w) - max(y, s))
            iou = area / ((u - x) * (v - y) + (t - r) * (w - s) - area)
            if iou >= 0.50:
                candidates.append((iou, i, j))
    used_a, used_b = set(), set()
    for _, i, j in sorted(candidates, reverse=True):
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
    return len(used_a)


def zones(boxes, room):
    pts = [((x + u) / 2, (y + v) / 2 if room.anchor == "center" else v) for x, y, u, v, _ in boxes]
    counts, _, outside = Sensor(room).assign(pts, image=True)
    return dict(counts=list(counts), outside=outside)


def evaluate(directory, model, layout, fixtures=False):
    import onnxruntime as ort
    import pyruntime_cvi as rt

    cfg = json.loads((directory / "model.json").read_text(encoding="utf8"))
    if sha(directory / "lightflow.onnx") != cfg["onnx_sha256"]:
        raise ValueError("wrong ONNX")
    room = load_layout(layout)
    meta = json.loads((directory / "samples.json").read_text(encoding="utf8"))
    sess = ort.InferenceSession(
        str(directory / "lightflow.onnx"), providers=["CPUExecutionProvider"]
    )
    net = rt.Model(str(model), output_all_tensors=False)
    if (
        len(net.inputs) != 1
        or net.inputs[0].data.dtype != np.float32
        or list(net.inputs[0].data.shape) != cfg["input"]["shape"]
    ):
        raise ValueError("expected normalized float32 RGB")
    heads = {a.name.split("_Conv")[0]: a for a in net.outputs}
    if len(net.outputs) != 6 or set(heads) != set(HEADS):
        raise ValueError("wrong outputs")
    for k, node in heads.items():
        if list(node.data.shape) != cfg["outputs"][k] or node.data.dtype != np.float32:
            raise ValueError(k)
    results = []
    for i, row in enumerate(meta["checks"]):
        with np.load(directory / "checks" / f"check_{i:03}.npz", allow_pickle=False) as z:
            img = z["images"]
        import hashlib

        if hashlib.sha256(img.tobytes()).hexdigest() != row["sha256"]:
            raise ValueError("wrong input")
        left, top, w, h = row["rect"]
        if fixtures:
            # Private VPSS test input, resized RGB, without padding.
            cropped = img[0, :, top : top + h, left : left + w].transpose(1, 2, 0)
            (directory / "checks" / f"{i:03}.rgb").write_bytes(
                np.rint(cropped * 255).astype(np.uint8).tobytes()
            )
        ref = sess.run(HEADS, {"images": img})
        np.copyto(net.inputs[0].data, img)
        net.forward()
        out = [heads[k].data.copy() for k in HEADS]
        a, b = [people(v, row["rect"]) for v in (ref, out)]
        ra, rb = zones(a, room), zones(b, room)
        same = sum(bool(x) == bool(y) for x, y in zip(ra["counts"], rb["counts"]))
        results.append(
            dict(
                id=i,
                onnx=ra,
                cvi=rb,
                ref_boxes=len(a),
                cvi_boxes=len(b),
                matched=match(a, b),
                same_occupancy=same,
                mean_abs_logit=[float(np.mean(np.abs(x - y))) for x, y in zip(ref, out)],
            )
        )
    totals = {
        k: sum(r[k] for r in results)
        for k in ("ref_boxes", "cvi_boxes", "matched", "same_occupancy")
    }
    totals["zone_checks"] = len(results) * room.n
    return dict(
        model=model.name,
        sha256=sha(model),
        size=model.stat().st_size,
        onnx_sha256=cfg["onnx_sha256"],
        simulator="pyruntime_cvi",
        layout=room.fingerprint,
        threshold=0.20,
        nms_iou=0.4,
        match_iou=0.50,
        reference="ONNX, not annotated ground truth",
        totals=totals,
        checks=results,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("model", type=Path)
    p.add_argument("--layout", type=Path, required=True)
    p.add_argument("--fixtures", action="store_true")
    a = p.parse_args()
    result = evaluate(a.model.parent, a.model, a.layout, a.fixtures)
    dump(a.model.with_suffix(".check.json"), result)
    print(result["totals"])
