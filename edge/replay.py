"""Windows/Linux PC replay. No ports, cameras or network. Feed the real firmware logic via pipes."""

import argparse
import binascii
import json
from pathlib import Path
import subprocess

from edge.export import HEADS, sha
from edge.post import people
from edge.compare import zones
from spatial.layout import load_layout


def packet(body):
    data = body.encode("ascii")
    return data + b"*" + f"{binascii.crc_hqx(data,65535):04X}".encode() + b"\n"


def verify(raw):
    if not raw.endswith(b"\n") or len(raw) >= 128:
        raise ValueError("缺少完整帧")
    body = raw.split(b"*", 1)[0].decode("ascii")
    if packet(body) != raw:
        raise ValueError("CRC 校验失败")
    return body


class Peer:
    def __init__(self, exe, room):
        self.proc = subprocess.Popen(
            [str(exe), "--peer"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        self.room = room

    def ask(self, t, body):
        self.proc.stdin.write(str(t).encode() + b" " + packet(body))
        self.proc.stdin.flush()
        return verify(self.proc.stdout.readline())

    def update(self, t, counts):
        tag, epoch, seq, stamp, manual, prior = self.ask(t, "Q5").split()
        if tag != "S5" or int(stamp) != t or manual != "0":
            raise RuntimeError("模拟器握手失败")
        fault = counts is None
        v = ["F5" if fault else "V5", epoch, int(seq) + 1, stamp]
        if not fault:
            v.extend([self.room.n, self.room.channels, *counts, *self.room.mapping])
        reply = self.ask(t, " ".join(str(x) for x in v)).split()
        if len(reply) != 5 or reply[:4] != ["A5", epoch, str(int(seq) + 1), "H" if fault else "O"]:
            raise RuntimeError("回执不符")
        if fault and reply[4] != prior:
            raise RuntimeError("感知异常时灯态发生变化")
        return reply[4]

    def close(self):
        self.proc.stdin.close()
        self.proc.stdout.close()
        if self.proc.wait(timeout=5):
            raise RuntimeError("控制器异常退出")


def run(args):
    import numpy as np
    import onnxruntime as ort

    src = args.model
    config = json.loads((src / "model.json").read_text(encoding="utf8"))
    items = json.loads((src / "samples.json").read_text(encoding="utf8"))["checks"]
    if not items or sha(src / "lightflow.onnx") != config["onnx_sha256"]:
        raise ValueError("请检查模型及样图清单")
    room = load_layout(args.layout)
    if room.channels > 6:
        raise ValueError("单板最多六路")
    sess = ort.InferenceSession(str(src / "lightflow.onnx"), providers=["CPUExecutionProvider"])
    results = []
    for i, item in enumerate(items):
        with np.load(src / "checks" / f"check_{i:03}.npz", allow_pickle=False) as z:
            img = z["images"]
        import hashlib

        if hashlib.sha256(img.tobytes()).hexdigest() != item["sha256"]:
            raise ValueError("输入数据不一致")
        boxes = people(sess.run(HEADS, {"images": img}), item["rect"])
        row = zones(boxes, room)
        if boxes and row["outside"] == len(boxes):
            raise ValueError("定位全部在标定范围外")
        results.append(row["counts"])
    for name in ("bf16", "int8"):
        path = args.cvi / ("lightflow_cv181x_" + name + ".cvimodel")
        check = json.loads(path.with_suffix(".check.json").read_text(encoding="utf8"))
        if (
            check["sha256"] != sha(path)
            or check["onnx_sha256"] != config["onnx_sha256"]
            or check["layout"] != room.fingerprint
        ):
            raise ValueError("模型文件、分区或回放记录不符")
        if [row["onnx"]["counts"] for row in check["checks"]] != results:
            raise ValueError("本轮 ONNX 结果与转换记录不一致")
        peer = Peer(args.controller, room)
        try:
            print(f"\n{name.upper()} 模拟器记录 → ESP32-S3 控制逻辑")
            for i, row in enumerate(check["checks"]):
                counts = row["cvi"]["counts"]
                start = i * 70000
                desired = "".join("1" if counts[z - 1] else "0" for z in room.mapping).ljust(6, "0")
                initial = peer.update(start, counts)
                if initial != desired or peer.update(start + 1000, None) != initial:
                    raise RuntimeError("灯态或故障保护不符")
                for sec in range(2, 63):
                    mask = peer.update(start + sec * 1000, [0] * room.n)
                    if mask != (initial if sec < 62 else "000000"):
                        raise RuntimeError("延时复核失败")
                print(
                    f"  {i+1:02d}   分区人数 {counts}   开灯 {initial}   故障保持 ✓   连续无人 60 秒后 {mask}"
                )
        finally:
            peer.close()
    print("\n复核通过。本次使用本机 ONNX 推理、已保存的芯片模拟器记录及固件控制逻辑。")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("controller", "model", "cvi", "layout"):
        p.add_argument("--" + key, type=Path, required=True)
    run(p.parse_args())
