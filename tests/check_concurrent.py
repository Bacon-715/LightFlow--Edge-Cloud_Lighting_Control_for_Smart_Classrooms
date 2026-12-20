"""Exercise ordinary simultaneous status readers and the TCP sender on the test board."""
import argparse
import json
import time
from board_check import ROOT, Board, ESP32_HOST, expected_levels, require, send_counts


def run():
    readers = [Board(ESP32_HOST) for _ in range(6)]
    report = {"http_readers": len(readers), "cases": []}
    primary = readers[0]
    try:
        primary.status()
        try:
            primary.mode("auto")
            for reader in readers:
                reader.status()
            for i, counts in enumerate(((1,0,0), (0,1,0), (0,0,1), (2,0,1), (0,0,0), (0,0,0))):
                start = time.perf_counter()
                send_counts(counts)
                elapsed = round((time.perf_counter()-start)*1000, 2)
                status = readers[i].check(counts, expected_levels(counts), False)
                connected = sum(r.http.sock is not None for r in readers)
                require(connected == len(readers), "HTTP connection closed")
                report["cases"].append({"people": counts, "levels": status["gpioLevels"],
                                        "readers": connected, "ack_ms": elapsed})
                print("PASS concurrent", counts, elapsed, flush=True)
            for reader in readers:
                reader.check((0,0,0), [0]*6, False)
        finally:
            for reader in readers:
                reader.http.close()
            primary.reset()
            report["final"] = primary.check((0,0,0),[0]*6,False)
        report["passed"] = True
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        primary.http.close()
        out = ROOT / "runs" / "concurrent-check.json"
        out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="同时保持六个网页状态连接并发送人数，需使用隔离测试板。")
    parser.add_argument("--run", required=True, action="store_true")
    parser.parse_args()
    run()
