"""Duration-weighted LF4 metrics. Annotations describe demand per physical circuit."""

import argparse
import csv
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3

from control import valid_mask
from .audit import check
from .layout import load_layout


def ratio(a, b):
    return round(a / b, 6) if b else None


class Scores:
    """One trace, or several independent traces separated by boundary()."""

    def __init__(self, pins):
        self.lamps = [pins.count(k) for k in range(1, max(pins) + 1)]
        self.n = len(self.lamps)
        self.samples = 0
        self.elapsed = self.labeled = self.gaps = self.unknown = self.manual = self.fault = 0
        self.scored = self.detected = self.tp = self.fp = self.fn = 0
        self.delays = []
        self.entries = self.missed = self.incomplete = 0
        self.circuits = [
            dict(channel=k + 1, lamps=n, on_s=0, dark_s=0, idle_s=0, false_off=0)
            for k, n in enumerate(self.lamps)
        ]
        self.boundary()

    def boundary(self):
        if hasattr(self, "pending"):
            self.incomplete += sum(x is not None for x in self.pending)
        self.previous = self.output = None
        self.pending = [None] * self.n

    def add(self, dt, truth, prediction, mask, *, manual=False, gap=False):
        """Integrate [t, t+dt). None means unknown, never an all-zero observation."""
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("采样间隔应为正数")
        if any(x is not None and not valid_mask(x, self.n) for x in (truth, prediction, mask)):
            raise ValueError("标注或输出须按实际回路顺序填写 0/1")
        self.samples += 1
        self.elapsed += dt
        if gap:
            self.gaps += dt
            self.boundary()
            return
        if manual:
            self.manual += dt
        if prediction is None:
            self.fault += dt
        if mask is None:
            self.unknown += dt
        else:
            for c, bit in zip(self.circuits, mask):
                if bit == "1":
                    c["on_s"] += dt
        if truth is not None:
            self.labeled += dt
        if truth is None or manual:
            self.boundary()
            return
        if prediction is not None:
            self.detected += dt
            for y, pred in zip(truth, prediction):
                self.tp += dt * (y == pred == "1")
                self.fp += dt * (y == "0" and pred == "1")
                self.fn += dt * (y == "1" and pred == "0")
        if mask is None:
            self.boundary()
            return
        self.scored += dt
        for i, (y, bit, c) in enumerate(zip(truth, mask, self.circuits)):
            was = self.previous[i] if self.previous is not None else None
            if y == "1" and was == "0":
                self.entries += 1
                self.pending[i] = 0
            if self.pending[i] is not None:
                if y == "0":
                    self.missed += 1
                    self.pending[i] = None
                elif bit == "1":
                    self.delays.append(self.pending[i])
                    self.pending[i] = None
                else:
                    self.pending[i] += dt
            if y == "1" and bit == "0":
                c["dark_s"] += dt
                if was == "1" and self.output[i] == "1":
                    c["false_off"] += 1
            if y == "0" and bit == "1":
                c["idle_s"] += dt
        self.previous, self.output = truth, mask

    def report(self):
        delays = sorted(self.delays)
        p95 = delays[math.ceil(len(delays) * 0.95) - 1] if delays else None
        total = lambda k: sum(c[k] for c in self.circuits)
        f1 = ratio(2 * self.tp, 2 * self.tp + self.fp + self.fn)
        data = dict(
            intervals=self.samples,
            duration_s=self.elapsed,
            gap_s=self.gaps,
            labeled_s=self.labeled,
            evaluated_s=self.scored,
            perception_s=self.detected,
            unknown_output_s=self.unknown,
            manual_s=self.manual,
            fault_s=self.fault,
            channel_on_s=total("on_s"),
            lamp_s=sum(c["on_s"] * c["lamps"] for c in self.circuits),
            dark_channel_s=total("dark_s"),
            idle_channel_s=total("idle_s"),
            false_off=total("false_off"),
            entries=self.entries,
            responded=len(delays),
            missed=self.missed,
            incomplete=self.incomplete + sum(x is not None for x in self.pending),
            entry_mean_s=ratio(sum(delays), len(delays)),
            entry_p95_s=p95,
            demand_f1=f1,
            tp_s=self.tp,
            fp_s=self.fp,
            fn_s=self.fn,
        )
        return {k: round(v, 6) if type(v) is float else v for k, v in data.items()}


def read_events(root):
    uri = (root / "events.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        for i, row in db.execute("SELECT id, event FROM events ORDER BY id"):
            yield i, json.loads(row)


def identity(i, e):
    # Bind each annotation to the exact recording, without including any coordinates.
    payload = json.dumps(e, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return [
        str(i),
        str(e["t"]),
        str(e["cycle"]),
        str(e["source_frame"] if e["source_frame"] is not None else ""),
        hashlib.sha256(payload.encode()).hexdigest(),
    ]


HEADER = ["index", "t", "cycle", "source_frame", "record_key", "demand"]


def evaluate(root, *, template=None, labels=None):
    root = Path(root)
    audit = check(root)
    room = load_layout(root / "layout.json")
    cfg = json.loads((root / "config.json").read_text(encoding="utf8"))
    if template:
        if labels:
            raise ValueError("不能同时导出和读取标注")
        with Path(template).open("x", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(HEADER)
            for i, e in read_events(root):
                writer.writerow([*identity(i, e), ""])
    truth = {}
    if labels:
        with Path(labels).open(newline="", encoding="utf-8-sig") as f:
            rows = csv.reader(f)
            if next(rows, None) != HEADER:
                raise ValueError("标注表列名与模板不符")
            for i, e in read_events(root):
                row = next(rows, [])
                if len(row) != len(HEADER) or row[:-1] != identity(i, e):
                    raise ValueError(f"第 {i} 帧标注错位或来源不符")
                if row[-1]:
                    if not valid_mask(row[-1], room.channels):
                        raise ValueError(
                            f"第 {i} 帧需按回路顺序填写 {room.channels} 位 0/1，未知留空"
                        )
                    truth[i] = row[-1]
            if next(rows, None) is not None:
                raise ValueError("标注表存在多余行")
    scores = Scores(room.pins)
    prev = None
    for i, e in read_events(root):
        if prev is not None:
            dt = e["t"] - prev["t"]
            pred = (
                "".join("1" if prev["counts"][z - 1] else "0" for z in room.mapping)
                if prev["valid"]
                else None
            )
            scores.add(
                dt,
                truth.get(i - 1),
                pred,
                prev["mask"] if prev.get("readback", True) else None,
                manual=prev["manual"],
                gap=dt > cfg["settings"]["max_gap"] + 1e-9,
            )
        prev = e
    summary = scores.report()
    if not summary["evaluated_s"]:
        for k in (
            "dark_channel_s",
            "idle_channel_s",
            "false_off",
            "entries",
            "responded",
            "missed",
            "incomplete",
        ):
            summary[k] = None
    if not summary["perception_s"]:
        for k in ("tp_s", "fp_s", "fn_s"):
            summary[k] = None
    circuits = [
        (
            dict(
                c,
                on_s=round(c["on_s"], 6),
                dark_s=round(c["dark_s"], 6),
                idle_s=round(c["idle_s"], 6),
            )
            if summary["evaluated_s"]
            else dict(channel=c["channel"], lamps=c["lamps"], on_s=round(c["on_s"], 6))
        )
        for c in scores.circuits
    ]
    return dict(audit=audit, clock=cfg.get("clock"), summary=summary, per_circuit=circuits)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从 LF4 记录复算灯时，可选独立回路需求标注")
    parser.add_argument("run", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--template", type=Path, help="生成空白标注表，不覆盖已有文件")
    group.add_argument("--labels", type=Path, help="填写过 demand 列的完整标注表")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = evaluate(args.run, template=args.template, labels=args.labels)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
