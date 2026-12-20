"""Run the local LightFlow board simulator."""

import argparse
import threading
from .server import Simulator, FAULTS


def main():
    parser = argparse.ArgumentParser(description="LightFlow 本机模拟器，仅监听 127.0.0.1")
    parser.add_argument("--tcp-port", type=int, default=8888)
    parser.add_argument("--http-port", type=int, default=8080)
    parser.add_argument("--event-log", help="灯态变化 JSONL 文件")
    parser.add_argument("--fault", choices=FAULTS)
    parser.add_argument("--count", type=int, default=1, help="故障注入次数")
    parser.add_argument("--delay", type=float, default=3.5, help="超时注入延迟秒数")
    args = parser.parse_args()
    try:
        board = Simulator(args.tcp_port, args.http_port, args.event_log)
        if args.fault:
            board.inject_fault(args.fault, args.count, args.delay)
        with board:
            print(
                f"TCP 127.0.0.1:{board.tcp_port}    http://127.0.0.1:{board.http_port}/    Ctrl+C 退出",
                flush=True,
            )
            while True:
                threading.Event().wait(1)
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
