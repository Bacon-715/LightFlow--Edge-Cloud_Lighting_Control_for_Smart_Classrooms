"""Per-run local records. CSV and SQLite contain one row per inference attempt or capture error."""

import csv
import json
import os
from pathlib import Path
import sqlite3
from statistics import mean
from datetime import datetime
import math

COLUMNS = {
    "frame_id": "INTEGER PRIMARY KEY",
    "timestamp": "TEXT NOT NULL",
    "cycle": "INTEGER",
    "source_frame": "INTEGER",
    "elapsed_s": "REAL",
    "front_count": "INTEGER",
    "middle_count": "INTEGER",
    "back_count": "INTEGER",
    "confidence": "REAL",
    "inference_ms": "REAL",
    "communication_ms": "REAL",
    "response_ms": "REAL",
    "lamp_states": "TEXT",
    "control_mode": "TEXT",
    "detection_valid": "INTEGER NOT NULL",
    "ack": "INTEGER",
    "error_type": "TEXT",
    "error_detail": "TEXT",
    "device": "TEXT",
    "boxes": "TEXT",
    "decision": "TEXT",
    "tracking": "TEXT",
}


def clock():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def snapshot(path, obj):
    stage = path.with_suffix(".tmp")
    stage.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(stage, path)


class Journal:
    def __init__(self, directory, meta):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.meta = meta
        self.db = sqlite3.connect(self.directory / "frames.sqlite3")
        self.db.execute(
            "CREATE TABLE frames (" + ", ".join(f"{k} {v}" for k, v in COLUMNS.items()) + ")"
        )
        self.db.execute("CREATE TABLE run_info (key TEXT PRIMARY KEY,value TEXT)")
        self.db.execute(
            "INSERT INTO run_info VALUES ('config',?)", (json.dumps(meta, ensure_ascii=False),)
        )
        self.db.commit()
        self.file = (self.directory / "frames.csv").open("x", encoding="utf-8-sig", newline="")
        self.writer = csv.DictWriter(self.file, fieldnames=COLUMNS)
        self.writer.writeheader()
        self.rows = self.valid = self.errors = self.acks = 0
        self.last_progress = -10
        snapshot(self.directory / "config.json", meta)

    def add(self, item):
        item["frame_id"] = self.rows + 1
        values = [item.get(k) for k in COLUMNS]
        self.db.execute("INSERT INTO frames VALUES (" + ",".join(["?"] * len(values)) + ")", values)
        self.writer.writerow(item)
        self.rows += 1
        self.valid += item["detection_valid"]
        self.errors += int(bool(item.get("error_type")))
        self.acks += int(item.get("ack") == 1)
        if item["elapsed_s"] - self.last_progress >= 5:
            self.flush(item["elapsed_s"])

    def flush(self, elapsed):
        self.db.commit()
        self.file.flush()
        self.last_progress = elapsed
        snapshot(
            self.directory / "progress.json",
            dict(
                timestamp=clock(),
                elapsed_s=round(elapsed, 3),
                rows=self.rows,
                valid=self.valid,
                errors=self.errors,
                acks=self.acks,
            ),
        )

    def close(self, elapsed, reason, cycles):
        try:
            self.flush(elapsed)
            report = dict(
                finished=clock(),
                reason=reason,
                elapsed_s=round(elapsed, 3),
                loops_completed=cycles,
                rows=self.rows,
                valid=self.valid,
                effective_hz=round(self.valid / max(elapsed, 0.000001), 4),
                errors=self.errors,
                acks=self.acks,
                invalid_sent=self.db.execute(
                    "SELECT COUNT(*) FROM frames WHERE detection_valid=0 AND ack IS NOT NULL"
                ).fetchone()[0],
            )
            for key in ("inference_ms", "communication_ms", "response_ms"):
                values = [
                    v
                    for (v,) in self.db.execute(
                        f"SELECT {key} FROM frames WHERE {key} IS NOT NULL ORDER BY {key}"
                    )
                ]
                if values:
                    report[key] = dict(
                        mean=round(mean(values), 3),
                        p95=values[math.ceil(len(values) * 0.95) - 1],
                        max=values[-1],
                    )
            self.db.execute("INSERT INTO run_info VALUES ('summary',?)", (json.dumps(report),))
            self.db.commit()
            snapshot(self.directory / "summary.json", report)
            return report
        finally:
            self.file.close()
            self.db.close()
