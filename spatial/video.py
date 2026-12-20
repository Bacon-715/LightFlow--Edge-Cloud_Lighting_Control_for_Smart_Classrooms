"""Real detector -> calibrated image anchors -> zone counts -> independent outputs."""

from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import math

from .runtime import Run, dump
from .audit import check


def analyze(frame, detector, tracker, cam, at):
    height, width = frame.shape[:2]
    detected = detector.predict(frame)
    boxes = [(*b.xyxy, b.confidence) for b in detected.boxes]
    if len(boxes) != sum(detected.counts) or len(boxes) > 100:
        raise ValueError("候选框与人数不一致")
    if tracker:
        tracks, indices = tracker.step(
            at, boxes, height, locate=lambda b: cam.box_zone(b, width, height)
        )
        ids = {tr.index: tr.id for tr in tracks}
    else:
        indices = range(len(boxes))
        ids = {}
    keep = [boxes[i] for i in indices]
    anchors = [cam.anchor(b, width, height) for b in keep]
    return anchors, [ids.get(i) for i in indices], keep


def overlay(frame, cam, boxes):
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    scale = min(1, 960 / w)
    pic = cv2.resize(frame, (round(w * scale), round(h * scale)))
    h, w = pic.shape[:2]

    def xy(p):
        return (round(p[0] * (w - 1)), round(p[1] * (h - 1)))

    for poly, z, pt in zip(cam.room.cells, cam.room.zones, cam.room.points):
        corners = np.array([xy(cam.image(*p)) for p in poly], dtype=np.int32)
        cv2.polylines(pic, [corners], True, (118, 235, 235), 2, cv2.LINE_AA)
        pos = xy(cam.image(*pt))
        for color, thickness in [((32, 32, 25), 4), ((255, 255, 255), 1)]:
            cv2.putText(
                pic, f"Z{z}", pos, cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, thickness, cv2.LINE_AA
            )
    for b in boxes:
        color = (
            (90, 244, 158) if cam.box_zone(b, frame.shape[1], frame.shape[0]) else (130, 130, 132)
        )
        x, y, r, s = (int(x * scale) for x in b[:4])
        cv2.rectangle(pic, (x, y), (r, s), color, 1)
        cv2.circle(pic, xy(cam.anchor(b, frame.shape[1], frame.shape[0])), 4, color, -1)
    ok, buf = cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 83])
    return buf.tobytes() if ok else None


def run_video(args, room, cfg, path):
    import numpy as np
    from video_source import make_demo, Capture
    from vision import Detector
    from tracking import Tracker

    with ExitStack() as stack:
        source = args.camera if args.camera is not None else args.source
        if source in ("demo", "lesson"):
            temp = Path(stack.enter_context(TemporaryDirectory()))
            source = make_demo(temp / "demo.avi", 78 if args.source == "lesson" else 0)
        if isinstance(source, str):
            source = Path(source).resolve()
            if not source.is_file():
                raise FileNotFoundError(source)
        cap = stack.enter_context(Capture(source, loop=args.loop, retries=5))
        det = Detector(device=args.device, conf=0.10 if args.tracker != "none" else 0.20)
        det.predict(np.zeros((640, 640, 3), np.uint8))
        hz = args.rate if cap.camera else min(args.rate, cap.fps)
        tracker = (
            Tracker(args.tracker, hz, max_gap=cfg.max_gap, weak_limit=args.weak_limit)
            if args.tracker != "none"
            else None
        )
        device = (
            dict(host=args.host, tcp_port=args.tcp_port, http_port=args.http_port)
            if args.target == "board"
            else None
        )
        meta = dict(
            source=(
                "camera"
                if cap.camera
                else args.source if args.source in ("demo", "lesson") else source.name
            ),
            fps=cap.fps if not cap.camera else None,
            rate=hz,
            device=det.device,
            tracker=args.tracker,
            target=args.target,
            fast=args.fast,
            weak_limit=args.weak_limit,
            clock="monotonic" if cap.camera or device else "source",
        )
        run = stack.enter_context(
            Run(room, cfg, directory=path, margin=args.margin, meta=meta, device=device)
        )
        page = None
        if args.open or args.dashboard:
            from .studio import Studio

            page = stack.enter_context(Studio(args, path, run=run))
            page.launch()
        print(
            f"LF4 {room.n} 区 / {room.channels} 路  {det.device}  {args.tracker}  {cfg.policy}",
            flush=True,
        )
        start = time.monotonic()
        selected = 0
        next_time = 0.0
        failures = 0
        last_shape = None
        reset = False
        while True:
            elapsed = time.monotonic() - start
            if (
                args.duration
                and elapsed >= args.duration
                or args.limit
                and run.count >= args.limit
                or page
                and page.stop.is_set()
                or (path / "STOP").exists()
            ):
                break
            if not cap.camera and not args.fast:
                wait = selected / cap.fps - elapsed
                if wait > 0:
                    time.sleep(min(0.05, wait))
                    continue
            old_cycle = cap.cycle
            frame, error = cap.read()
            if old_cycle != cap.cycle:
                reset = True
            if frame is None and not error:
                break
            t = time.monotonic() - start if cap.camera else selected / cap.fps
            if not error:
                selected += 1
                if t + 1e-7 < next_time:
                    continue
                next_time = t + 1 / hz if cap.camera else (math.floor(t * hz + 1e-6) + 1) / hz
            at = time.monotonic() - start if cap.camera or device else t
            start_frame = time.perf_counter()
            positions, ids, boxes = [], [], []
            if not error:
                try:
                    if last_shape is not None and last_shape != frame.shape:
                        reset = True
                        run.invalidate()
                    if reset and tracker:
                        tracker.restart()
                    last_shape = frame.shape
                    positions, ids, boxes = analyze(frame, det, tracker, run.sensor.cam, at)
                except Exception as exc:
                    error = f"检测异常 {exc}"
            event = run.tick(
                at,
                positions,
                image=True,
                ids=ids,
                started=start_frame,
                fault=error or "",
                sensor_reset=reset,
                source_frame=cap.index if not error else None,
                cycle=cap.cycle,
            )
            reset = not event["valid"]
            if page:
                page.publish(event, overlay(frame, run.sensor.cam, boxes) if not error else None)
            if not event["valid"]:
                if failures == 0:
                    print("保持输出", event["error"], flush=True)
                failures += 1
            else:
                failures = 0
            if error and (
                not cap.camera and frame is None or cap.failures > cap.retries or failures >= 6
            ):
                break
            if error:
                time.sleep(0.2)
        if not run.count:
            raise ValueError("未产生有效采样记录")
    report = check(path)
    dump(path / "audit.json", report)
    print(report)
    return report["clean"]
