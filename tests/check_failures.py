"""Exercise the real detector and local TCP simulator under controlled faults. No board or camera."""

from datetime import datetime
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from communication.temporal import TemporalController
from control import Settings
from pipeline import process
from simulator import Simulator
from vision import Detector, decode_image
from run_video import DEFAULT_RESULTS


def exercise():
    detector = Detector(device="cpu")
    full = decode_image((ROOT / "data/test.jpg").read_bytes())
    empty = decode_image(next((ROOT / "data/testpictures").glob("8ca643*.png")).read_bytes())
    detector.predict(full)
    results = []
    with Simulator() as sim:
        link = TemporalController(
            "127.0.0.1",
            sim.tcp_port,
            sim.http_port,
            timeout=0.4,
            simulator=sim,
            settings=Settings(),
        )
        link.heartbeat()

        def check(label, frame, lamps, *, error=None, ack=1, fault=None):
            if fault:
                sim.inject_fault(fault, delay=0.8)
            row, _ = process(frame, detector, link, at=len(results))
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
        check("单帧报零，延时保留", empty, "111111")
        check("已执行但回执丢失", full, "111111", error="communication", ack=0, fault="drop_ack")
        check("恢复后重新计时", empty, "111111")
        for i in range(1, 60):
            row, _ = process(empty, detector, link, at=len(results) - 1 + i)
            if row.get("ack") != 1 or row.get("lamp_states") != "111111" or row.get("error_type"):
                raise AssertionError(f"提前关灯或通信失败，已等待 {i} 秒")
        row, _ = process(empty, detector, link, at=len(results) - 1 + 60)
        actual = "".join(map(str, sim.status()["gpioLevels"]))
        results.append(
            {
                "case": "重新确认无人满 60 秒",
                "ack": row.get("ack"),
                "detection_valid": row["detection_valid"],
                "actual": actual,
                "expected": "000000",
                "passed": actual == "000000" and row.get("ack") == 1 and not row.get("error_type"),
            }
        )
        print(results[-1]["case"], results[-1]["passed"], actual)

    report = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "device": detector.device,
        "target": "simulator",
        "cases": results,
        "clock": "simulated seconds, no wall-clock wait",
        "passed": all(r["passed"] for r in results),
    }
    DEFAULT_RESULTS.mkdir(parents=True, exist_ok=True)
    (DEFAULT_RESULTS / "failure-check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report["passed"]


if __name__ == "__main__":
    raise SystemExit(0 if exercise() else 1)
