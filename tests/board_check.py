"""Explicitly exercise an isolated, unloaded V1.1 board. Leaves it auto and all off."""
import argparse
import json
import socket
import sys
import time
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pc"))
from send_detect import ESP32_HOST, ESP32_PORT, send_counts

PATTERNS = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1),
            (1, 1, 0), (1, 0, 1), (0, 1, 1), (1, 1, 1)]


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def expected_levels(counts):
    return [int(n > 0) for n in counts for _ in range(2)]


def exchange(host, parts, *, finish=True):
    with socket.create_connection((host, ESP32_PORT), 3) as sock:
        for index, part in enumerate(parts):
            if index:
                time.sleep(0.06)
            sock.sendall(part)
        if finish:
            sock.shutdown(socket.SHUT_WR)
        with sock.makefile('rb') as reader:
            return reader.readline(8)


class Board:
    def __init__(self, host):
        self.host = host
        self.http = HTTPConnection(host, timeout=3)

    def get(self, path):
        self.http.request("GET", path)
        resp = self.http.getresponse()
        body = resp.read()
        require(resp.status == 200, f"{path} HTTP {resp.status}")
        return json.loads(body)

    def status(self):
        data = self.get("/status")
        require(data.get("firmware") in ("1.1","1.3","1.4") and len(data.get("gpioLevels", [])) == 6,
                "未检测到提供六路读回的兼容固件")
        return data

    def mode(self, mode):
        require(self.get("/mode/" + mode).get("mode") == mode, f"mode {mode}")

    def reset(self):
        self.mode("auto")
        send_counts((0, 0, 0), self.host)

    def check(self, counts, levels, manual):
        data = self.status()
        lamps = [int(data[str(i)]) for i in range(1, 7)]
        require(data["peopleCount"] == list(counts), f"人数 {data}")
        require(data["manualMode"] == manual, f"模式 {data}")
        require(data["gpioLevels"] == lamps == levels, f"预期 {levels}，收到 {data}")
        require(data["occupiedArea"] == (list(counts).index(max(counts))+1 if any(counts) else 0),
                f"最大区域 {data}")
        return data


def exercise(board, record):
    board.mode("auto")
    for i, counts in enumerate(PATTERNS, 1):
        start = time.perf_counter()
        send_counts(counts, board.host)
        ack_ms = (time.perf_counter()-start)*1000
        levels = expected_levels(counts)
        status = board.check(counts, levels, False)
        stats = board.get("/stats")
        require(abs(stats["savedPercent"] - (6-sum(levels))*100/6) < 0.06, "熄灯比例")
        record(f"T{i:02} 自动三区", status, ack_ms=round(ack_ms, 2), off_pct=stats["savedPercent"])

    all_on, all_off = [1]*6, [0]*6
    for path in ("/control?lamp=1&cmd=off", "/setAll?cmd=off"):
        require("error" in board.get(path), path)
    record("自动模式拒绝单灯和全关", board.check((1,1,1), all_on, False))
    board.mode("manual")
    require(board.get("/setAll?cmd=off").get("success"), "manual all off")
    record("手动全关", board.check((1,1,1), all_off, True))
    for n in range(1, 7):
        for cmd in ("on", "off"):
            require(board.get(f"/control?lamp={n}&cmd={cmd}").get("success"), "single")
            levels = all_off.copy()
            levels[n-1] = int(cmd == "on")
            record(f"单灯 {n} {cmd}", board.check((1,1,1), levels, True))
    require(board.get("/setAll?cmd=on").get("success"), "manual all on")
    record("手动全开", board.check((1,1,1), all_on, True))
    send_counts((2,0,3), board.host)
    record("手动保留，人数更新", board.check((2,0,3), all_on, True))
    require(exchange(board.host, [b"area 0 count 0"]) == b"OK\n", "legacy command")
    record("手动保留，旧版清零", board.check((0,0,0), all_on, True))
    for query in ("lamp=0&cmd=off", "lamp=7&cmd=off", "lamp=1x&cmd=off",
                  "lamp=1&cmd=no", "lamp=1"):
        require("error" in board.get("/control?" + query), query)
        record("拒绝 " + query, board.check((0,0,0), all_on, True))
    board.mode("auto")
    record("恢复自动等待下一条", board.check((0,0,0), all_on, False))
    require(exchange(board.host, [b"peop", b"le 2 0 1", b"2"]) == b"OK\n", "分段")
    counts = (2,0,12)
    levels = expected_levels(counts)
    record("分段传输含两位数", board.check(counts, levels, False))
    for title, payload in [
        ("空消息", b""), ("缺字段", b"people 1 0"), ("负数", b"people 1 -1 0"),
        ("越界", b"people 100 1 0"), ("尾随内容", b"people 1 2 3 extra"),
        ("嵌入空字符", b"people 0 0 0\0bad"), ("超长", b"x"*64),
        ("错误旧指令", b"area 0 count 1"), ("未发送结束标记", b"people 0 0 0")
    ]:
        reply = exchange(board.host, [payload], finish=title != "未发送结束标记")
        require(reply == b"ERR\n", f"{title} {reply!r}")
        record("拒绝 " + title, board.check(counts, levels, False))
    send_counts((0,3,0), board.host)
    record("异常后重新接收", board.check((0,3,0), expected_levels((0,3,0)), False))


def run(out, host=ESP32_HOST):
    board = Board(host)
    report = {"started": datetime.now().astimezone().isoformat(), "target":host, "cases":[]}

    def record(title, status, **other):
        report["cases"].append({"title": title, **status, **other})
        print("PASS", title, flush=True)

    try:
        report["initial"] = board.status()
        try:
            exercise(board, record)
        finally:
            board.http.close()
            board.reset()
            report["final"] = board.check((0,0,0), [0]*6, False)
        report["passed"] = True
    except Exception as e:
        report["error"] = str(e)
        raise
    finally:
        board.http.close()
        report["ended"] = datetime.now().astimezone().isoformat()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="会切换灯态，请仅在已确认的隔离裸板或低压测试台使用。")
    parser.add_argument("--run", action="store_true", required=True, help="执行实板测试，结束时自动模式全关")
    parser.add_argument("--out", type=Path, default=ROOT/"runs"/"board-check.json")
    run(parser.parse_args().out)
