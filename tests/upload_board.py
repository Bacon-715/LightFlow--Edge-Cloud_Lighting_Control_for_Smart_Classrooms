"""Replay five images through the running PC tool and a V1.1 test board."""
import argparse
import base64
from http.client import HTTPConnection
import json
from pathlib import Path
import time

from board_check import ROOT, Board, ESP32_HOST, expected_levels, require


def post_image(image):
    conn = HTTPConnection("127.0.0.1", 9000, timeout=25)
    try:
        conn.request("POST", "/detect", json.dumps({"image": image}).encode("ascii"),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def run(results):
    predictions = json.loads((results / "vision" / "predictions.json").read_text(encoding="utf-8"))
    board = Board(ESP32_HOST)
    report = {"cases": []}
    try:
        board.status()
        try:
            board.mode("auto")
            for sample in predictions["samples"]:
                path = (ROOT / "data" / sample["path"]).resolve()
                require(path.is_relative_to((ROOT / "data").resolve()), "样图路径无效")
                image = base64.b64encode(path.read_bytes()).decode("ascii")
                start = time.perf_counter()
                code, answer = post_image(image)
                elapsed = round((time.perf_counter()-start)*1000, 2)
                require(code == 200, f"HTTP {code} {answer}")
                counts = [answer[k] for k in ("front", "mid", "back")]
                require(counts == sample["prediction"], f"复测结果改变 {counts}")
                status = board.check(counts, expected_levels(counts), False)
                report["cases"].append({"id":sample["id"], "pc":counts, "status":status, "request_ms":elapsed})
                print("PASS", sample["id"], counts, flush=True)
            before = board.status()
            code, _ = post_image("bad input")
            after = board.status()
            require(code == 400 and all(after[k]==v for k,v in before.items() if k not in ("uptimeMs","link")), "无效图片影响板端状态")
            report.update(invalid_image_http=code, state_unchanged=True)
        finally:
            board.http.close()
            board.reset()
            report["final"] = board.check((0,0,0), [0]*6, False)
    finally:
        board.http.close()
    (results / "upload-replay.json").write_text(json.dumps(report,ensure_ascii=False,indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="先在本机运行五图离线测试和 PC 工具，再连接隔离测试板。")
    parser.add_argument("--run", action="store_true", required=True, help="上传测试，结束时自动模式全关")
    parser.parse_args()
    run(ROOT / "runs")
