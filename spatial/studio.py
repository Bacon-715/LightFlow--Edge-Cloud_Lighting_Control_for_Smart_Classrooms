"""Loopback layout editor, virtual clock and camera monitor. Only the simulator is editable."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import threading
import time
import urllib.parse

from .layout import plan, STANDARD, number
from .runtime import Run, settings


def page_bytes(portable=None):
    page = Path(__file__).with_name("studio.html").read_text(encoding="utf-8")
    if portable is not None:
        payload = json.dumps(
            portable, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).replace("<", "\\u003c")
        page = page.replace('id="portable">null</script>', 'id="portable">' + payload + "</script>")
    logic = Path(__file__).with_name("studio.js").read_text(encoding="utf-8")
    return page.replace("@@LOGIC@@", logic).encode("utf-8")


class Studio:
    def __init__(self, args, path, *, room=None, run=None):
        self.args = args
        self.path = path
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.stream = run is not None
        self.token = 0
        self.frame = None
        self.event = None
        self.started = time.monotonic()
        self.run = run
        self.fault = False
        self.points = []
        self.page = page_bytes()
        self.presets = {
            p.stem: json.loads(p.read_text(encoding="utf-8-sig"))
            for p in sorted(STANDARD.parent.glob("*.json"))
        }
        self.http = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
        self.http.app = self
        self.origin = "http://127.0.0.1:" + str(self.http.server_port)
        self.thread = threading.Thread(target=self.http.serve_forever, args=(0.05,), daemon=True)
        try:
            if not self.stream:
                self.activate(room, args.policy, args.delay, args.zone_delays)
        except Exception:
            self.http.server_close()
            raise

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.http.shutdown()
        self.http.server_close()
        self.thread.join()
        with self.lock:
            if not self.stream:
                self.run.close()

    def activate(self, room, policy, delay, delays=None):
        cfg = settings(room, policy, delay, delays, self.args.vote_window, self.args.max_gap)
        index = self.token + 1
        new = Run(
            room,
            cfg,
            margin=self.args.margin,
            directory=self.path / f"layout-{index:03}",
            meta=dict(source="studio", clock="simulation", target="simulator"),
        )
        old = self.run
        self.run = new
        self.token = index
        self.fault = False
        self.points = []
        self.mark = time.monotonic()
        self.event = new.tick(0.0)
        if old:
            old.close()

    def launch(self):
        print("教室分区工作台 " + self.origin + "/", flush=True)
        if self.args.open:
            import webbrowser

            webbrowser.open(self.origin + "/")

    def publish(self, event, jpg):
        with self.lock:
            self.event = event
            self.frame = jpg

    def meta(self):
        run = self.run
        return dict(
            token=self.token,
            room=run.room.describe(),
            presets=self.presets,
            stream=self.stream,
            target=self.args.target,
            policy=run.cfg.policy,
            delays=run.cfg.delays,
        )

    def live(self):
        return dict(
            token=self.token,
            event=self.event,
            rows=self.run.count,
            has_frame=self.frame is not None,
            fault=self.fault,
            points=self.points.copy(),
        )

    def tick(self, delta=None):
        now = time.monotonic()
        dt = max(0.001, now - self.mark) if delta is None else delta
        self.mark = now
        self.event = self.run.tick(
            self.run.t + dt, self.points, fault="模拟感知中断" if self.fault else ""
        )

    def action(self, body):
        with self.lock:
            if not isinstance(body, dict) or body.get("token") != self.token or self.stop.is_set():
                raise ValueError("布局已更新，请刷新页面")
            cmd = body.get("cmd")
            if cmd == "stop":
                self.stop.set()
                return dict(stopped=True)
            if self.stream:
                raise ValueError("视频监控只读，请用布局工作台生成新方案")
            board = self.run.board
            if cmd == "plan":
                cfg = plan(body.get("config"))
                delay = number(body.get("delay"), "延时", 0.1, 600)
                self.activate(cfg, body.get("policy"), delay, body.get("delays"))
                return dict(meta=self.meta(), live=self.live())
            if cmd == "point":
                if len(self.points) >= 100:
                    raise ValueError("已到 100 人上限")
                self.points.append(
                    [
                        number(body.get("x"), "X", 0, self.run.room.width),
                        number(body.get("y"), "Y", 0, self.run.room.depth),
                    ]
                )
            elif cmd == "undo":
                if self.points:
                    self.points.pop()
            elif cmd == "empty":
                self.points = []
            elif cmd == "step":
                seconds = number(body.get("seconds"), "秒数", 1, 120, True)
                # Advance by valid observation intervals, even with a max_gap below 1 s.
                step_length = min(1.0, self.run.cfg.max_gap)
                if step_length < seconds / 1200:
                    raise ValueError("最大采样间隔过短，请减少快进秒数或增加 --max-gap")
                steps = math.ceil(seconds / step_length)
                for _ in range(steps):
                    self.tick(seconds / steps)
                self.mark = time.monotonic()
                return dict(live=self.live())
            elif cmd == "fault":
                self.fault = not self.fault
            elif cmd == "manual":
                board._control(
                    "/mode/manual" if not board.status()["manualMode"] else "/mode/auto", ""
                )
            elif cmd == "switch":
                k = number(body.get("channel"), "回路", 1, self.run.room.channels, True)
                on = not board.status()[str(k)]
                result = board._control("/control", f"lamp={k}&cmd=" + ("on" if on else "off"))
                if not result.get("success"):
                    raise ValueError("请先切换为手动控制")
            else:
                raise ValueError("未知操作")
            self.tick()
            return dict(live=self.live())

    def loop(self):
        while not self.stop.wait(0.25):
            if (
                self.args.duration
                and time.monotonic() - self.started >= self.args.duration
                or self.args.limit
                and self.run.count >= self.args.limit
                or (self.path / "STOP").exists()
            ):
                break
            with self.lock:
                self.tick()


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *_):
        pass

    def send(self, data, mime="application/json", code=200):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def do_GET(self):
        a = self.server.app
        if "http://" + self.headers.get("Host", "") != a.origin:
            return self.send({}, code=403)
        path = urllib.parse.urlsplit(self.path).path
        if path == "/":
            return self.send(a.page, "text/html; charset=utf-8")
        if path == "/favicon.ico":
            return self.send(b"", code=204)
        with a.lock:
            if path == "/live":
                r = a.live()
            elif path == "/meta":
                r = a.meta()
            elif path == "/frame.jpg":
                data = a.frame
                return self.send(data or b"", "image/jpeg", 200 if data else 204)
            else:
                return self.send({}, code=404)
        self.send(r)

    def do_POST(self):
        a = self.server.app
        if (
            self.path != "/action"
            or self.headers.get("Origin") != a.origin
            or "http://" + self.headers.get("Host", "") != a.origin
        ):
            return self.send({}, code=403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 65536:
                raise ValueError("请求长度无效")
            r = a.action(json.loads(self.rfile.read(size)))
        except (ValueError, TypeError, KeyError, OverflowError, OSError) as e:
            return self.send(dict(error=str(e)), code=400)
        self.send(r)
