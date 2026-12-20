"""Build a self-contained report with aggregates and scripted timelines only."""

import argparse
import csv
import json
from pathlib import Path
from .compare import RESULTS


def records(root, path, size):
    with (root / path).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != size:
        raise ValueError(f"{path} 记录数异常，请重新生成")
    return rows


def build(root):
    def load(path):
        return json.loads((root / path).read_text(encoding="utf-8"))

    tracks = load("tracking/tracks.json")
    if len(tracks["mot"]) != 10 or len(tracks["clip"]) != 30:
        raise ValueError("需要同时运行公开序列和项目视频实验")
    timeline = load("joint/timelines.json")
    data = dict(
        cases=timeline["cases"],
        timeline=timeline["timelines"],
        mot=tracks["mot"],
        settings=tracks["settings"],
        clip=[{k: v for k, v in row.items() if k != "inputs_sha256"} for row in tracks["clip"]],
        delay=records(root, "adaptive/delay-summary.csv", 84),
        joint=records(root, "joint/joint-summary.csv", 70),
        budget=records(root, "joint/weak-summary.csv", 20),
    )
    if len(data["cases"]) != 7 or sum(map(len, data["timeline"].values())) != 490:
        raise ValueError("联合时间轴不完整")
    if any(float(r["invalid_changes"]) != 0 for r in data["delay"]):
        raise ValueError("无效观察时输出发生变化，停止导出")
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace(
        "<", "\\u003c"
    )
    template = Path(__file__).with_name("tracking.html").read_text(encoding="utf-8")
    target = root / "跟踪与延时对照.html"
    target.write_text(template.replace("@@DATA@@", js), encoding="utf-8")
    print(target)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--results", type=Path, default=RESULTS / "v1.3.1")
    build(p.parse_args().results)
