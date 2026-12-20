"""Single-stream application. A missing observation must never become a zero-count command."""

from contextlib import ExitStack
from pathlib import Path
import hashlib
import json
import math
import time
from collections import deque
import statistics

import numpy as np
import cv2

from communication import Controller
from communication.temporal import TemporalController
from control import Settings
from experiment import Journal, clock
from video_source import Capture, ROOT, make_demo, draw
from vision import Detector, MODEL_PATH
from tracking import TrackedDetector, Tracker


def process(frame, detector, controller, error=None, *, at=None):
    start = time.perf_counter()
    row = {"timestamp": clock(), "detection_valid": 0}
    tracked = isinstance(detector, TrackedDetector)
    if error or frame is None:
        if tracked:
            detector.reset()
        if isinstance(controller, TemporalController):
            controller.invalidate()
        row.update(error_type="capture", error_detail=error or "没有画面")
        return row, None
    try:
        result = (
            detector.predict_at(frame, at if at is not None else start)
            if tracked
            else detector.predict(frame)
        )
        counts = result.counts
        if (
            len(counts) != 3
            or any(type(n) is not int or n < 0 for n in counts)
            or sum(counts) > 100
            or len(result.boxes) != sum(counts)
        ):
            raise ValueError("人数或检测框数无效")
        boxes = [
            [*(round(x, 2) for x in b.xyxy), round(b.confidence, 5), b.zone] for b in result.boxes
        ]
        row.update(
            front_count=counts[0],
            middle_count=counts[1],
            back_count=counts[2],
            inference_ms=round(result.inference_ms, 3),
            device=result.device,
            confidence=(
                round(statistics.mean(b.confidence for b in result.boxes), 5) if boxes else None
            ),
            boxes=json.dumps(boxes, separators=(",", ":"), allow_nan=False),
            detection_valid=1,
        )
        if tracked:
            row["tracking"] = json.dumps(detector.record, separators=(",", ":"), allow_nan=False)
    except Exception as exc:
        if tracked:
            detector.reset()
        row = {"timestamp": row["timestamp"], "detection_valid": 0}
        if isinstance(controller, TemporalController):
            controller.invalidate()
        row.update(error_type="inference", error_detail=f"{type(exc).__name__}: {exc}")
        return row, None
    if isinstance(controller, TemporalController):
        row.update(controller.apply_at(counts, at if at is not None else start, start))
    elif controller:
        row.update(controller.apply(counts))
    else:
        row["control_mode"] = "offline"
    if tracked and row.get("error_type"):
        detector.reset()
    row["response_ms"] = round(1000 * (time.perf_counter() - start), 3)
    return row, result


def run(args, directory):
    settings = Settings.from_args(args)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    demo = args.source in ("demo", "lesson") and args.camera is None
    tail = 78 if settings.policy == "adaptive-v2" else 64
    source = (
        args.camera
        if args.camera is not None
        else (
            make_demo(
                directory / "samples.avi", tail_seconds=tail if args.source == "lesson" else 0
            )
            if demo
            else Path(args.source).resolve()
        )
    )
    if isinstance(source, Path) and not source.is_file():
        raise FileNotFoundError(source)
    candidate_conf = args.conf if args.tracker == "none" else args.track_low
    detector = Detector(device=args.device, conf=candidate_conf, iou=args.iou, imgsz=args.imgsz)
    ready = detector.predict(np.zeros((args.imgsz, args.imgsz, 3), dtype=np.uint8))
    print(
        f"模型设备 {detector.device}，加载 {detector.load_ms:.0f} ms，预热 {ready.inference_ms:.0f} ms",
        flush=True,
    )
    with ExitStack() as stack:
        sim = controller = dashboard = None
        if args.target == "simulator":
            from simulator import Simulator

            sim = stack.enter_context(Simulator(event_log=directory / "changes.jsonl"))
            controller = TemporalController(
                "127.0.0.1",
                sim.tcp_port,
                sim.http_port,
                timeout=args.timeout,
                simulator=sim,
                settings=settings,
            )
            print(f"本机模拟器 http://127.0.0.1:{sim.http_port}/  TCP {sim.tcp_port}", flush=True)
        elif args.target == "board":
            controller = Controller(args.host, args.tcp_port, args.http_port, timeout=args.timeout)
            state = controller.status()
            if args.fast and not state.get("simulated"):
                raise ValueError("实物回放禁止加速，请取消 --fast 或选择模拟器")
            if state.get("firmware") in ("1.3","1.4"):
                controller = TemporalController(
                    args.host,
                    args.tcp_port,
                    args.http_port,
                    timeout=args.timeout,
                    settings=settings,
                )
            elif state.get("firmware") != "1.1" or args.policy != "immediate":
                raise ValueError("当前设备不支持 V1.3 控制。旧版仅可显式使用 --policy immediate")
        cap = stack.enter_context(Capture(source, loop=args.loop, retries=args.camera_retries))
        track_rate = min(args.rate, cap.fps / args.stride) if not cap.camera else args.rate
        active = detector
        if args.tracker != "none":
            active = TrackedDetector(
                detector,
                Tracker(
                    args.tracker,
                    track_rate,
                    args.conf,
                    args.track_low,
                    settings.max_gap,
                    args.weak_limit,
                ),
            )
            print(
                f"跟踪 {args.tracker} · 候选阈值 {candidate_conf} · 直通阈值 {args.conf}",
                flush=True,
            )
        if isinstance(controller, TemporalController):
            controller.heartbeat()
            print(
                f"策略 {settings.policy}，三区延时 {settings.delays} 秒，投票窗口 {settings.window}",
                flush=True,
            )
            if 1 / args.rate > settings.max_gap or (
                not cap.camera and args.stride / cap.fps > settings.max_gap
            ):
                print(
                    "采样间隔长于连续确认上限，延时策略可能持续保留灯态。请调整检测率或 --max-gap。",
                    flush=True,
                )
        if args.dashboard:
            from web import Dashboard

            label = (
                (f"延时关灯演示 · {12+tail} 秒" if args.source == "lesson" else "五图样例 · 12 秒")
                if demo
                else f"摄像头 {source}" if cap.camera else source.name
            )
            dashboard = stack.enter_context(
                Dashboard(
                    args.web_port,
                    sim,
                    source=label,
                    name=args.name,
                    target=args.target,
                    settings=settings,
                )
            )
            print("实时监控 " + dashboard.url, flush=True)
            if args.open:
                import webbrowser

                webbrowser.open(dashboard.url)
        if args.preview:
            stack.callback(cv2.destroyAllWindows)
        meta = dict(
            vars(args),
            source=args.source if demo else str(source),
            started=clock(),
            weights_sha256=hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
            actual_device=detector.device,
            load_ms=round(detector.load_ms, 2),
            warmup_ms=round(ready.inference_ms, 2),
            candidate_conf=candidate_conf,
            tracker_rate=track_rate,
            source_frames=cap.length if not cap.camera else None,
            source_fps=cap.fps if not cap.camera else None,
            source_type="camera" if cap.camera else "sample_sequence" if demo else "video",
            simulator_http=sim.http_port if sim else None,
            protocol=3 if isinstance(controller, TemporalController) else 1 if controller else 0,
            control_clock="monotonic" if cap.camera or args.target == "board" else "source",
        )
        journal = Journal(directory, meta)
        reason = "exception"
        start = time.monotonic()
        try:
            reason = stream(args, cap, active, controller, journal, dashboard, start)
        except KeyboardInterrupt:
            reason = "interrupted"
        finally:
            elapsed = time.monotonic() - start
            summary = journal.close(elapsed, reason, cap.cycle)
            print(json.dumps(summary, ensure_ascii=False), flush=True)
        return summary


def stream(args, cap, detector, controller, journal, dashboard, start):
    start_perf = time.perf_counter()
    selected = 0
    next_infer = 0.0
    previous = deque(maxlen=30)
    paused = False
    pause_start = 0.0
    pause_total = 0.0
    failures = 0
    while True:
        now = time.monotonic()
        elapsed = now - start
        if args.duration and elapsed >= args.duration:
            return "duration"
        if (journal.directory / "STOP").is_file() or dashboard and dashboard.stop.is_set():
            return "stopped"
        if args.limit and journal.rows >= args.limit:
            return "limit"
        if args.preview:
            key = cv2.waitKey(1) & 255
            if key in (ord("q"), ord("Q"), 27):
                return "stopped"
            if key == 32:
                if dashboard:
                    dashboard.toggle()
                else:
                    paused = not paused
        hold = dashboard.paused.is_set() if dashboard else paused
        if hold:
            if not pause_start:
                pause_start = now
                if isinstance(detector, TrackedDetector):
                    detector.reset()
                if isinstance(controller, TemporalController):
                    controller.invalidate()
            if cap.camera:
                cap.close()
            time.sleep(0.05)
            continue
        if pause_start:
            pause_total += now - pause_start
            pause_start = 0.0
        if not cap.camera and not args.fast:
            wait = selected / cap.fps - (elapsed - pause_total)
            if wait > 0:
                time.sleep(min(wait, 0.05))
                continue
        previous_cycle = cap.cycle
        frame, error = cap.read()
        if cap.cycle != previous_cycle and isinstance(detector, TrackedDetector):
            detector.reset()
        if frame is None and not error:
            return "eof"
        sample_t = time.monotonic() - start if cap.camera else selected / cap.fps
        if not error:
            selected += 1
            if (selected - 1) % args.stride or sample_t + 1.0e-7 < next_infer:
                continue
            # No catch-up burst after camera outages. File timestamps are deterministic.
            if cap.camera:
                next_infer = sample_t + 1 / args.rate
            else:
                next_infer = (math.floor(sample_t * args.rate + 1.0e-6) + 1) / args.rate
        at = time.perf_counter() - start_perf if cap.camera or args.target == "board" else sample_t
        row, result = process(frame, detector, controller, error, at=at)
        now = time.monotonic()
        row.update(
            cycle=cap.cycle,
            source_frame=cap.index if not error else None,
            elapsed_s=round(now - start, 4),
        )
        journal.add(row)
        if result is not None:
            previous.append(now)
        hz = (
            (len(previous) - 1) / max(previous[-1] - previous[0], 0.0001)
            if result and len(previous) > 1
            else 0.0
        )
        if row.get("error_type"):
            print("异常", row["frame_id"], row["error_type"], row["error_detail"], flush=True)
        if dashboard or args.preview:
            shown = draw(frame, result, hz) if result else None
            if dashboard:
                dashboard.update(row, shown, hz)
            if args.preview:
                if shown is None:
                    shown = np.zeros((320, 640, 3), dtype=np.uint8)
                    cv2.putText(
                        shown,
                        "NO VALID FRAME",
                        (35, 155),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        1,
                        (0, 180, 255),
                        2,
                    )
                cv2.imshow("LightFlow | Space: pause  Q: quit", shown)
        if error:
            if not cap.camera or cap.failures > cap.retries:
                return "capture_failed"
            time.sleep(min(2.0, 0.2 * 2 ** min(4, cap.failures - 1)))
        failures = failures + 1 if row.get("error_type") == "inference" else 0
        if failures >= 5:
            return "inference_failed"
