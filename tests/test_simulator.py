"""V1.2 loopback tests. No hardware, Wi-Fi changes or external endpoints."""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import board_check
from pc.send_detect import send_counts
from simulator import Simulator

HOST = "127.0.0.1"


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.sim = self.enterContext(Simulator())

    def send(self, counts, timeout=2):
        send_counts(counts, HOST, self.sim.tcp_port, timeout=timeout)

    def get(self, path):
        conn = HTTPConnection(HOST, self.sim.http_port, timeout=2)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return response.status, response.getheader("Location"), response.read()
        finally:
            conn.close()

    def test_v11_regression(self):
        # Reuse the original 42 checks. Redirect all sockets to this local instance.
        tcp, http = self.sim.tcp_port, self.sim.http_port

        def send(counts, host):
            self.assertEqual(host, HOST)
            send_counts(counts, HOST, tcp)

        with (
            patch.object(board_check, "ESP32_PORT", tcp),
            patch.object(board_check, "send_counts", send),
            patch.object(
                board_check,
                "HTTPConnection",
                lambda host, timeout: HTTPConnection(host, http, timeout=timeout),
            ),
        ):
            board = board_check.Board(HOST)
            cases = []
            try:
                board_check.exercise(board, lambda label, *_args, **_kwargs: cases.append(label))
            finally:
                board.http.close()
            self.assertEqual(len(cases), 42)

    def test_panel(self):
        self.assertEqual(self.get("/")[:2], (302, "/display.html"))
        self.assertIn("本地模拟", self.get("/display.html")[2].decode("utf-8"))
        self.assertEqual(self.get("/unknown")[0], 404)
        response = json.loads(self.get("/status")[2])
        current = self.sim.status()
        self.assertLessEqual(response.pop("uptimeMs"), current.pop("uptimeMs"))
        self.assertEqual(response, current)
        self.assertTrue(self.sim.status()["simulated"])
        self.assertIn("error", json.loads(self.get("/setAll?cmd=foo")[2]))

    def test_faults_and_recovery(self):
        self.sim.inject_fault("disconnect", count=2)
        self.sim.inject_fault("timeout", delay=0.3)
        self.sim.inject_fault("drop_ack")
        for _ in range(2):
            with self.assertRaises(ConnectionError):
                self.send((3, 2, 1))
        with self.assertRaises(TimeoutError):
            self.send((1, 0, 1), timeout=0.07)
        self.assertEqual(self.sim.status()["peopleCount"], [0, 0, 0])
        with self.assertRaises(ConnectionError):
            self.send((2, 0, 0))
        self.assertEqual(self.sim.status()["peopleCount"], [2, 0, 0])
        self.send((0, 0, 3))
        self.assertEqual(self.sim.status()["gpioLevels"], [0, 0, 0, 0, 1, 1])

    def test_close_and_independence(self):
        second = self.enterContext(Simulator())
        self.send((0, 4, 0))
        self.assertEqual(second.status()["peopleCount"], [0, 0, 0])
        with socket.create_connection((HOST, self.sim.tcp_port), 2) as sock:
            sock.sendall(b"people 2 0 0")
            time.sleep(0.05)
            start = time.monotonic()
            self.sim.close()
            self.sim.close()
            self.assertLess(time.monotonic() - start, 0.85)
        self.assertEqual(self.sim.status()["peopleCount"], [0, 4, 0])
        with self.assertRaises(RuntimeError):
            self.sim.start()

    def test_concurrent_snapshots(self):
        def read_write(n):
            counts = board_check.PATTERNS[n % 8]
            self.send(counts)
            state = json.loads(self.get("/status")[2])
            self.assertEqual(state["gpioLevels"], board_check.expected_levels(state["peopleCount"]))

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(read_write, range(32)))

    def test_transition_log(self):
        with TemporaryDirectory() as td:
            log = Path(td) / "lamp.jsonl"
            with Simulator(event_log=log) as board:
                send_counts((1, 0, 1), HOST, board.tcp_port)
                send_counts((2, 0, 1), HOST, board.tcp_port)
                conn = HTTPConnection(HOST, board.http_port, timeout=2)
                try:
                    for path in ("/mode/manual", "/setAll?cmd=off"):
                        conn.request("GET", path)
                        conn.getresponse().read()
                finally:
                    conn.close()
                records = [
                    json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
                ]
                self.assertEqual(len(records), 2)
                self.assertTrue(records[-1]["manualMode"])
                self.assertEqual(records, board.changes())
                board.changes()[0]["lamp_states"][0] = 9
                self.assertEqual(records, board.changes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
