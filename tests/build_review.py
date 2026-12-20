"""Create an offline, portable run summary from audited video runs. No input frames embedded."""

import argparse
import base64
import csv
from html import escape
import json
from pathlib import Path
from statistics import mean
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = (
    ROOT.parents[1] / "Results"
    if ROOT.parent.name == "Code" and ROOT.parents[1].name == "V1.3"
    else ROOT / "runs"
)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rollup(records):
    # Preserve each bin's peaks, even when showing a two-hour experiment on a phone.
    groups = []
    size = max(1, (len(records) + 179) // 180)
    for i in range(0, len(records), size):
        chunk = records[i : i + size]
        ms = [float(r["response_ms"]) for r in chunk if r["response_ms"]]
        groups.append(
            [
                float(chunk[0]["elapsed_s"]),
                float(chunk[-1]["elapsed_s"]),
                round(mean(ms), 1) if ms else 0,
                round(max(ms), 1) if ms else 0,
            ]
        )
    return groups


def build(results):
    folder = results / "video"
    data, photo = [], ""
    for audit in sorted(folder.glob("*/audit.json")):
        run = audit.parent
        item = load(audit)
        with (run / "frames.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        item["series"] = rollup(rows)
        item["id"] = run.name
        item["label"] = {
            "initial": "早期投票策略",
            "lesson": "60 秒延时演示",
            "mp4_default": "竞赛视频 · 2 Hz",
            "mp4_4hz": "竞赛视频 · 4 Hz",
            "mp4_8hz": "竞赛视频 · 8 Hz",
            "initial_smoke": "五图回放",
            "mp4_smoke": "竞赛 MP4",
            "cpu_local": "CPU 离线检测",
            "soak_2h": "两小时稳定性测试",
        }.get(run.name, "浏览器操作" if run.name.startswith("dashboard_") else run.name)
        data.append(item)
        if (run / "dashboard.png").exists() and item.get("source_type") == "sample_sequence":
            photo = base64.b64encode((run / "dashboard.png").read_bytes()).decode("ascii")
    if not data:
        raise RuntimeError("请先运行 tests/audit_run.py 审计实验。")
    data.sort(key=lambda x: (x["id"] != "lesson", not x.get("soak"), x["id"]))
    fault = folder / "failure-check.json"
    errors = load(fault)["cases"] if fault.is_file() else []
    template = (ROOT / "web/review.html").read_text(encoding="utf-8")
    page = template.replace(
        "@@RUNS@@", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    )
    page = page.replace("@@DATE@@", datetime.now().strftime("%Y-%m-%d %H:%M"))
    page = page.replace(
        "@@PHOTO@@",
        f'<img src="data:image/png;base64,{photo}" alt="样图回放中的本机面板">' if photo else "",
    )
    page = page.replace(
        "@@FAULTS@@",
        "".join(
            f'<tr><td>{escape(r["case"])}</td><td>'
            f'{"有效" if r["detection_valid"] else "无效"}</td><td>'
            f'{ {None:"未发送",0:"无确认",1:"已确认"}[r.get("ack")] }</td>'
            f'<td>{escape(r["actual"])}</td><td>{"通过" if r["passed"] else "待查"}</td></tr>'
            for r in errors
        ),
    )
    if not errors:
        page = page.replace('<section id="faults">', '<section id="faults" hidden>')
    target = results / "实验总览.html"
    target.write_text(page, encoding="utf-8")
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=DEFAULT)
    build(parser.parse_args().results)
