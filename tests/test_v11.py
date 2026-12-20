"""Offline checks. No ESP32, webcam, model download or external API required."""
import importlib
import io
import json
import os
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pc"))
os.environ["YOLO_OFFLINE"] = "true"
import cv2
import detect
import light_tool
from send_detect import send_counts


class ZoneTests(unittest.TestCase):
    def test_original_and_scaled_boundaries(self):
        for height in (640, 1280, 2048):
            for y, expected in ((0, 2), (246, 2), (247, 1), (486, 1), (487, 0), (1279, 0)):
                with self.subTest(height=height, y=y):
                    self.assertEqual(detect.zone_index(y * (height/1280), height), expected)

    def test_invalid_image_is_not_an_empty_room(self):
        for payload in (b"", b"not an image"):
            with self.assertRaises(ValueError):
                detect.detect_image_bytes(payload)


class NetworkTests(unittest.TestCase):
    def test_invalid_local_counts(self):
        with patch("socket.create_connection") as connect:
            for counts in [(-1, 0, 1), (0, 101, 0), (50, 51, 0), (True, 0, 0), (1, 2.5, 3)]:
                with self.assertRaises(ValueError):
                    send_counts(counts)
            connect.assert_not_called()

    def send_with_reply(self, reply):
        received = []
        with socket.socket() as listener:
            listener.settimeout(3)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)

            def answer():
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(3)
                    with conn.makefile("rb") as source:
                        received.append(source.read(64))
                    for chunk in reply:
                        conn.sendall(chunk)

            worker = threading.Thread(target=answer, daemon=True)
            worker.start()
            try:
                send_counts((12, 0, 3), *listener.getsockname())
            finally:
                worker.join(4)
                self.assertEqual(received, [b"people 12 0 3"])

    def test_acknowledgement_after_half_close(self):
        self.send_with_reply([b"O", b"K\n"])

    def test_missing_or_error_reply(self):
        for reply in ([], [b"ERR\n"], [b"OK"]):
            with self.assertRaises(ConnectionError):
                self.send_with_reply(reply)


class PreviewTests(unittest.TestCase):
    @patch.object(cv2, "VideoCapture")
    def test_import_does_not_open_camera(self, capture):
        importlib.import_module("camera_detect")
        capture.assert_not_called()

    @patch.object(cv2, "destroyAllWindows")
    @patch.object(cv2, "waitKey", return_value=-1)
    @patch.object(cv2, "VideoCapture")
    def test_read_failure_releases_camera(self, capture, wait, destroy):
        import camera_detect
        capture.return_value.read.return_value = (False, None)
        with patch("builtins.print"):
            self.assertEqual(camera_detect.main(), 1)
        self.assertEqual(capture.return_value.read.call_count, 10)
        capture.return_value.release.assert_called_once()
        destroy.assert_called_once()


class TextInterfaceTests(unittest.TestCase):
    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""})
    def test_no_key(self):
        with patch("urllib.request.urlopen") as endpoint:
            with self.assertRaises(RuntimeError):
                light_tool.call_llm("打开前区灯")
            endpoint.assert_not_called()

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "local-mock"})
    def test_local_reply_validation(self):
        for url, allowed in (("/control?lamp=1&cmd=on", True), ("/setAll?cmd=off", True),
                             ("/control?lamp=9&cmd=on", False), ("/mode/auto", False)):
            content = {"reply": "模拟回复", "commands": [{"url": url}]}
            payload = {"choices": [{"message": {"content": json.dumps(content)}}]}
            with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
                if allowed:
                    self.assertEqual(light_tool.call_llm("测试"), content)
                else:
                    with self.assertRaises(ValueError):
                        light_tool.call_llm("测试")


if __name__ == "__main__":
    unittest.main(verbosity=2)
