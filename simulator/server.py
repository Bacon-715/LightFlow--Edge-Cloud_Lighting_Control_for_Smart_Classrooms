"""In-process ESP32-S3 simulation with real TCP sockets and a local HTTP panel."""

from collections import deque
from contextlib import suppress
from datetime import datetime
from http.server import BaseHTTPRequestHandler
import json
import math
from pathlib import Path
import re
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer
import threading
from communication.protocol import Frame, Gate, parse, uptime_ms

HOST = "127.0.0.1"
FAULTS = ("drop_ack", "disconnect", "timeout")


def _receive(sock, spatial=False):
    # The firmware accepts one record ending in FIN. A line break alone is insufficient.
    buf = bytearray()
    sock.settimeout(1)
    limit = 512 if spatial else 64
    while len(buf) < limit:
        try:
            part = sock.recv(limit - len(buf))
        except TimeoutError:
            return None
        if not part:
            break
        buf.extend(part)
    if len(buf) == limit:
        return None
    record = bytes(buf).removesuffix(b"\n").removesuffix(b"\r")
    if spatial:
        from spatial.transport import parse as parse_spatial

        return parse_spatial(record)
    if record.startswith((b"P3 ", b"V3 ")):
        return parse(record)
    if record in (b"area 0", b"area 0 count 0"):
        return [0, 0, 0]
    fields = re.fullmatch(rb"people ([0-9]+) ([0-9]+) ([0-9]+)", record)
    if not fields:
        return None
    counts = [int(n) for n in fields.groups()]
    return counts if sum(counts) <= 100 else None


class _Counts(BaseRequestHandler):
    def handle(self):
        board = self.server.board
        packet = _receive(self.request, getattr(board, "spatial", False))
        if packet is None:
            self.request.sendall(b"ERR\n")
            return
        with board._lock:
            kind, delay = board._faults.popleft() if board._faults else (None, 0)
            if board._stopped.is_set() or kind == "disconnect":
                return
            if kind != "timeout":
                reply = board._accept(packet)
        if kind == "timeout":
            board._stopped.wait(delay)
        elif kind != "drop_ack":
            self.request.sendall(reply)


class _Web(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 5

    def log_message(self, *args):
        pass

    def do_GET(self):
        board = self.server.board
        if board._stopped.is_set():
            self.close_connection = True
            return
        path, _, query = self.path.partition("?")
        code, mime = 200, "application/json"
        if path == "/":
            code, body = 302, b""
        elif path == "/display.html":
            mime, body = "text/html", board._page
        elif path == "/favicon.ico":
            code, body = 204, b""
        else:
            if path == "/status":
                result = board.status()
            elif path == "/stats":
                on = sum(board.status()["gpioLevels"])
                result = {
                    "savedPercent": round(100 * (6 - on) / 6, 1),
                    "totalOnSeconds": 0,
                    "actualWh": 0.0,
                }
            elif path in ("/mode/manual", "/mode/auto", "/control", "/setAll"):
                result = board._control(path, query)
            else:
                code, result = 404, {"error": "not found"}
            body = json.dumps(result).encode("utf-8")
        self.send_response(code)
        if code == 302:
            self.send_header("Location", "/display.html")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)


class _LocalServer(ThreadingTCPServer):
    # Windows can keep a recv waiting until timeout even after socket.shutdown().
    # Idle connection threads must not delay the host application's shutdown.
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, port, handler, board):
        self.board = board
        self._active = set()
        self._lock = threading.Lock()
        super().__init__((HOST, port), handler)

    def finish_request(self, request, client_address):
        with self._lock:
            if self.board._stopped.is_set():
                return
            self._active.add(request)
        try:
            super().finish_request(request, client_address)
        except ConnectionError:
            pass
        finally:
            with self._lock:
                self._active.discard(request)

    def server_close(self):
        # Signal both unfinished TCP records and idle keep-alive connections.
        with self._lock:
            for connection in self._active:
                with suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)
        super().server_close()


class Simulator:
    """Use as a context manager or call start() and close(). Ports 0 are ephemeral."""

    def __init__(self, tcp_port=0, http_port=0, event_log=None):
        self.tcp_port = tcp_port
        self.http_port = http_port
        self._page = Path(__file__).with_name("panel.html").read_bytes()
        self._lock = threading.Lock()
        self._lifecycle = threading.Lock()
        self._stopped = threading.Event()
        self._servers = []
        self._manual = False
        self._gate = Gate()
        self._counts = [0, 0, 0]
        self._lamps = [False] * 6
        self._faults = deque()
        self._changes = deque(maxlen=1024)
        self._log = Path(event_log) if event_log is not None else None

    def start(self):
        with self._lifecycle:
            if self._servers:
                return self
            if self._stopped.is_set():
                raise RuntimeError("已关闭的模拟器不可重启，请新建实例。")
            if self._log:
                self._log.parent.mkdir(parents=True, exist_ok=True)
                self._log.touch(exist_ok=True)
            tcp = _LocalServer(self.tcp_port, _Counts, self)
            try:
                http = _LocalServer(self.http_port, _Web, self)
            except BaseException:
                tcp.server_close()
                raise
            self.tcp_port, self.http_port = tcp.server_address[1], http.server_address[1]
            for server in (tcp, http):
                thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                thread.start()
                self._servers.append((server, thread))
        return self

    __enter__ = start

    def close(self):
        with self._lifecycle:
            with self._lock:
                self._stopped.set()
            for server, thread in self._servers:
                server.shutdown()
                server.server_close()
                thread.join()
            self._servers.clear()

    def __exit__(self, *exc):
        self.close()

    def inject_fault(self, kind, count=1, delay=3.5):
        """Queue faults for valid TCP records only. Timeout delays are interruptible."""
        if kind not in FAULTS or type(count) is not int or not 1 <= count <= 10000:
            raise ValueError("请检查故障类型和注入次数。")
        if not math.isfinite(delay) or not 0 < delay <= 3600:
            raise ValueError("延迟须大于 0 秒且不超过 3600 秒。")
        with self._lock:
            self._faults.extend([(kind, delay)] * count)

    def _accept(self, packet):
        now = uptime_ms()
        if isinstance(packet, Frame):
            actual = "".join(str(int(lamp)) for lamp in self._lamps)
            if not self._gate.accept(packet, now, self._manual, actual):
                return b"ERR\n"
            if packet.counts is not None:
                self._counts = list(packet.counts)
                if not self._manual:
                    self._set_lamps([v == "1" for v in packet.mask], "v3")
            return f"OK {packet.epoch} {packet.seq}\n".encode("ascii")
        # A lost heartbeat must not give a legacy sender immediate-off control.
        if self._gate.seq:
            return b"ERR\n"
        self._gate.rotate()
        self._counts = packet
        if not self._manual:
            self._set_lamps([n > 0 for n in packet for _ in range(2)], "tcp")
        return b"OK\n"

    def status(self):
        with self._lock:
            peak = max(self._counts)
            now = uptime_ms()
            return {
                **{str(i): on for i, on in enumerate(self._lamps, 1)},
                "occupiedArea": self._counts.index(peak) + 1 if peak else 0,
                "peopleCount": self._counts.copy(),
                "manualMode": self._manual,
                "lightLevel": 1,
                "firmware": "1.3",
                "epoch": self._gate.epoch,
                "seq": self._gate.seq,
                "uptimeMs": now,
                "link": self._gate.link(now),
                "simulated": True,
                "gpioLevels": [int(on) for on in self._lamps],
            }

    def changes(self):
        """Return the last 1024 lamp transitions, oldest first."""
        with self._lock:
            return [json.loads(line) for line in self._changes]

    def _set_lamps(self, lamps, source):
        # Called under _lock. Store only transitions, including manual operations.
        if lamps == self._lamps:
            return
        self._lamps = lamps
        entry = json.dumps(
            {
                "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "source": source,
                "manualMode": self._manual,
                "peopleCount": self._counts,
                "lamp_states": [int(x) for x in lamps],
                "simulated": True,
            }
        )
        self._changes.append(entry)
        if self._log:
            with self._log.open("a", encoding="utf-8") as log:
                log.write(entry + "\n")

    def _control(self, path, query):
        with self._lock:
            if self._stopped.is_set():
                return {"error": "simulator stopped"}
            if path.startswith("/mode/"):
                manual = path == "/mode/manual"
                if manual != self._manual:
                    self._gate.rotate()
                self._manual = manual
                return {"mode": "manual" if self._manual else "auto"}
            params = {}
            if len(query) < 64:
                for pair in query.split("&"):
                    key, sep, value = pair.partition("=")
                    if sep and len(value) < 8:
                        params.setdefault(key, value)
            single = path == "/control"
            if "cmd" not in params or (single and "lamp" not in params):
                return {"error": "missing lamp/cmd params" if single else "missing cmd param"}
            if single and not (
                re.fullmatch("[1-9][0-9]?", params["lamp"])
                and int(params["lamp"]) <= len(self._lamps)
            ):
                return {"error": f"lamp must be 1-{len(self._lamps)}"}
            if params["cmd"] not in ("on", "off"):
                return {"error": "cmd must be on or off"}
            if not self._manual:
                return {"error": "switch to manual mode first"}
            on = params["cmd"] == "on"
            lamps = self._lamps.copy() if single else [on] * len(self._lamps)
            if single:
                lamps[int(params["lamp"]) - 1] = on
            self._gate.rotate()
            self._set_lamps(lamps, path)
            return {"success": True}
