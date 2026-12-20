"""In-memory local preview. No video is stored or served on a network interface."""

from contextlib import suppress
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from threading import Event, Lock, Thread

import cv2


class Dashboard:
    def __init__(
        self, port, simulator=None, *, source="", name="", target="offline", settings=None
    ):
        self.info = {"source": source, "name": name, "target": target}
        if settings:
            self.info.update(policy=settings.policy, delays=settings.delays, window=settings.window)
        self._sim = simulator
        self._frame = b""
        self._lock = Lock()
        self._row = {}
        self._history = []
        self.paused, self.stop = Event(), Event()
        self._page = Path(__file__).with_name("dashboard.html").read_bytes()
        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.dashboard = self
        self.address = "127.0.0.1:" + str(self._server.server_port)
        self.url = "http://" + self.address + "/"
        self.thread = Thread(target=self._server.serve_forever, args=(0.1,), daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *unused):
        self._server.shutdown()
        self._server.server_close()
        self.thread.join()

    def toggle(self):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()

    def update(self, row, frame, hz):
        data = b""
        if frame is not None:
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 86])
            if ok:
                data = buf.tobytes()
        with self._lock:
            self._row = {k: v for k, v in row.items() if k not in ("boxes", "tracking")}
            if row.get("tracking"):
                record = json.loads(row["tracking"])
                self._row["association"] = {
                    "method": record["method"],
                    "count": len(record["tracks"]),
                    "ms": record["ms"],
                }
            self._row["hz"] = round(hz, 2)
            self._frame = data
            self._history.append(
                dict(
                    id=row["frame_id"],
                    ok=not row.get("error_type"),
                    ms=row.get("response_ms"),
                    t=row["timestamp"][11:19],
                )
            )
            self._history = self._history[-60:]

    def state(self):
        with self._lock:
            current = dict(self._row)
            recent = list(self._history)
        return {
            **self.info,
            "row": current,
            "history": recent,
            "paused": self.paused.is_set(),
            "port": self._sim.http_port if self._sim else None,
            "board": self._sim.status() if self._sim else None,
        }

    def command(self, action):
        if action == "pause":
            self.paused.set()
        elif action == "resume":
            self.paused.clear()
        elif action == "stop":
            self.stop.set()
        elif self._sim and re.fullmatch(
            r"(mode/(?:auto|manual)|setAll\?cmd=(?:on|off)|control\?lamp=[1-6]&cmd=(?:on|off))",
            action,
        ):
            conn = HTTPConnection("127.0.0.1", self._sim.http_port, timeout=2)
            try:
                conn.request("GET", "/" + action)
                result = json.loads(conn.getresponse().read())
                if "error" in result:
                    raise ValueError(result["error"])
            finally:
                conn.close()
        else:
            raise ValueError("未知操作")


class Handler(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *args):
        pass

    def reply(self, body=b"", status=200, mime="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        with suppress(ConnectionError):
            self.wfile.write(body)

    def do_GET(self):
        d = self.server.dashboard
        if self.headers.get("Host") != d.address:
            return self.reply(status=403)
        if self.path == "/":
            return self.reply(d._page, mime="text/html; charset=utf-8")
        if self.path == "/live":
            return self.reply(json.dumps(d.state()).encode())
        if self.path.split("?")[0] == "/frame.jpg":
            with d._lock:
                img = d._frame
            return self.reply(img, 200 if img else 204, "image/jpeg")
        self.reply(status=204 if self.path == "/favicon.ico" else 404)

    def do_POST(self):
        d = self.server.dashboard
        if (
            self.headers.get("Host") != d.address
            or self.headers.get("Origin") != d.url.rstrip("/")
            or not self.path.startswith("/action/")
        ):
            return self.reply(status=403)
        try:
            d.command(self.path[len("/action/") :])
            self.reply(b"{}")
        except (ValueError, OSError):
            self.reply(status=400)
