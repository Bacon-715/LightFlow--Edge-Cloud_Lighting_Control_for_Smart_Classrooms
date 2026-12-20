"""Audit a completed V1.2 or V1.3 experiment from its CSV, SQLite and JSON records."""

import argparse
import csv
from contextlib import closing
from datetime import datetime
from itertools import zip_longest
import json
import math
from pathlib import Path
import sqlite3
from statistics import mean
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from control import Lighting, Settings


GAP_LIMIT = 2.0  # Project reference only. Four sample periods at 2 Hz.
TIMES = ("inference_ms", "communication_ms", "response_ms")
COUNTS = ("front_count", "middle_count", "back_count")
CONTROL = ("ack", "control_mode", "communication_ms", "lamp_states")
FIELDS = (
    "frame_id",
    "timestamp",
    "cycle",
    "source_frame",
    "elapsed_s",
    *COUNTS,
    "confidence",
    *TIMES,
    "lamp_states",
    "control_mode",
    "detection_valid",
    "ack",
    "error_type",
    "error_detail",
    "device",
    "boxes",
)


def duration(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"耗时无效 {value!r}")
    return value


def stats(samples):
    samples.sort()
    return {
        "mean": round(mean(samples), 3),
        "p95": samples[math.ceil(len(samples) * 0.95) - 1],
        "max": samples[-1],
    }


def inspect(db, file, config, summary, report):
    """Read in lockstep. Retain timings only, never the full experiment in memory."""
    issues = report["issues"]
    target = config["target"]
    elapsed = duration(summary["elapsed_s"])
    started = datetime.fromisoformat(config["started"])
    finished = datetime.fromisoformat(summary["finished"])
    report.update(
        target=target,
        elapsed_s=elapsed,
        reason=summary["reason"],
        wall_elapsed_s=(finished - started).total_seconds(),
        source_type=config.get("source_type"),
        fast=config.get("fast"),
    )
    if target not in ("simulator", "board", "offline") or elapsed <= 0:
        raise ValueError("实验目标或运行时长无效")
    if summary["reason"] not in ("duration", "limit", "eof", "stopped"):
        issues.append(f"实验异常结束 {summary['reason']}")
    report["integrity_check"] = [row[0] for row in db.execute("PRAGMA integrity_check")]
    if report["integrity_check"] != ["ok"]:
        issues.append("SQLite 完整性检查失败")
    info = dict(db.execute("SELECT key,value FROM run_info"))
    for key, value in (("config", config), ("summary", summary)):
        if json.loads(info[key]) != value:
            issues.append(f"SQLite 与 {key}.json 不一致")

    reader = csv.reader(file, strict=True)
    records = db.execute("SELECT * FROM frames ORDER BY frame_id")
    fields_schema = tuple(next(reader, []))
    if (
        fields_schema not in (FIELDS, FIELDS + ("decision",), FIELDS + ("decision", "tracking"))
        or tuple(c[0] for c in records.description) != fields_schema
    ):
        raise ValueError("CSV 或 SQLite 的字段名称、数量或次序不符")
    association = None
    if config.get("tracker", "none") != "none":
        from tracking import Tracker

        association = Tracker(
            config["tracker"],
            config["tracker_rate"],
            config["conf"],
            config["track_low"],
            config["max_gap"],
            config.get("weak_limit"),
        )
        report.update(tracker=config["tracker"], track_frames=0, weak_promotions=0)
    v3 = config.get("protocol") == 3
    if v3:
        logic = Lighting(Settings.from_args(SimpleNamespace(**config)))
        last = None
        report["held_zone_samples"] = 0
        report["policy"] = config["policy"]
    times = {k: [] for k in TIMES}
    rows = valid = acks = errors = invalid_sent = auto = manual = 0
    previous = previous_clock = None
    max_gap = max_clock_gap = first = 0.0
    for i, (fields, record) in enumerate(zip_longest(reader, records), 1):
        if fields is None or record is None or len(fields) != len(fields_schema):
            raise ValueError(f"第 {i} 行缺失或字段数量不符")
        for name, value, raw in zip(fields_schema, record, fields):
            if ("" if value is None else str(value)) != raw:
                raise ValueError(f"第 {i} 行 CSV 与数据库的 {name} 字段不一致")
        row = dict(zip(fields_schema, record))
        if row["frame_id"] != i:
            raise ValueError(f"第 {i} 行 frame_id 不连续")
        rows = i
        t = duration(row["elapsed_s"])
        clock = datetime.fromisoformat(row["timestamp"])
        if previous is None:
            first = t
            report["first_sample"] = row["timestamp"]
        else:
            if t < previous:
                raise ValueError(f"第 {i} 行累计时间发生倒退")
            max_gap = max(max_gap, t - previous)
            max_clock_gap = max(max_clock_gap, (clock - previous_clock).total_seconds())
        previous, previous_clock = t, clock
        if row["detection_valid"] not in (0, 1):
            raise ValueError(f"第 {i} 行有效标志异常")
        errors += int(bool(row["error_type"]))
        if not row["detection_valid"]:
            if any(row[k] is not None for k in CONTROL) or row.get("decision") is not None:
                invalid_sent += 1
            if row.get("tracking") is not None:
                raise ValueError("无效帧带有跟踪结果")
            if association:
                association.restart()
            if v3:
                logic.reset()
                last = None
            if any(row[k] is not None for k in COUNTS) or not row["error_type"]:
                raise ValueError(f"第 {i} 行无效帧携带人数或未记录错误")
            continue

        valid += 1
        counts = tuple(row[k] for k in COUNTS)
        if any(type(n) is not int or n < 0 for n in counts) or sum(counts) > 100:
            raise ValueError(f"第 {i} 行人数无效")
        boxes = json.loads(row["boxes"])
        if not isinstance(boxes, list) or len(boxes) != sum(counts):
            raise ValueError(f"第 {i} 行框数与人数不一致")
        zones = [b[5] for b in boxes]
        if tuple(zones.count(z) for z in range(3)) != counts:
            raise ValueError(f"第 {i} 行检测框分区与人数不一致")
        if association:
            info = json.loads(row["tracking"])
            if info["method"] != config["tracker"] or type(info["reset"]) is not bool:
                raise ValueError(f"第 {i} 行跟踪方法不符")
            if i == 1 and not info["reset"]:
                raise ValueError("首帧未重置跟踪器")
            if info["reset"]:
                association.restart()
            if config["control_clock"] == "source" and config.get("source_frames"):
                expected = (
                    row["cycle"] * config["source_frames"] + row["source_frame"] - 1
                ) / config["source_fps"]
                if abs(info["at"] - expected) > 1e-5:
                    raise ValueError(f"第 {i} 行跟踪时间不符")
            duration(info["ms"])
            candidates = info["candidates"]
            tracks, keep = association.step(info["at"], candidates, info["height"])
            from vision import zone_index

            expected = [
                [
                    *(round(a, 2) for a in b[:4]),
                    round(b[4], 5),
                    zone_index((b[1] + b[3]) / 2, info["height"]),
                ]
                for j in keep
                for b in [candidates[j]]
            ]
            actual_tracks = [[t.id, t.index, *t.rect] for t in tracks]
            if (
                info["keep"] != keep
                or expected != boxes
                or len(info["tracks"]) != len(tracks)
                or any(
                    len(b) != 6
                    or a[:2] != b[:2]
                    or any(
                        not math.isclose(x, y, abs_tol=1e-4, rel_tol=1e-6)
                        for x, y in zip(a[2:], b[2:])
                    )
                    for a, b in zip(actual_tracks, info["tracks"])
                )
            ):
                raise ValueError(f"第 {i} 行跟踪关联或控灯框复算不一致")
            report["track_frames"] += len(tracks)
            report["weak_promotions"] += sum(candidates[j][4] < association.high for j in keep)
        elif row.get("tracking") is not None:
            raise ValueError(f"第 {i} 行意外的跟踪记录")
        for key in TIMES:
            if key == "communication_ms" and target == "offline":
                continue
            times[key].append(duration(row[key]))
        if target == "offline":
            if row["control_mode"] != "offline" or any(
                row[k] is not None for k in ("ack", "lamp_states", "communication_ms")
            ):
                raise ValueError(f"第 {i} 行离线模式存在控制操作")
            continue
        acks += int(row["ack"] == 1)
        lamps = row["lamp_states"]
        if v3:
            if not row.get("decision"):
                raise ValueError(f"第 {i} 行缺少决策记录")
            rec = json.loads(row["decision"])
            if association and rec["time"] != info["at"]:
                raise ValueError(f"第 {i} 行跟踪与控制时钟不一致")
            if not isinstance(rec, dict) or any(
                type(rec[k]) is not int or rec[k] < minimum
                for k, minimum in (("epoch", 1), ("seq", 1), ("stamp", 0))
            ):
                raise ValueError(f"第 {i} 行会话、序号或时间戳格式不符")
            if (
                rec["epoch"] > 2147483647
                or rec["seq"] > 2147483647
                or type(rec["manual"]) is not bool
            ):
                raise ValueError(f"第 {i} 行会话、序号或手动模式异常")
            if rec["manual"] != (row["control_mode"] == "manual") or not isinstance(
                rec["reset"], bool
            ):
                raise ValueError(f"第 {i} 行模式不一致")
            if not rec["reset"] and (
                last is None
                or last["epoch"] != rec["epoch"]
                or last["seq"] + 1 != rec["seq"]
                or last["mask"] != rec["before"]
            ):
                raise ValueError(f"第 {i} 行接续状态异常")
            if (
                last
                and last["epoch"] == rec["epoch"]
                and (last["seq"] >= rec["seq"] or last["stamp"] > rec["stamp"])
            ):
                raise ValueError(f"第 {i} 行序号或时间戳异常")
            frames = config.get("source_frames") or 0
            if (
                config["control_clock"] == "source"
                and (frames or row["cycle"] == 0)
                and abs(
                    rec["time"]
                    - (row["cycle"] * frames + row["source_frame"] - 1) / config["source_fps"]
                )
                > 1e-5
            ):
                raise ValueError(f"第 {i} 行源时间不符")
            replay = logic.step(
                rec["time"], counts, actual=rec["before"], manual=rec["manual"], reset=rec["reset"]
            )
            if (
                replay.mask != lamps
                or rec["mask"] != lamps
                or list(replay.states) != rec["states"]
                or list(replay.remaining) != rec["remaining"]
                or list(replay.reason) != rec["reason"]
            ):
                raise ValueError(f"第 {i} 行策略复算的灯态、状态或计时不一致")
            report["held_zone_samples"] += replay.states.count("pending")
            last = rec
        if row["control_mode"] == "auto":
            auto += 1
            if not v3 and lamps != "".join("11" if count else "00" for count in counts):
                raise ValueError(f"第 {i} 行自动模式灯态与分区人数不一致")
        elif (
            row["control_mode"] == "manual"
            and isinstance(lamps, str)
            and len(lamps) == 6
            and set(lamps) <= {"0", "1"}
        ):
            manual += 1
        else:
            raise ValueError(f"第 {i} 行缺少有效的控制模式或六路灯态")

    if not rows or not valid:
        raise ValueError("没有可验收的有效检测记录")
    if previous > elapsed + 0.001:
        issues.append("末帧累计时间超过总时长")
    observed = dict(rows=rows, valid=valid, errors=errors, acks=acks, invalid_sent=invalid_sent)
    report.update(
        **observed,
        auto_rows=auto,
        manual_rows=manual,
        last_sample=previous_clock.isoformat(timespec="milliseconds"),
        effective_hz=round(valid / elapsed, 6),
        max_gap_s=round(max_gap, 4),
        max_clock_gap_s=round(max_clock_gap, 3),
        leading_gap_s=first,
        trailing_gap_s=round(max(0.0, elapsed - previous), 4),
    )
    for key, value in observed.items():
        if summary.get(key) != value:
            issues.append(f"汇总的 {key} 与逐帧记录不一致")
    # Journal rounds elapsed_s to milliseconds but computes Hz before rounding.
    reported_hz = duration(summary["effective_hz"])
    if abs(reported_hz * elapsed - valid) > reported_hz * 0.0005 + elapsed * 0.00005 + 0.000001:
        issues.append("汇总有效频率与记录不符")
    for key, values in times.items():
        if values:
            report[key] = stats(values)
            if report[key] != summary.get(key):
                issues.append(f"汇总的 {key} 与逐帧耗时不一致")
    if invalid_sent:
        issues.append(f"{invalid_sent} 条无效检测带有发送或控制记录")
    if target != "offline" and acks != valid:
        issues.append(f"收到 {acks}/{valid} 份有效控制回执")
    if errors or rows != valid:
        issues.append(f"发现 {errors} 条错误和 {rows-valid} 条无效帧")
    if report["soak"]:
        if (
            datetime.fromisoformat(report["first_sample"]) < started
            or previous_clock > finished
            or report["wall_elapsed_s"] + GAP_LIMIT < elapsed
        ):
            issues.append("帧时间戳与实验起止时间或累计时长不一致")
        check_soak(report, mean(times["inference_ms"]))


def check_soak(report, mean_inference_ms):
    """Check unrounded rates and inference averages at acceptance boundaries."""
    issues = report["issues"]
    if report["target"] != "simulator":
        issues.append("模拟器长测需要 simulator 目标")
    if min(report["elapsed_s"], report["wall_elapsed_s"]) < 7200:
        issues.append("实际运行不足 7200 秒")
    if report["valid"] / report["elapsed_s"] < 2:
        issues.append("平均有效频率低于 2 Hz")
    if mean_inference_ms > 200:
        issues.append("平均推理超过 200 ms")
    if report["response_ms"]["max"] > 1000:
        issues.append("最大响应超过 1000 ms")
    if (
        max(report[k] for k in ("max_gap_s", "max_clock_gap_s", "leading_gap_s", "trailing_gap_s"))
        > GAP_LIMIT
    ):
        issues.append("采样或首尾空档超过 2 秒，无法确认连续运行")


def audit(directory, soak=False):
    report = {"soak": soak, "issues": [], "passed": False}
    if soak:
        report["criteria"] = {
            "min_elapsed_s": 7200,
            "min_effective_hz": 2,
            "max_mean_inference_ms": 200,
            "max_response_ms": 1000,
            "max_allowed_gap_s": GAP_LIMIT,
            "note": "间隔阈值为项目内部参考值，允许 2 秒以内抖动，含 2 秒。",
        }
    try:
        config = json.loads((directory / "config.json").read_text(encoding="utf-8-sig"))
        summary = json.loads((directory / "summary.json").read_text(encoding="utf-8-sig"))
        uri = (directory / "frames.sqlite3").resolve().as_uri() + "?mode=ro"
        with (
            closing(sqlite3.connect(uri, uri=True)) as db,
            (directory / "frames.csv").open(encoding="utf-8-sig", newline="") as file,
        ):
            inspect(db, file, config, summary, report)
    except (
        AttributeError,
        ImportError,
        RuntimeError,
        OSError,
        sqlite3.Error,
        csv.Error,
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        OverflowError,
    ) as error:
        report["issues"].append(f"{type(error).__name__} {error}")
    report["passed"] = not report["issues"]
    return report


def main():
    parser = argparse.ArgumentParser(
        description="离线审计已完成的 V1.2 / V1.3 实验，结果保存到该实验的 audit.json。"
    )
    parser.add_argument("directory", type=Path)
    parser.add_argument("--soak", action="store_true", help="应用两小时模拟器连续运行标准")
    args = parser.parse_args()
    report = audit(args.directory, args.soak)
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    print(encoded)
    try:
        (args.directory / "audit.json").write_text(encoded + "\n", encoding="utf-8")
    except OSError as error:
        print(f"无法写入审计结果 {error}", file=sys.stderr)
        return 1
    return int(not report["passed"])


if __name__ == "__main__":
    sys.exit(main())
