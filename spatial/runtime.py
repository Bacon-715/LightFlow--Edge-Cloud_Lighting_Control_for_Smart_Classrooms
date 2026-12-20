"""Shared room actuator, experiment recording and fault handling."""

from dataclasses import asdict
import csv
from http.client import HTTPException
import json
from pathlib import Path
import sqlite3

from control import Settings
from .projection import Sensor
from .transport import Link, SpatialBoard


def settings(room, policy="delay", delay=60.0, zone_delays=None, window=5, max_gap=1.5):
    return Settings(
        policy,
        tuple(zone_delays if zone_delays is not None else [delay] * room.n),
        window,
        max_gap,
        room.n,
    )


def dump(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8"
    )


def fields(room):
    return (
        ["index", "t", "valid", "ack", "manual", "outside", "error"]
        + [f"zone_{j+1}" for j in range(room.n)]
        + [f"channel_{j+1}" for j in range(room.channels)]
    )


def csv_line(i, event):
    return [
        i,
        event["t"],
        int(event["valid"]),
        int(event["ack"]),
        int(event["manual"]),
        event["outside"],
        event["error"],
        *event["counts"],
        *event["mask"],
    ]


class Journal:
    def __init__(self, directory, room, cfg, margin, meta):
        self.path = Path(directory)
        self.path.mkdir(parents=True, exist_ok=False)
        dump(self.path / "layout.json", room.config)
        dump(self.path / "plan.json", room.describe())
        self.config = dict(
            settings=asdict(cfg), margin=margin, layout_hash=room.fingerprint, **meta
        )
        dump(self.path / "config.json", self.config)
        self.file = (self.path / "frames.csv").open("x", encoding="utf-8-sig", newline="")
        self.csv = csv.writer(self.file)
        self.csv.writerow(fields(room))
        self.db = sqlite3.connect(self.path / "events.sqlite3", check_same_thread=False)
        self.db.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, event TEXT NOT NULL)")
        self.db.execute("CREATE TABLE config (data TEXT NOT NULL)")
        self.db.execute("INSERT INTO config VALUES(?)", (json.dumps(self.config, sort_keys=True),))
        self.rows = self.acks = self.invalid = 0

    def append(self, e):
        self.rows += 1
        self.acks += int(e["ack"])
        self.invalid += int(not e["valid"])
        self.db.execute(
            "INSERT INTO events VALUES(?,?)",
            (self.rows, json.dumps(e, separators=(",", ":"), allow_nan=False)),
        )
        self.csv.writerow(csv_line(self.rows, e))
        if self.rows % 20 == 0:
            self.file.flush()
            self.db.commit()

    def close(self):
        self.file.close()
        self.db.commit()
        self.db.close()
        dump(self.path / "summary.json", dict(rows=self.rows, acks=self.acks, invalid=self.invalid))


class Run:
    """A run has a fixed, immutable mapping. Replanning creates a new run."""

    def __init__(
        self, room, cfg, *, margin=0.15, directory=None, meta=None, board=None, device=None
    ):
        self.room = room
        self.cfg = cfg
        self.sensor = Sensor(room, margin)
        self.own = board is None and device is None
        self.board = SpatialBoard(room).start() if self.own else board
        self.journal = None
        self.t = None
        self.count = 0
        self.last = None
        self.reset = True
        try:
            self.link = Link(room, cfg, board=self.board, **(device or {}))
            if directory:
                self.journal = Journal(directory, room, cfg, margin, meta or {})
        except Exception:
            if self.own:
                self.board.close()
            raise

    def close(self):
        if self.own:
            self.board.close()
        if self.journal:
            self.journal.close()
            self.journal = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def invalidate(self):
        self.reset = True
        self.sensor.reset()
        self.link.invalidate()

    def tick(
        self,
        at,
        positions=(),
        *,
        image=False,
        ids=None,
        started=None,
        fault="",
        sensor_reset=False,
        source_frame=None,
        cycle=0,
    ):
        import math

        if not math.isfinite(at) or at < 0 or self.t is not None and at <= self.t:
            raise ValueError("采样时间必须非负且递增")
        if self.t is not None and at - self.t > self.cfg.max_gap + 1e-9:
            sensor_reset = True
        self.t = at
        if sensor_reset:
            self.sensor.reset()
        old = self.last
        event = dict(
            t=at,
            positions=list(positions),
            ids=ids,
            image=image,
            points=[],
            outside=0,
            valid=False,
            error=fault,
            sensor_reset=sensor_reset or self.reset,
            source_frame=source_frame,
            cycle=cycle,
            counts=[None] * self.room.n,
            mask=old["mask"] if old else "0" * self.room.channels,
            states=["invalid"] * self.room.n,
            remaining=[None] * self.room.n,
            ack=False,
            manual=old["manual"] if old else False,
        )
        if not fault:
            try:
                counts, points, skipped = self.sensor.assign(positions, image=image, ids=ids)
                event.update(points=points, outside=skipped)
                if skipped and not points:
                    raise ValueError("人员全部位于标定范围外，暂时保持输出")
                result = self.link.apply(counts, at, started)
                event.update(**result, valid=True, counts=counts)
                self.reset = False
            except (OSError, HTTPException, ValueError, AttributeError, KeyError, TypeError) as exc:
                event["error"] = str(exc)
        if not event["valid"]:
            self.invalidate()
            # A lost ACK may follow an applied command. Never assume failure means all off.
            try:
                state = self.link.status()
                event.update(
                    mask=self.link.preflight(state), manual=state["manualMode"], readback=True
                )
            except (OSError, HTTPException, ValueError, AttributeError, KeyError, TypeError):
                event["readback"] = False
        self.last = event
        self.count += 1
        if self.journal:
            self.journal.append(event)
        return event
