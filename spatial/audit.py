"""Read-only replay of projected anchors, zone decisions, acknowledgements and CSV output."""

import argparse
import csv
import json
import math
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
import sqlite3

from control import Lighting, Settings, valid_mask, valid_counts
from communication.protocol import MAX_SEQ
from .layout import load_layout
from .projection import Sensor
from .runtime import csv_line, fields, dump


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def check(directory):
    root = Path(directory)

    def load(name):
        return json.loads((root / name).read_text(encoding="utf-8-sig"))

    room = load_layout(root / "layout.json")
    cfg = load("config.json")
    require(room.fingerprint == cfg["layout_hash"], "布局哈希不符")
    expected = room.describe()
    if "plan_version" not in cfg:
        expected.pop("topology")  # Original V1.4 archives predate connectivity reports.
    else:
        require(cfg["plan_version"] == 2, "无法识别分区计划版本")
    require(json.loads(json.dumps(expected)) == load("plan.json"), "分区计划不符")
    settings = Settings(**cfg["settings"])
    logic = Lighting(settings, room.mapping)
    sensor = Sensor(room, cfg["margin"])
    previous = None
    time = None
    last_mask = "0" * room.channels
    rows = invalid = acks = 0
    with (
        closing(
            sqlite3.connect((root / "events.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
        ) as db,
        (root / "frames.csv").open(encoding="utf-8-sig", newline="") as f,
    ):
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "数据库异常")
        config_rows = db.execute("SELECT data FROM config").fetchmany(2)
        require(len(config_rows) == 1 and json.loads(config_rows[0][0]) == cfg, "配置与数据库不符")
        reader = csv.reader(f)
        require(next(reader, []) == fields(room), "CSV 字段不符")
        for i, (record, line) in enumerate(
            zip_longest(db.execute("SELECT id,event FROM events ORDER BY id"), reader), 1
        ):
            require(record and line and record[0] == i, f"第 {i} 帧缺失")
            e = json.loads(record[1])
            require(
                ["" if x is None else str(x) for x in csv_line(i, e)] == line, f"第 {i} 帧 CSV 不符"
            )
            require(
                type(e["t"]) in (int, float)
                and math.isfinite(e["t"])
                and e["t"] >= 0
                and (time is None or time < e["t"]),
                f"第 {i} 帧时间异常",
            )
            require(
                all(type(e[k]) is bool for k in ("valid", "ack", "manual", "sensor_reset", "image"))
                and valid_mask(e["mask"], room.channels),
                f"第 {i} 帧状态或灯态格式错误",
            )
            if previous is None or e["t"] - time > settings.max_gap + 1e-9:
                require(e["sensor_reset"], f"第 {i} 帧缺少轨迹复位")
            time = e["t"]
            rows += 1
            if not e["valid"]:
                require(
                    not e["ack"]
                    and e["counts"] == [None] * room.n
                    and e["error"]
                    and e["states"] == ["invalid"] * room.n
                    and e["remaining"] == [None] * room.n
                    and type(e.get("readback")) is bool
                    and (e["readback"] or e["mask"] == last_mask),
                    f"第 {i} 帧故障记录异常",
                )
                invalid += 1
                last_mask = e["mask"]
                sensor.reset()
                logic.reset()
                previous = None
                continue
            require(
                e["ack"]
                and not e["error"]
                and type(e["reset"]) is bool
                and all(type(e[k]) is int for k in ("epoch", "seq", "stamp", "outside"))
                and 0 < e["seq"] <= MAX_SEQ
                and 0 < e["epoch"] <= MAX_SEQ
                and 0 <= e["stamp"] < 10**18
                and valid_counts(e["counts"], room.n)
                and valid_mask(e["before"], room.channels),
                f"第 {i} 帧回执不符",
            )
            if e["sensor_reset"]:
                sensor.reset()
            counts, points, ignored = sensor.assign(e["positions"], image=e["image"], ids=e["ids"])
            require(
                list(counts) == e["counts"]
                and points == e["points"]
                and ignored == e["outside"]
                and not (ignored and not points),
                f"第 {i} 帧归属不符",
            )
            if not e["reset"]:
                require(
                    previous
                    and e["epoch"] == previous["epoch"]
                    and e["seq"] == previous["seq"] + 1
                    and e["before"] == previous["mask"],
                    f"第 {i} 帧控制不连续",
                )
            if previous and previous["epoch"] == e["epoch"]:
                require(
                    previous["seq"] < e["seq"] and previous["stamp"] <= e["stamp"],
                    f"第 {i} 帧序号或时间戳回退",
                )
            replay = logic.step(
                time, counts, actual=e["before"], manual=e["manual"], reset=e["reset"]
            )
            require(
                replay.mask == e["mask"]
                and list(replay.states) == e["states"]
                and list(replay.reason) == e["reason"]
                and list(replay.remaining) == e["remaining"],
                f"第 {i} 帧灯态或计时复算不符",
            )
            previous = e
            last_mask = e["mask"]
            acks += 1
    require(
        rows > 0
        and acks > 0
        and load("summary.json") == dict(rows=rows, acks=acks, invalid=invalid),
        "汇总或帧数异常",
    )
    return dict(
        consistent=True,
        clean=not invalid,
        rows=rows,
        acks=acks,
        invalid=invalid,
        zones=room.n,
        channels=room.channels,
        layout_hash=room.fingerprint,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    directory = p.parse_args().directory
    result = check(directory)
    dump(directory / "audit.json", result)
    print(result)
    raise SystemExit(int(not result["clean"]))
