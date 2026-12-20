"""Exercise the real detector and local TCP simulator under controlled faults. No board or camera."""

from datetime import datetime
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from communication import Controller
from pipeline import process
from simulator import Simulator
from vision import Detector, decode_image
from run_video import DEFAULT_RESULTS


def exercise():
    detector = Detector()
    full = decode_image((ROOT / "data/test.jpg").read_bytes())
    empty = decode_image(next((ROOT / "data/testpictures").glob("8ca643*.png")).read_bytes())
    results = []
    with Simulator() as sim:
        link = Controller("127.0.0.1", sim.tcp_port, sim.http_port, timeout=0.4, simulator=sim)

        def check(label, frame, lamps, *, error=None, ack=1, fault=None):
            if fault:
                sim.inject_fault(fault, delay=0.8)
            row, _ = process(frame, detector, link)
            actual = "".join(map(str, sim.status()["gpioLevels"]))
            record = {
                "case": label,
                **{k: v for k, v in row.items() if k != "boxes"},
                "actual": actual,
                "expected": lamps,
            }
            record["passed"] = (
                row.get("error_type") == error
                and row.get("ack") == ack
                and actual == lamps
                and row["detection_valid"] == int(ack is not None)
            )
            results.append(record)
            print(label, record["passed"], actual)

        check("有人基线", full, "111111")
        check("采集失败", None, "111111", error="capture", ack=None)
        check("输入形状异常", np.zeros((8, 8), np.uint8), "111111", error="inference", ack=None)
        check("发送途中断线", empty, "111111", error="communication", ack=0, fault="disconnect")
        check("接收超时", empty, "111111", error="communication", ack=0, fault="timeout")
        check("有效空教室", empty, "000000")
        check("已执行但回执丢失", full, "111111", error="communication", ack=0, fault="drop_ack")
        check("通信恢复后重新发送", empty, "000000")

    report = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "device": detector.device,
        "target": "simulator",
        "cases": results,
        "passed": all(r["passed"] for r in results),
    }
    DEFAULT_RESULTS.mkdir(parents=True, exist_ok=True)
    (DEFAULT_RESULTS / "failure-check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report["passed"]


if __name__ == "__main__":
    raise SystemExit(0 if exercise() else 1)
