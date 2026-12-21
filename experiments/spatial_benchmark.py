"""Paired, hardware-free comparison. Ground truth is scripted independently of the planner."""

import argparse
import csv
import json
from pathlib import Path

from control import Lighting, Settings
from spatial.layout import RESULTS, load_layout, plan
from spatial.metrics import Scores
from spatial.projection import Sensor
from spatial.runtime import dump

DURATION = 240
RATE = 2
SCENES = {
    "empty": ("空教室", "第 20 秒出现持续 1 秒的误检。"),
    "study": ("单人自习", "左前有人 60 秒，首次检测晚 1 秒，中间漏检 3 秒。"),
    "walk": ("跨区走动", "同一人沿前排从左到右，跨区前定位有 3 次轻微越界。"),
    "group": ("分散就座", "三人分别入座左前、右中、左后，离场时间不同。"),
    "failure": ("断流恢复", "右后先有人，离开后断流 8 秒，左中在断流期间入场。"),
    "occluded": ("长时遮挡", "右前入座后持续被遮挡 68 秒，随后恢复检测。"),
}
# Key, caption, grouping, policy, delay, hysteresis (metres).
METHODS = [
    ("always", "全室常亮", "all", "immediate", 60, 0),
    ("whole", "整室 · 60 秒", "all", "delay", 60, 0.15),
    ("rows", "前中后三区 · 60 秒", "rows", "delay", 60, 0.15),
    ("auto4", "自动四区 · 60 秒", "auto4", "delay", 60, 0.15),
    ("instant", "六区 · 即时", "six", "immediate", 60, 0.15),
    ("nearest", "六区 · 60 秒无滞回", "six", "delay", 60, 0),
    ("delay", "六区 · 60 秒", "six", "delay", 60, 0.15),
    ("v2", "六区 · 自适应 V2", "six", "adaptive-v2", 60, 0.15),
]
SEATS = [(2, 1.5), (6, 1.5), (2, 4.5), (6, 4.5), (2, 7.5), (6, 7.5)]


def observation(scene, t):
    occupied = set()
    measured = []
    bad = False

    def seat(pin, tid, visible=True, point=None):
        occupied.add(pin)
        if visible:
            x, y = point or SEATS[pin - 1]
            measured.append([x, y, tid])

    if scene == "empty" and 20 <= t < 21:
        measured.append([6, 4.5, 90])
    elif scene == "study" and 10 <= t < 70:
        seat(1, 1, t >= 11 and not 30 <= t < 33)
    elif scene == "walk" and 10 <= t < 68:
        if t < 28:
            x = 4.03 if t in (24, 25, 26) else min(3.95, 2 + (t - 10) * 0.15)
            seat(1, 1, point=(x, 1.5))
        else:
            seat(2, 1, point=(min(6, 4.22 + (t - 28) * 0.15), 1.5))
    elif scene == "group":
        if 5 <= t < 50:
            seat(1, 1)
        if 15 <= t < 95:
            seat(4, 2, not 55 <= t < 57)
        if 25 <= t < 100:
            seat(5, 3)
    elif scene == "failure":
        bad = 30 <= t < 38
        if 5 <= t < 20:
            seat(6, 1)
        if 33 <= t < 65:
            seat(3, 2, not bad)
    elif scene == "occluded" and 5 <= t < 113:
        seat(2, 1, not 35 <= t < 103)
    return "".join(str(int(k in occupied)) for k in range(1, 7)), measured, bad


def simulate(method, samples, rooms):
    key, _, group, policy, delay, margin = method
    room = rooms[group]
    mapping = {"all": (1,) * 6, "rows": (1, 1, 2, 2, 3, 3)}.get(group, room.mapping)
    sensor = Sensor(room, margin)
    logic = Lighting(Settings(policy, (delay,) * max(mapping), zones=max(mapping)), mapping)
    for t, truth, measured, bad in samples:
        if key == "always":
            yield t, truth, None, "111111"
            continue
        if bad:
            sensor.reset()
            counts = pred = None
        else:
            counts, _, skipped = sensor.assign(
                [p[:2] for p in measured], ids=[p[2] for p in measured]
            )
            if skipped:
                raise ValueError("合成轨迹超出示例教室")
            if group == "rows":
                counts = [sum(counts[i : i + 2]) for i in range(0, 6, 2)]
            elif group == "all":
                counts = [sum(counts)]
            pred = "".join("1" if counts[i - 1] else "0" for i in mapping)
        decision = logic.step(t, counts)
        yield t, truth, pred, decision.mask


def write_csv(file, rows):
    with file.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def results(scores, key):
    data = scores.report()
    if key == "always":
        for name in ("demand_f1", "fault_s", "perception_s", "tp_s", "fp_s", "fn_s"):
            data[name] = None
    if not 0 <= data["lamp_s"] <= 6 * data["duration_s"] + 1e-6:
        raise AssertionError("灯时超出上限")
    if data["entries"] != data["responded"] + data["missed"] + data["incomplete"]:
        raise AssertionError("入场次数不守恒")
    return data


def generate(out):
    base = load_layout()
    if base.points != tuple(SEATS) or base.mapping != tuple(range(1, 7)):
        raise ValueError("对照实验需使用原始 2 列 × 3 行竞赛模板")
    merged = plan(dict(base.config, target_m2=18))
    if merged.n != 4 or merged.pins != base.pins or merged.points != base.points:
        raise ValueError("对照组需使用原有接线及灯位")
    rooms = dict(six=base, all=base, rows=base, auto4=merged)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    dump(out / "auto4-plan.json", merged.describe())
    sweep = [(f"d{sec}", str(sec), "six", "delay", sec, 0.15) for sec in (5, 15, 30, 90)]
    total = {m[0]: Scores(base.pins) for m in METHODS + sweep}
    rows, observations, series = [], [], []
    for scene in SCENES:
        samples = []
        for j in range(DURATION * RATE):
            t = j / RATE
            truth, measured, bad = observation(scene, t)
            samples.append((t, truth, measured, bad))
            observations.append(
                dict(scene=scene, t=t, demand=truth, positions=json.dumps(measured), fault=int(bad))
            )
            series.append(dict(scene=scene, t=t, demand=truth))
        expected = sum(y.count("1") / RATE for _, y, _, _ in samples)
        for method in METHODS + sweep:
            key = method[0]
            local = Scores(base.pins)
            total[key].boundary()
            for ix, (t, y, pred, mask) in enumerate(simulate(method, samples, rooms)):
                for recorder in (local, total[key]):
                    recorder.add(1 / RATE, y, pred, mask)
                if method in METHODS:
                    series[-len(samples) + ix][key] = mask
            s = results(local, key)
            if s["lamp_s"] + s["dark_channel_s"] - s["idle_channel_s"] != expected:
                raise AssertionError(f"{scene}/{key} 需求灯时不守恒")
            if method in METHODS:
                rows.append(dict(scene=scene, method=key, **s))
    summary = {m[0]: results(total[m[0]], m[0]) for m in METHODS}
    delays = [
        dict(delay_s=n, **results(total[key], key))
        for n, key in ((5, "d5"), (15, "d15"), (30, "d30"), (60, "delay"), (90, "d90"))
    ]
    write_csv(out / "observations.csv", observations)
    write_csv(out / "outputs.csv", series)
    write_csv(out / "scenes.csv", rows)
    write_csv(out / "overall.csv", [dict(method=k, **s) for k, s in summary.items()])
    write_csv(out / "delays.csv", delays)
    payload = dict(
        source="synthetic",
        duration_s=DURATION,
        rate=RATE,
        scenes=SCENES,
        methods=METHODS,
        mapping4=merged.mapping,
        summary=summary,
        delays=delays,
    )
    dump(out / "summary.json", payload)
    # Encode six switches per time step as one small integer for an offline timeline.
    payload["details"] = rows
    payload["series"] = {
        s: {
            k: [int(item[k], 2) for item in series if item["scene"] == s]
            for k in ["demand", *summary]
        }
        for s in SCENES
    }
    page = Path(__file__).with_name("spatial_benchmark.html").read_text(encoding="utf8")
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    (out / "照明策略对照.html").write_text(page.replace("@@DATA@@", data), encoding="utf8")
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="同轨迹照明对照，仅使用合成输入")
    parser.add_argument("--out", type=Path, default=RESULTS / "benchmark")
    result = generate(parser.parse_args().out)
    for key, row in result["summary"].items():
        print(key, row["lamp_s"], row["dark_channel_s"], row["idle_channel_s"])
